"""Run collection, company review, scoring and document preparation in order."""

import argparse
import os
import re
from collections import defaultdict
from datetime import datetime
import subprocess
import sys

from playwright.sync_api import Error as BrowserError, sync_playwright
from psycopg import Error as DatabaseError

from documents.generate import prepare_documents
from collector import linkedin
from collector.job_boards import SELECTORS, source_for_url, check_board_access
from scoring.delivery_review import review_run
from scoring.match_review import score_run
from storage.postgres import connect, search_url_without_selection, collection_run
from storage.visibility import SYDNEY
from .settings import SETTINGS

SOURCES = ("linkedin", "seek", "indeed")
DEFAULT_SOURCES = tuple(SETTINGS["workflow"]["sources"])
PIPELINE_LOCK = -1048576

def search_tabs(browser):
    tabs = defaultdict(list)
    for context in browser.contexts:
        for page in context.pages:
            path = page.url.split("?", 1)[0]
            if linkedin.is_linkedin(page.url) and "/jobs/search" in path:
                tabs["linkedin"].append(page)
            elif source_for_url(page.url) == "SEEK" and "-jobs" in path:
                tabs["seek"].append(page)
            elif source_for_url(page.url) == "Indeed" and path.rstrip("/").endswith("/jobs"):
                tabs["indeed"].append(page)
    return tabs


def collect_sources(cdp, sources, run_ids, limit_per_source=None):
    failed = False
    print("Collecting job postings.")
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.connect_over_cdp(cdp, timeout=5000)
            tabs = search_tabs(browser)
            for source in sources:
                print(f"Collecting {source}.")
                if len(tabs[source]) != 1:
                    from urllib.parse import urlsplit
                    login_wall = source == "linkedin" and any(
                        linkedin.is_linkedin(page.url) and urlsplit(page.url).path.startswith(("/authwall", "/login", "/signup", "/checkpoint", "/challenge"))
                        for context in browser.contexts for page in context.pages
                    )
                    if login_wall:
                        print("linkedin collection stopped: LinkedIn currently requires sign-in or verification. Use the dedicated browser UI; no access restriction was bypassed.", file=sys.stderr)
                    else:
                        print(f"{source} collection stopped: Expected one search tab, found {len(tabs[source])}.", file=sys.stderr)
                    failed = True
                    continue
                page = tabs[source][0]
                try:
                    page.bring_to_front()
                    page.goto(search_url_without_selection(page.url), wait_until="domcontentloaded", timeout=15000)
                    if source == "linkedin":
                        linkedin.check_access(page)
                        cards = page.locator(f"{linkedin.SEMANTIC_CARDS}, {linkedin.CARD_LINKS}").filter(visible=True)
                    else:
                        board_name = "SEEK" if source == "seek" else "Indeed"
                        check_board_access(page, board_name)
                        cards = page.locator(SELECTORS[board_name]["cards"]).filter(visible=True)
                    empty = page.get_by_text(re.compile(r"^(?:No new jobs for this search|No matching jobs found|No jobs found|No results found)$", re.I)).filter(visible=True)
                    cards.or_(empty).first.wait_for(timeout=12000)
                    if not cards.count() and empty.count():
                        with connect() as saved:
                            with collection_run(saved, search_url=page.url, search_name={"linkedin":"LinkedIn Jobs", "seek":"SEEK Jobs", "indeed":"Indeed Jobs"}[source]) as run:
                                run_ids.append(run.id)
                        print(f"Saved 0 jobs from {source}: the current search has no new results.", flush=True)
                        continue
                    args = argparse.Namespace(
                        run_id=None, title=None, all_pages=source != "indeed" and limit_per_source is None,
                        limit=limit_per_source if limit_per_source is not None else (100 if source == "indeed" else None), score_with_codex=False,
                    )
                    result = linkedin.collect(
                        page, args, BrowserError, defer_postprocessing=True, run_ids=run_ids,
                    )
                    failed |= bool(result)
                except (BrowserError, DatabaseError, OSError, ValueError, linkedin.StopCollection) as error:
                    print(f"{source} collection stopped: {str(error).splitlines()[0]}", file=sys.stderr)
                    failed = True
    except BrowserError as error:
        print(f"Could not connect to the dedicated Chrome window: {str(error).splitlines()[0]}", file=sys.stderr)
        return True
    return failed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cdp", default=SETTINGS["workflow"]["cdp_url"])
    parser.add_argument("--source", action="append", choices=SOURCES,
                        help="Select sources explicitly. Repeat for multiple boards. Default: LinkedIn and SEEK.")
    parser.add_argument("--min-score", type=int, choices=range(101), metavar="0-100", default=SETTINGS["workflow"]["min_document_score"])
    document_mode = parser.add_mutually_exclusive_group()
    document_mode.add_argument("--documents-only", action="store_true", help="Prepare documents for jobs already scored today.")
    document_mode.add_argument("--skip-documents", action="store_true", help="Stop after collecting, reviewing and scoring.")
    parser.add_argument("--limit-per-source", type=int, help="Bound a manual smoke run; omitted for complete scheduled collection.")
    args = parser.parse_args()
    if args.limit_per_source is not None and args.limit_per_source < 1:
        parser.error("--limit-per-source must be positive.")
    day = datetime.now(SYDNEY).date()
    print(f"Job Library pipeline for {day} (Australia/Sydney).")
    try:
        with connect() as conn:
            locked, = conn.execute("SELECT pg_try_advisory_lock(%s)", (PIPELINE_LOCK,)).fetchone()
            if not locked:
                print("A Job Library pipeline is already running.", file=sys.stderr)
                return 1
            failed = False
            if not args.documents_only:
                run_ids = []
                failed = collect_sources(args.cdp, tuple(dict.fromkeys(args.source or DEFAULT_SOURCES)), run_ids, args.limit_per_source)
                print("Reviewing companies.")
                for run_id in run_ids:
                    failed |= bool(review_run(run_id))
                print("Scoring resume matches.")
                for run_id in run_ids:
                    failed |= bool(score_run(run_id))
            if not args.skip_documents:
                print("Preparing application documents.")
                failed |= prepare_documents(conn, day, args.min_score)
            print(f"Job Library: {os.environ.get('JOB_LIBRARY_URL', 'http://127.0.0.1:8765').rstrip('/')}/?date={day}")
            return int(failed)
    except (DatabaseError, OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        print(f"Pipeline stopped: {str(error).splitlines()[0]}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
