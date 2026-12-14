"""Applications: every job applied to, what came of it, and which scores, sources and companies reply."""

from datetime import datetime
from html import escape

from storage import application_events
from storage.visibility import DISPLAY_SCORE, SYDNEY

# Stored value and label, in the order an application moves through them. An acknowledgement is an event, not an outcome.
OUTCOMES = tuple(kind for kind in application_events.KINDS if kind[0] != "acknowledged")
LABELS = dict(OUTCOMES)
# An application without a reply for longer than this is unlikely to get one.
QUIET_DAYS = 14
BANDS = (("75 and over", 75, 101), ("60 to 74", 60, 75), ("Under 60", 0, 60))


def set_outcome(conn, capture_id, outcome):
    """Record the outcome of the application behind a capture; '' returns it to waiting. Returns False when not applied.

    Saving the outcome a job already has changes nothing, so the time of the reply that set it is kept.
    """
    if outcome and outcome not in LABELS:
        raise ValueError("Invalid application outcome.")
    outcome = outcome or None
    with conn.transaction():
        job = conn.execute(
            """SELECT j.id, j.outcome FROM public.linkedin_jobs AS j
               JOIN public.linkedin_job_captures AS c ON c.job_id = j.id
               WHERE c.id = %s AND j.applied_at IS NOT NULL FOR UPDATE OF j""", (capture_id,)).fetchone()
        if job is None:
            return False
        if job[1] != outcome:
            conn.execute(
                "UPDATE public.linkedin_jobs SET outcome = %s, outcome_at = CASE WHEN %s::text IS NULL THEN NULL ELSE now() END WHERE id = %s",
                (outcome, outcome, job[0]))
            if outcome:
                conn.execute(
                    "INSERT INTO public.application_events (job_id, kind, happened_at, source) VALUES (%s, %s, now(), 'manual')",
                    (job[0], outcome))
    return True


def load(conn):
    """One row per job applied to, with its latest scored capture: newest application first.

    A job seen again after the application is not scored again, so the latest capture alone would lose the score.
    """
    return conn.execute(
        f"""SELECT * FROM (
                SELECT DISTINCT ON (j.id) c.id, c.title, c.company, j.source, j.applied_at, j.outcome, j.outcome_at,
                       {DISPLAY_SCORE} AS score
                FROM public.linkedin_jobs AS j
                JOIN public.linkedin_job_captures AS c ON c.job_id = j.id
                WHERE j.applied_at IS NOT NULL
                ORDER BY j.id, c.match_score IS NULL, c.captured_at DESC
            ) AS applications ORDER BY applied_at DESC"""
    ).fetchall()


def outcome_form(capture_id, outcome, *, back="/applications"):
    options = "".join(
        f'<option value="{value}"{" selected" if value == (outcome or "") else ""}>{label}</option>'
        for value, label in (("", "Waiting for a reply"), *OUTCOMES)
    )
    return (f'<form class="outcome-form" action="/outcome" method="post">'
            f'<input type="hidden" name="capture_id" value="{int(capture_id)}">'
            f'<input type="hidden" name="back" value="{escape(back)}">'
            f'<select name="outcome" aria-label="Application outcome">{options}</select>'
            f'<button class="applied-button" name="action" value="set">Save</button></form>')


def tally(rows):
    """Counts for a group of applications: applied, replied, interviews (interview or offer), rejected, waiting."""
    outcomes = [row[5] for row in rows]
    return {"applied": len(rows), "replied": sum(1 for outcome in outcomes if outcome),
            "interviews": sum(1 for outcome in outcomes if outcome in ("interview", "offer")),
            "rejected": outcomes.count("rejected"), "waiting": outcomes.count(None)}


def rate(part, whole):
    return f"{round(100 * part / whole)}%" if whole else "–"


def band(score):
    if score is None:
        return "Not scored"
    return next(label for label, low, high in BANDS if low <= score < high)


def breakdown(title, first_column, groups):
    """A table of reply rates; groups is [(name, rows)]."""
    body = "".join(
        f'<tr><td>{escape(name)}</td><td class="number">{counts["applied"]}</td><td class="number">{counts["replied"]}</td>'
        f'<td class="number">{rate(counts["replied"], counts["applied"])}</td><td class="number">{counts["interviews"]}</td>'
        f'<td class="number">{counts["rejected"]}</td><td class="number">{counts["waiting"]}</td></tr>'
        for name, counts in ((name, tally(rows)) for name, rows in groups)
    )
    return (f'<h2 class="section-title">{title}</h2><div class="run-scroll"><table class="visit-table"><thead><tr>'
            f'<th>{first_column}</th><th class="number">Applied</th><th class="number">Replies</th><th class="number">Reply rate</th>'
            f'<th class="number">Interviews</th><th class="number">Rejected</th><th class="number">Waiting</th></tr></thead>'
            f'<tbody>{body}</tbody></table></div>')


def grouped(rows, key):
    groups = {}
    for row in rows:
        groups.setdefault(key(row), []).append(row)
    return groups


def day(moment):
    return moment.astimezone(SYDNEY).strftime("%d %b").lstrip("0")


def origin(source, sender_domain):
    return escape(sender_domain) if sender_domain else ("Recorded by hand" if source == "manual" else "Email")


def timeline(events):
    """A job's events as a list, oldest first; events is storage.application_events.for_job()."""
    if not events:
        return ""
    return '<ul class="event-list">' + "".join(
        f'<li><time>{day(happened_at)}</time><strong>{application_events.LABELS[kind]}</strong>'
        f'<span>{origin(source, sender_domain)}{" · " + escape(subject) if subject else ""}</span></li>'
        for kind, happened_at, source, sender_domain, subject in events) + "</ul>"


def replies(events):
    """The latest events across every application; events is storage.application_events.recent()."""
    if not events:
        return ""
    body = "".join(
        f'<tr><td>{day(happened_at)}</td><td><a class="source-link" href="/captures/{capture_id}">{escape(title)}</a></td>'
        f'<td>{escape(company or "–")}</td><td>{application_events.LABELS[kind]}</td><td>{origin(source, sender_domain)}</td>'
        f'<td>{escape(subject or "–")}</td></tr>'
        for capture_id, title, company, kind, happened_at, source, sender_domain, subject in events)
    return ('<h2 class="section-title">Latest replies</h2><div class="run-scroll"><table class="visit-table"><thead><tr>'
            '<th>Date</th><th>Job</th><th>Company</th><th>Event</th><th>From</th><th>Subject</th></tr></thead>'
            f'<tbody>{body}</tbody></table></div>')


def render(rows, now=None, events=()):
    now = now or datetime.now(SYDNEY)
    if not rows:
        return ('<div class="overline">Workspace</div><h1>Applications</h1>'
                '<p class="subtitle">No job is marked as applied yet. Mark one with the Applied button on its page.</p>')
    totals = tally(rows)
    quiet = sum(1 for row in rows if row[5] is None and (now - row[4]).days > QUIET_DAYS)
    stats = "".join(f'<div class="stat{" feature" if feature else ""}"><strong>{value}</strong><span>{label}</span></div>' for value, label, feature in (
        (totals["applied"], "applications", False),
        (f'{totals["replied"]} ({rate(totals["replied"], totals["applied"])})', "replies", True),
        (totals["interviews"], "interviews", False),
        (totals["waiting"], "waiting", False),
        (quiet, f"quiet over {QUIET_DAYS} days", False),
    ))
    by_band = grouped(rows, lambda row: band(row[7]))
    bands = [(label, by_band[label]) for label in (*(label for label, _, _ in BANDS), "Not scored") if label in by_band]
    sources = sorted(grouped(rows, lambda row: row[3]).items(), key=lambda item: -len(item[1]))
    companies = sorted(((name, group) for name, group in grouped(rows, lambda row: row[2] or "Company not named").items()
                        if len(group) > 1 or any(row[5] for row in group)), key=lambda item: (-len(item[1]), item[0]))

    def application(row):
        capture_id, title, company, source, applied_at, outcome, outcome_at, score = row
        waited = ((outcome_at or now) - applied_at).days
        return (f'<tr><td>{day(applied_at)}</td>'
                f'<td><a class="source-link" href="/captures/{capture_id}">{escape(title)}</a></td><td>{escape(company or "–")}</td>'
                f'<td>{escape(source)}</td><td class="number">{"–" if score is None else round(score)}</td>'
                f'<td class="number">{waited}</td><td>{outcome_form(capture_id, outcome)}</td></tr>')

    return f'''<div class="overline">Workspace</div><h1>Applications</h1>
<p class="subtitle">Every job marked as applied. Record what came of each one; the tables then show which scores, sources and companies reply.</p>
<div class="stats run-stats">{stats}</div>
{replies(events)}
{breakdown("Replies by match score", "Match score", bands)}
{breakdown("Replies by source", "Source", sources)}
{breakdown("Companies applied to more than once, or that replied", "Company", companies) if companies else ""}
<h2 class="section-title">Every application</h2>
<div class="run-scroll"><table class="visit-table"><thead><tr><th>Applied</th><th>Job</th><th>Company</th><th>Source</th>
<th class="number">Score</th><th class="number">Days</th><th>Outcome</th></tr></thead><tbody>{"".join(application(row) for row in rows)}</tbody></table></div>'''


def page(conn):
    return render(load(conn), events=application_events.recent(conn))
