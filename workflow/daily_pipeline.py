"""Run collection, company review, scoring and document preparation in order."""

import argparse
import os
import re
import shutil
from collections import defaultdict
from datetime import datetime, time
import subprocess
import sys

from playwright.sync_api import Error as BrowserError, sync_playwright
from psycopg import Error as DatabaseError

from documents.files import complete_sets
from documents.generate import prepare_documents
from collector import linkedin
from collector.community.collect import BOARDS as COMMUNITY_BOARDS, LABELS as COMMUNITY_LABELS, collect_boards
from collector.job_boards import SELECTORS, source_for_url, check_board_access
from scoring.delivery_review import review_run
from scoring.match_review import score_run
from storage import pipeline_runs, run_health
from workflow import duplicates
from storage.postgres import connect, search_url_without_selection, collection_run
from storage.visibility import SYDNEY
from core.settings import SETTINGS

SOURCES = ("linkedin", "seek", "indeed", *COMMUNITY_BOARDS)
# A regular collection reads DEFAULT_SOURCES; a full collection reads FULL_SOURCES.
DEFAULT_SOURCES = tuple(SETTINGS["workflow"]["sources"])
FULL_SOURCES = tuple(dict.fromkeys((*DEFAULT_SOURCES, *SETTINGS["workflow"].get("full_sources", ()))))
WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
SOURCE_LABELS = {"linkedin": "LinkedIn", "seek": "SEEK", "indeed": "Indeed", **COMMUNITY_LABELS}
PIPELINE_LOCK = -1048576

def reload_error_tabs(browser):
    """Reload a tab that Chrome left on its own error page, such as after a lost connection.

    The tab keeps no address of its own then, so its search page is not found and the
    source would fail run after run until someone reloads it by hand.
    """
    reloaded = 0
    for context in browser.contexts:
        for page in context.pages:
            if page.url.startswith("chrome-error://"):
                try:
                    page.reload(wait_until="domcontentloaded", timeout=15000)
                    reloaded += 1
                except BrowserError as error:
                    print(f"A tab on a browser error page could not be reloaded: {str(error).splitlines()[0]}", file=sys.stderr)
    if reloaded:
        print(f"Reloaded {reloaded} tab{'' if reloaded == 1 else 's'} that showed a browser error page.", flush=True)
    return reloaded


def notify(sentences, settings=None):
    """Show a desktop notification on macOS; elsewhere the run log and the Job Library carry the message."""
    workflow = (SETTINGS if settings is None else settings)["workflow"]
    if not sentences or not workflow.get("notify_problems", True) or sys.platform != "darwin" or not shutil.which("osascript"):
        return False
    text = sentences[0] if len(sentences) == 1 else f"{sentences[0]} (and {len(sentences) - 1} more)"
    try:  # The words are passed as arguments, never pasted into the script.
        subprocess.run(["osascript", "-e", "on run argv", "-e",
                        'display notification (item 1 of argv) with title "Job Library" subtitle "The pipeline run needs attention"',
                        "-e", "end run", text], check=False, timeout=10, capture_output=True)
    except (OSError, subprocess.SubprocessError):
        return False
    return True


def report_problems(conn):
    """Print what the finished run left wrong and notify about what is new since the run before."""
    runs = run_health.recent_runs(conn)
    for sentence in run_health.problems(runs, SOURCE_LABELS):
        print(f"Needs attention: {sentence}", flush=True)
    notify(run_health.new_problems(runs, SOURCE_LABELS))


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


def collect_sources(cdp, sources, run_ids, limit_per_source=None, outcomes=None):
    """Collect the search tabs, then the community boards. Only the first group and
    browser-read boards need the dedicated Chrome window."""
    outcomes = {} if outcomes is None else outcomes
    boards = [source for source in sources if source in COMMUNITY_BOARDS]
    browser_boards = [source for source in boards if COMMUNITY_BOARDS[source].USES_BROWSER]
    tab_sources = [source for source in sources if source not in COMMUNITY_BOARDS]
    print("Collecting job postings.")
    failed = False
    if tab_sources or browser_boards:
        failed = collect_from_browser(cdp, tab_sources, run_ids, limit_per_source, outcomes, browser_boards)
    return collect_boards([source for source in boards if source not in browser_boards],
                          limit=limit_per_source, run_ids=run_ids, outcomes=outcomes) or failed


def collect_from_browser(cdp, sources, run_ids, limit_per_source, outcomes, browser_boards=()):
    failed = False
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.connect_over_cdp(cdp, timeout=5000)
            reload_error_tabs(browser)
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
                        reason = "LinkedIn currently requires sign-in or verification. Use the dedicated browser UI; no access restriction was bypassed."
                    else:
                        reason = f"Expected one search tab, found {len(tabs[source])}."
                    print(f"{source} collection stopped: {reason}", file=sys.stderr)
                    outcomes[source] = {"status": "failed", "error": reason}
                    failed = True
                    continue
                page = tabs[source][0]
                known_runs = len(run_ids)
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
                        outcomes[source] = {"run_id": run_ids[-1]}
                        print(f"Saved 0 jobs from {source}: the current search has no new results.", flush=True)
                        continue
                    args = argparse.Namespace(
                        run_id=None, title=None, all_pages=source != "indeed" and limit_per_source is None,
                        limit=limit_per_source if limit_per_source is not None else (100 if source == "indeed" else None),
                    )
                    result = linkedin.collect(page, args, BrowserError, run_ids=run_ids)
                    failed |= bool(result)
                except (BrowserError, DatabaseError, OSError, ValueError, linkedin.StopCollection) as error:
                    reason = str(error).splitlines()[0]
                    print(f"{source} collection stopped: {reason}", file=sys.stderr)
                    outcomes[source] = {"status": "failed", "error": reason}
                    failed = True
                # A saved collection run holds the detail; it replaces the summary above.
                if len(run_ids) > known_runs:
                    outcomes[source] = {"run_id": run_ids[-1]}
                else:
                    outcomes.setdefault(source, {"status": "failed", "error": "No collection run was saved."})
            failed |= collect_boards(browser_boards, browser=browser, limit=limit_per_source,
                                     run_ids=run_ids, outcomes=outcomes)
    except BrowserError as error:
        reason = f"Could not connect to the dedicated Chrome window: {str(error).splitlines()[0]}"
        print(reason, file=sys.stderr)
        for source in (*sources, *browser_boards):
            outcomes.setdefault(source, {"status": "failed", "error": reason})
        return True
    return failed


def recorded(action, *args, **kwargs):
    """Run bookkeeping must never stop the pipeline."""
    try:
        return action(*args, **kwargs)
    except DatabaseError as error:
        print(f"Run record skipped: {str(error).splitlines()[0]}", file=sys.stderr)
        return None


def run_stage(stages, name, action):
    stages[name] = "problem"  # Kept when the stage raises.
    failed = bool(action())
    stages[name] = "problem" if failed else "ok"
    return failed


def full_slots(values):
    """Parse entries such as "wed 13:30" into (weekday number, "HH:MM") pairs."""
    slots = set()
    for value in values or ():
        weekday, _, at = str(value).strip().lower().partition(" ")
        if weekday[:3] not in WEEKDAYS:
            raise ValueError(f"Unknown weekday in full_runs: {value!r}. Use entries such as \"wed 13:30\".")
        slots.add((WEEKDAYS.index(weekday[:3]), time.fromisoformat(at.strip()).strftime("%H:%M")))
    return slots


def is_full_run(day, slot, trigger, settings=None):
    """Whether the scheduled run in this slot is one of the week's full collections."""
    workflow = (SETTINGS if settings is None else settings)["workflow"]
    return trigger == "scheduled" and (day.weekday(), slot) in full_slots(workflow.get("full_runs"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cdp", default=SETTINGS["workflow"]["cdp_url"])
    chosen = parser.add_mutually_exclusive_group()
    chosen.add_argument("--source", action="append", choices=SOURCES,
                        help="Select sources explicitly. Repeat for multiple boards. Default: a regular collection, "
                             "the sources in config/workflow.toml.")
    chosen.add_argument("--full", action="store_true",
                        help="Run a full collection: the regular sources and full_sources in config/workflow.toml.")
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
            trigger, slot = pipeline_runs.trigger_from_environment()
            full = args.full or is_full_run(day, slot, trigger)
            sources = () if args.documents_only else tuple(dict.fromkeys(
                args.source or (FULL_SOURCES if full else DEFAULT_SOURCES)))
            if sources and not args.source:
                print(f"{'Full' if full else 'Regular'} collection: {', '.join(sources)}.")
            record_id = recorded(pipeline_runs.start, conn, day, sources, args.min_score, trigger=trigger, slot=slot)
            stages, run_ids, outcomes, error = pipeline_runs.new_stages(), [], {}, None
            sets_before = complete_sets()
            try:
                failed = False
                if args.documents_only:
                    stages.update(collection="skipped", company_review="skipped", scoring="skipped")
                else:
                    failed = run_stage(stages, "collection", lambda: collect_sources(
                        args.cdp, sources, run_ids, args.limit_per_source, outcomes))
                    # A repeat of an earlier listing is set aside before it costs a review and a score.
                    recorded(duplicates.merge_runs, conn, run_ids)
                    print("Reviewing companies.")
                    failed |= run_stage(stages, "company_review", lambda: any([bool(review_run(run_id)) for run_id in run_ids]))
                    print("Scoring resume matches.")
                    failed |= run_stage(stages, "scoring", lambda: any([bool(score_run(run_id)) for run_id in run_ids]))
                if args.skip_documents:
                    stages["documents"] = "skipped"
                else:
                    print("Preparing application documents.")
                    failed |= run_stage(stages, "documents", lambda: prepare_documents(conn, day, args.min_score))
                print(f"Job Library: {os.environ.get('JOB_LIBRARY_URL', 'http://127.0.0.1:8765').rstrip('/')}/?date={day}")
                return int(failed)
            except BaseException as stopped:
                error = (str(stopped).splitlines() or [type(stopped).__name__])[0]
                raise
            finally:
                if record_id is not None:
                    recorded(pipeline_runs.finish, conn, record_id, stages=stages, collection_run_ids=run_ids,
                             outcomes=outcomes, document_sets=len(complete_sets() - sets_before), error=error)
                    recorded(report_problems, conn)
    except (DatabaseError, OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        print(f"Pipeline stopped: {str(error).splitlines()[0]}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
