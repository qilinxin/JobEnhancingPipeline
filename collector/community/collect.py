"""Collect the boards read outside the three search tabs: one collection run per board.

The Chinese community boards, the company career pages and the LinkedIn job posts share
this loop. Each board module lists candidates and reads the ones that are not stored yet.
"""

import argparse
import re
import sys

from core.settings import SETTINGS
from storage.postgres import collection_run, connect, known_job_urls, save_capture
from storage.title_blacklist import title_exclusion_filter

from .. import careers, linkedin_posts
from . import discuz, sydneytoday, yeeyi
from .fetch import Blocked, FailureBudget, FetchError, NotAllowed, PoliteFetcher
from .memory import LeftOut
from .screening import Rejected

BOARDS = {board.KEY: board for board in (yeeyi, discuz.FREEOZ, discuz.OURSTEPS, sydneytoday, careers, linkedin_posts)}
HOSTS = {host: board.LABEL for board in BOARDS.values() for host in board.HOSTS}
LABELS = {key: board.LABEL for key, board in BOARDS.items()}


def board_options(key, settings=None):
    """A board's options: `[community.<key>]` for a community board, a table of its own for the others."""
    settings = SETTINGS if settings is None else settings
    community = settings.get("community", {})
    return {"delay_seconds": community.get("delay_seconds", 2.5), **community.get(key, {}), **(settings.get(key) or {})}


SCRIPT_CHANGE = re.compile(r"(?<=[A-Za-z0-9])(?=[\u3400-\u9fff])|(?<=[\u3400-\u9fff])(?=[A-Za-z0-9])")


def mixed_script_filter(excluded_title):
    """Apply the stored title filter to titles that run English and Chinese together.

    The stored English keywords match whole words, and a Chinese character counts as a
    word character, so "招聘Intern一名" would pass. The title is also checked with a
    space at each change of script.
    """
    return lambda title: excluded_title(title) or excluded_title(SCRIPT_CHANGE.sub(" ", title or ""))


def new_postings(board, reader, options, *, known, excluded_title, errors, limit=None, left_out=None):
    """Yield capture records for technology posts that are not stored yet.

    `known` receives every candidate address and returns those already stored.
    `left_out` remembers posts an earlier run rejected; they are not opened again.
    """
    excluded_title = mixed_script_filter(excluded_title)
    remembered = left_out if left_out is not None else {}
    candidates = {}
    for candidate in board.listing(reader, options):
        if not excluded_title(candidate["title"]):
            candidates.setdefault(candidate["url"], candidate)
    stored = known(list(candidates))
    skipped = sum(url in stored or url in remembered for url in candidates)
    failures = FailureBudget()
    rejected = saved = 0
    for url, candidate in candidates.items():
        if url in stored or url in remembered:
            continue
        try:
            record = board.read(reader, candidate)
        except Rejected as reason:
            rejected += 1
            print(f"Left out: {candidate['title']} | {reason}", flush=True)
            if left_out is not None:
                left_out.add(url, reason)
            continue
        except (Blocked, NotAllowed):
            raise
        except FetchError as error:
            message = f"Failed to read {url} | {error}"
            print(message, file=sys.stderr)
            errors.append(message)
            failures.failed(error)
            continue
        failures.ok()
        if excluded_title(record["title"]):
            if left_out is not None:
                left_out.add(url, "title filter")
            continue
        yield record
        saved += 1
        if limit is not None and saved >= limit:
            break
    print(f"{board.LABEL}: {len(candidates)} {getattr(board, 'LISTED', 'technology posts')} listed, {skipped} stored or left out before, "
          f"{rejected} left out now.", flush=True)


def check_permitted(board, reader):
    """Raise NotAllowed before a run is opened when robots.txt rules out the board right now."""
    if not board.USES_BROWSER:
        reader.rules_for(board.SEARCH_URL).check(board.SEARCH_URL)


def collect_board(key, conn, *, reader, limit=None, run_ids=None, settings=None, left_out=None):
    """Store one board's new technology posts in a collection run and return the run."""
    board = BOARDS[key]
    check_permitted(board, reader)
    with collection_run(conn, search_url=board.SEARCH_URL, search_name=board.SEARCH_NAME) as run:
        if run_ids is not None:
            run_ids.append(run.id)
        left_out = LeftOut() if left_out is None else left_out
        try:
            for record in new_postings(
                board, reader, board_options(key, settings), known=lambda urls: known_job_urls(conn, urls),
                excluded_title=title_exclusion_filter(conn), errors=run.errors, limit=limit, left_out=left_out,
            ):
                save_capture(conn, run.id, record)
                run.saved += 1
                print(f"{record['title']} | {record['canonical_url']}", flush=True)
        finally:
            left_out.save()
        print(f"Saved {run.saved} jobs to PostgreSQL. Failed to read {len(run.errors)}.", flush=True)
    return run


def browser_reader(browser, key, settings=None):
    """Open the temporary tab a browser board reads through. The caller closes `reader.page`."""
    delay = max(4.0, float(board_options(key, settings)["delay_seconds"]))
    return BOARDS[key].Reader(browser.contexts[0].new_page(), delay=delay)


def collect_boards(keys, *, browser=None, limit=None, run_ids=None, outcomes=None, settings=None):
    """Collect each board in turn. A board that stops does not stop the others.

    Returns True when a board failed. A board that robots.txt rules out for now is
    recorded as skipped, not failed.
    """
    outcomes = {} if outcomes is None else outcomes
    run_ids = [] if run_ids is None else run_ids
    fetcher = PoliteFetcher(float(board_options("", settings)["delay_seconds"]))
    failed = False
    for key in keys:
        board = BOARDS[key]
        print(f"Collecting {board.LABEL}.", flush=True)
        known_runs = len(run_ids)
        reader = None
        try:
            if board.USES_BROWSER:
                if browser is None:
                    raise FetchError("The dedicated Chrome window is not available.")
                reader = browser_reader(browser, key, settings)
            with connect() as conn:
                collect_board(key, conn, reader=reader or fetcher, limit=limit, run_ids=run_ids, settings=settings)
        except NotAllowed as reason:
            print(f"{board.LABEL} skipped: {reason}", flush=True)
            if len(run_ids) == known_runs:
                outcomes[key] = {"status": "skipped", "error": str(reason)}
                continue
            failed = True
        except Exception as error:  # One board's fault must not stop the remaining boards.
            reason = (str(error).splitlines() or [type(error).__name__])[0]
            print(f"{board.LABEL} collection stopped: {reason}", file=sys.stderr)
            outcomes[key] = {"status": "failed", "error": reason}
            failed = True
        finally:
            if reader is not None:
                reader.page.close()
        if len(run_ids) > known_runs:
            outcomes[key] = {"run_id": run_ids[-1]}
    return failed


def stored_filters():
    """The title filter and stored-address lookup for a preview; both only read the database."""
    try:
        with connect() as conn:
            excluded_title = title_exclusion_filter(conn)

        def known(urls):
            with connect() as conn:
                return known_job_urls(conn, urls)
        return excluded_title, known
    except Exception as error:  # A preview still works without the database.
        print(f"Preview without the stored title filter: {(str(error).splitlines() or ['no database'])[0]}", file=sys.stderr)
        return (lambda title: False), (lambda urls: set())


def preview(keys, *, browser=None, limit=None, settings=None):
    """Read the boards and print what a run would capture. Nothing is stored or remembered."""
    fetcher = PoliteFetcher(float(board_options("", settings)["delay_seconds"]))
    excluded_title, known = stored_filters()
    for key in keys:
        board = BOARDS[key]
        reader = browser_reader(browser, key, settings) if board.USES_BROWSER else fetcher
        try:
            check_permitted(board, reader)
            errors = []
            for record in new_postings(board, reader, board_options(key, settings), known=known,
                                       excluded_title=excluded_title, errors=errors, limit=limit):
                print(f"\n=== {board.LABEL} | {record['title']} | {record.get('company') or 'no company'} | "
                      f"{record.get('location') or 'no location'}\n{record['canonical_url']}\n{record['description']}")
        except FetchError as reason:
            print(f"{board.LABEL} stopped: {reason}", file=sys.stderr)
        finally:
            if board.USES_BROWSER:
                reader.page.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", action="append", choices=sorted(BOARDS),
                        help="Board to collect. Repeat for several. Default: all community boards.")
    parser.add_argument("--days", type=int, help="Look back this many days instead of each board's configured range.")
    parser.add_argument("--limit", type=int, help="Stop each board after this many new postings.")
    parser.add_argument("--preview", action="store_true", help="Print the postings without storing them.")
    parser.add_argument("--cdp", default=SETTINGS["workflow"]["cdp_url"])
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be positive.")
    if args.days is not None and args.days < 1:
        parser.error("--days must be positive.")
    keys = list(dict.fromkeys(args.source or BOARDS))
    settings = SETTINGS
    if args.days is not None:
        community = SETTINGS.get("community", {})
        settings = {**SETTINGS, "community": {**community, **{
            key: {**community.get(key, {}), "max_age_days": args.days, "max_pages": 500} for key in keys}},
            **{key: {**SETTINGS[key], "max_age_days": args.days} for key in keys if key in SETTINGS}}
    action = preview if args.preview else collect_boards

    if not any(BOARDS[key].USES_BROWSER for key in keys):
        return int(bool(action(keys, limit=args.limit, settings=settings)))
    from playwright.sync_api import Error, sync_playwright
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.connect_over_cdp(args.cdp, timeout=5000)
            return int(bool(action(keys, browser=browser, limit=args.limit, settings=settings)))
    except Error as error:
        print(f"Could not use the dedicated Chrome window: {str(error).splitlines()[0]}", file=sys.stderr)
        return 1
