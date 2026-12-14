"""Application events: each reply about an application, and the outcome they add up to.

    python -m storage.application_events events.json

reads a JSON list of events found in a mailbox and stores the new ones. Each item names the
job by `job_id` or `capture_id` and gives `kind`, `happened_at` (ISO 8601 with an offset),
`message_id`, and optionally `sender_domain` and `subject`. Message text is never stored.
"""
import argparse
import json
from datetime import datetime
from pathlib import Path

# Stored value and label. An acknowledgement only confirms that the application arrived, so it is not a reply.
KINDS = (("acknowledged", "Application received"), ("recruiter_call", "Recruiter reply"), ("interview", "Interview"),
         ("offer", "Offer"), ("rejected", "Rejected"))
LABELS = dict(KINDS)
# The order an application moves through; a rejection can follow any of them.
STAGES = ("recruiter_call", "interview", "offer")
SOURCES = ("manual", "gmail")
SUBJECT_LENGTH = 200


def next_outcome(current, current_at, kind, happened_at):
    """The job's outcome and its time after an event, or None when the event leaves them as they are.

    The outcome only moves forward: a recruiter's follow-up after an interview does not undo the interview.
    A rejection, or anything after a rejection, counts when it came later than the current outcome.
    The same outcome seen earlier moves its time back, so the time is that of the first such reply.
    """
    if kind == "acknowledged":
        return None
    if current is None:
        return kind, happened_at
    if kind == current:
        return (kind, happened_at) if happened_at < current_at else None
    if "rejected" in (kind, current):
        return (kind, happened_at) if happened_at > current_at else None
    return (kind, happened_at) if STAGES.index(kind) > STAGES.index(current) else None


def record(conn, job_id, kind, happened_at, *, source="manual", message_id=None, sender_domain=None, subject=None):
    """Store one event and move the job's outcome on. Returns False for a stored email or a job not applied to."""
    if kind not in LABELS or source not in SOURCES:
        raise ValueError("Invalid application event.")
    if happened_at.tzinfo is None:
        raise ValueError("An application event needs a time with an offset.")
    if source != "manual" and not message_id:
        raise ValueError("An email event needs its message id.")
    with conn.transaction():
        job = conn.execute(
            "SELECT outcome, outcome_at FROM public.linkedin_jobs WHERE id = %s AND applied_at IS NOT NULL FOR UPDATE",
            (job_id,)).fetchone()
        if job is None:
            return False
        stored = conn.execute(
            """INSERT INTO public.application_events (job_id, kind, happened_at, source, message_id, sender_domain, subject)
               VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT (job_id, message_id) DO NOTHING RETURNING id""",
            (job_id, kind, happened_at, source, message_id, (sender_domain or "").lower() or None,
             (subject or "").strip()[:SUBJECT_LENGTH] or None)).fetchone()
        if stored is None:
            return False
        change = next_outcome(job[0], job[1], kind, happened_at)
        if change:
            conn.execute("UPDATE public.linkedin_jobs SET outcome = %s, outcome_at = %s WHERE id = %s", (*change, job_id))
    return True


def for_job(conn, job_id):
    """A job's events, oldest first: (kind, happened_at, source, sender_domain, subject)."""
    return conn.execute(
        """SELECT kind, happened_at, source, sender_domain, subject FROM public.application_events
           WHERE job_id = %s ORDER BY happened_at, id""", (job_id,)).fetchall()


def recent(conn, limit=40):
    """The latest events of jobs still marked as applied: (capture_id, title, company, kind, happened_at, source, sender_domain, subject)."""
    return conn.execute(
        """SELECT capture.id, capture.title, capture.company, e.kind, e.happened_at, e.source, e.sender_domain, e.subject
           FROM public.application_events AS e
           JOIN public.linkedin_jobs AS j ON j.id = e.job_id AND j.applied_at IS NOT NULL
           JOIN LATERAL (SELECT c.id, c.title, c.company FROM public.linkedin_job_captures AS c
                         WHERE c.job_id = j.id ORDER BY c.match_score IS NULL, c.captured_at DESC LIMIT 1) AS capture ON true
           ORDER BY e.happened_at DESC, e.id DESC LIMIT %s""", (limit,)).fetchall()


def job_of(conn, item):
    if item.get("job_id") is not None:
        return int(item["job_id"])
    row = conn.execute("SELECT job_id FROM public.linkedin_job_captures WHERE id = %s", (int(item["capture_id"]),)).fetchone()
    if row is None:
        raise ValueError(f"Capture {item['capture_id']} does not exist.")
    return row[0]


def store(conn, items, source="gmail"):
    """Store events oldest first, so each outcome moves on in the order the replies came. Returns (stored, skipped)."""
    stored = 0
    for item in sorted(items, key=lambda item: datetime.fromisoformat(item["happened_at"])):
        stored += record(conn, job_of(conn, item), item["kind"], datetime.fromisoformat(item["happened_at"]), source=source,
                         message_id=item["message_id"], sender_domain=item.get("sender_domain"), subject=item.get("subject"))
    return stored, len(items) - stored


def main(argv=None):
    from storage.postgres import connect

    parser = argparse.ArgumentParser(description="Store application replies found in a mailbox.")
    parser.add_argument("file", type=Path, help="JSON list of events.")
    parser.add_argument("--source", choices=[name for name in SOURCES if name != "manual"], default="gmail")
    args = parser.parse_args(argv)
    with connect() as conn:
        stored, skipped = store(conn, json.loads(args.file.read_text(encoding="utf-8")), args.source)
    print(f"Stored {stored} application events. Skipped {skipped} already stored or not applied to.")


if __name__ == "__main__":
    main()
