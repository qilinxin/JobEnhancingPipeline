"""Hide a posting that repeats an earlier one from another listing.

The same role often reaches the library several times: on LinkedIn and SEEK, on the
company's own page, reposted by an aggregator, or listed again a few days later under a
new address. Saving a capture already sets aside a listing whose text is identical. This
pass also merges the ones that are reworded: the same title, no conflicting city, and
nearly the same text. The earliest listing stays; the later one is kept as its duplicate
and is not reviewed or scored. Both rules look back `duplicate_window_days` days. A role
that is listed again after that was advertised again, so it is a new posting.
A listing is merged only into one that the library shows or that the applicant has
marked, so a role never disappears behind a listing that is itself hidden.

Run by the pipeline after collection. By hand:
    python -m workflow.duplicates --days 7           # report what would be merged
    python -m workflow.duplicates --days 7 --apply
"""
import argparse
from collections import defaultdict
from datetime import timedelta

from psycopg.rows import dict_row

from core.settings import SETTINGS
from scoring.match_review import overlap
from scoring.requirements import normalized
from storage.posting import REPEAT_WINDOW_DAYS as WINDOW_DAYS
from storage.postgres import connect
from storage.visibility import VISIBLE_CAPTURES

# Share of the shorter listing's sentences that the other one also has.
SAME_ROLE = float(SETTINGS["workflow"].get("duplicate_text_share", 0.8))
COLUMNS = f"""c.id, c.job_id, c.title, c.company, c.city, c.description, c.captured_at, j.source,
             j.applied_at IS NOT NULL OR j.excluded_at IS NOT NULL AS marked,
             ({VISIBLE_CAPTURES}) AS shown"""


def same_role(first, second, share=SAME_ROLE):
    """Two listings of one role: the same title, no conflicting city and nearly the same text."""
    if first["city"] and second["city"] and first["city"].casefold() != second["city"].casefold():
        return False
    return overlap(first, second) >= share


def pair_up(candidates, earlier, share=SAME_ROLE, window_days=WINDOW_DAYS):
    """[(candidate, original)] for each candidate that repeats an earlier listing of another job.

    The original is the earliest listing that the library shows or that the applicant has
    marked. A candidate merged here is not an original for a later one, and a job the
    applicant has marked is never hidden.
    """
    by_title = defaultdict(list)
    for row in sorted(earlier, key=lambda row: row["id"]):
        by_title[normalized(row["title"] or "")].append(row)
    pairs = []
    for row in sorted(candidates, key=lambda row: row["id"]):
        known = by_title[normalized(row["title"] or "")]
        original = None if row["marked"] else next((
            other for other in known
            if other["id"] < row["id"] and other["job_id"] != row["job_id"] and (other["shown"] or other["marked"])
            and row["captured_at"] - other["captured_at"] <= timedelta(days=window_days)
            and same_role(row, other, share)), None)
        if original is not None:
            pairs.append((row, original))
        elif all(other["id"] != row["id"] for other in known):
            known.append(row)
    return pairs


def find(conn, *, run_ids=None, days=None, window_days=WINDOW_DAYS):
    """Pairs among the captures of the given collection runs, or of the last `days` days."""
    with conn.cursor(row_factory=dict_row) as cur:
        scope, value = ("c.run_id = ANY(%s)", list(run_ids)) if run_ids is not None else (
            "c.captured_at >= now() - make_interval(days => %s)", days)
        cur.execute(
            f"""SELECT {COLUMNS} FROM public.linkedin_job_captures c
                JOIN public.linkedin_jobs j ON j.id = c.job_id
                WHERE {scope} AND c.capture_kind <> 'duplicate' AND c.display_duplicate_of IS NULL
                ORDER BY c.id""", (value,))
        candidates = cur.fetchall()
        if not candidates:
            return []
        first = min(row["captured_at"] for row in candidates)
        cur.execute(
            f"""SELECT {COLUMNS} FROM public.linkedin_job_captures c
                JOIN public.linkedin_jobs j ON j.id = c.job_id
                WHERE c.captured_at >= %s AND c.id <> ALL(%s)
                  AND c.capture_kind <> 'duplicate' AND c.display_duplicate_of IS NULL
                ORDER BY c.id""",
            (first - timedelta(days=window_days), [row["id"] for row in candidates]))
        return pair_up(candidates, cur.fetchall(), window_days=window_days)


def merge(conn, pairs):
    for row, original in pairs:
        conn.execute(
            """UPDATE public.linkedin_job_captures SET capture_kind = 'duplicate', display_duplicate_of = %s
               WHERE id = %s""", (original["id"], row["id"]))
    return len(pairs)


def merge_runs(conn, run_ids):
    """Merge the repeats among freshly collected captures. Returns how many were merged."""
    with conn.transaction():
        merged = merge(conn, find(conn, run_ids=run_ids))
    if merged:
        print(f"Merged {merged} posting{'' if merged == 1 else 's'} that repeat{'s' if merged == 1 else ''} an earlier listing.", flush=True)
    return merged


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--days", type=int, default=7, help="Look at captures of the last N days. Default: 7.")
    parser.add_argument("--apply", action="store_true", help="Merge the repeats. Without it they are only listed.")
    args = parser.parse_args()
    with connect() as conn:
        pairs = find(conn, days=args.days)
        for row, original in pairs:
            print(f"{row['id']} {row['source']}: {row['title']} ({row['company'] or 'company not named'}) "
                  f"repeats {original['id']} {original['source']}, {original['captured_at']:%d %b}")
        if args.apply:
            with conn.transaction():
                merge(conn, pairs)
        print(f"{len(pairs)} repeated posting{'' if len(pairs) == 1 else 's'} {'merged' if args.apply else 'found; --apply merges them'}.")


if __name__ == "__main__":
    main()
