"""Show the recorded pipeline runs: a list of them and a page for each one."""
from html import escape

from psycopg import errors
from psycopg.rows import dict_row

from collector.community.collect import LABELS as COMMUNITY_LABELS
from collector.job_boards import source_for_url
from documents.files import document_file
from storage.metadata import posting_fields
from storage.pipeline_runs import STAGES
from storage.title_blacklist import TITLE_ALLOWED
from storage.visibility import DISPLAY_SCORE, SYDNEY, VISIBLE_MIN_SCORE

LIST_LIMIT = 100
NOTE_LENGTH = 140  # The list shows the start of a problem; the run's own page shows all of it.
STATUS_LABELS = {
    "running": "Running",
    "succeeded": "Succeeded",
    "partial": "Had problems",
    "failed": "Failed",
    "skipped": "Skipped",
}
STAGE_LABELS = {
    "collection": "Collection",
    "company_review": "Company review",
    "scoring": "Scoring",
    "documents": "Documents",
}
STAGE_OUTCOMES = {"ok": "Completed", "problem": "Problem", "skipped": "Skipped", "not_run": "Not reached"}
SOURCE_LABELS = {"linkedin": "LinkedIn", "seek": "SEEK", "indeed": "Indeed", **COMMUNITY_LABELS}
# Why a saved job is or is not listed, checked in the order the library applies its rules.
LISTING = f"""CASE
    WHEN c.company_blacklisted THEN 'Hidden: company filter'
    WHEN c.clearance_required THEN 'Hidden: clearance required'
    WHEN c.capture_kind = 'duplicate' OR c.display_duplicate_of IS NOT NULL THEN 'Hidden: duplicate posting'
    WHEN NOT ({TITLE_ALLOWED}) THEN 'Hidden: title filter'
    WHEN c.match_score IS NULL THEN 'Listed, not scored yet'
    WHEN ({DISPLAY_SCORE}) < {VISIBLE_MIN_SCORE} THEN 'Hidden: score below {VISIBLE_MIN_SCORE}'
    ELSE 'Listed'
END"""
NOT_SET_UP = """<div class="overline">Workspace insights</div><h1>Pipeline runs</h1>
<p class="subtitle">Run records are not set up in this database yet.
Apply <code>storage/sql/add_pipeline_runs.sql</code> with <code>python -m storage.migrate</code>.</p>"""


def text(value):
    return escape(str(value)) if value is not None else ""


def when(value, pattern="%d %b %Y, %H:%M"):
    return value.astimezone(SYDNEY).strftime(pattern) if value else ""


def duration(started, finished):
    if not started or not finished:
        return ""
    seconds = max(0, round((finished - started).total_seconds()))
    if seconds < 1:
        return "Under 1 s"
    hours, rest = divmod(seconds, 3600)
    minutes, seconds = divmod(rest, 60)
    parts = [f"{hours} h" if hours else "", f"{minutes} min" if minutes else "", f"{seconds} s" if seconds and not hours else ""]
    return " ".join(part for part in parts if part)


def trigger_label(run):
    if run["trigger"] == "scheduled":
        return f'Scheduled {run["slot"]}' if run["slot"] else "Scheduled"
    return "Started by hand"


def fixed(value):
    """Text that stays on one line, such as a time or a duration."""
    return f'<span class="run-fixed">{text(value)}</span>'


def pill(status, label=None):
    """A coloured outcome label. The class comes from a fixed set, never from stored text."""
    kind = {"succeeded": "ok", "ok": "ok", "partial": "warn", "problem": "warn", "failed": "bad",
            "running": "live"}.get(status, "idle")
    return f'<span class="run-status {kind}">{text(label or STATUS_LABELS.get(status, status))}</span>'


def problems(run):
    """The distinct reasons a run recorded, shortest form first: its own error, then each source's."""
    reasons = [run["error_message"]] if run.get("error_message") else []
    for source in run.get("sources") or ():
        reason = (run.get("source_results") or {}).get(source, {}).get("error")
        if reason and reason not in reasons:
            reasons.append(reason)
    return reasons


def table(headings, rows):
    """Render rows of ready-made HTML cells. A heading ending in '#' marks a number column."""
    numeric = [heading.endswith("#") for heading in headings]
    number = ' class="number"'
    head = "".join(f'<th{number if flag else ""}>{text(heading.rstrip("#"))}</th>'
                   for heading, flag in zip(headings, numeric))
    body = "".join(
        "<tr>" + "".join(f'<td{number if flag else ""}>{cell}</td>' for cell, flag in zip(row, numeric)) + "</tr>"
        for row in rows
    )
    return f'<div class="run-scroll"><table class="visit-table run-table"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def render_list(runs):
    if not runs:
        return """<div class="overline">Workspace insights</div><h1>Pipeline runs</h1>
<p class="subtitle">No run has been recorded yet. The next scheduled slot or manual run will appear here.</p>"""
    latest = runs[0]
    rows = []
    for run in runs:
        reasons = problems(run)
        note = ""
        if reasons:
            first = reasons[0] if len(reasons[0]) <= NOTE_LENGTH else reasons[0][:NOTE_LENGTH].rstrip() + "…"
            note = text(first) + (f" (+{len(reasons) - 1} more)" if len(reasons) > 1 else "")
        rows.append((
            f'<a href="/runs/{run["id"]}">{fixed(when(run["started_at"]))}</a>',
            fixed(trigger_label(run)),
            pill(run["status"]),
            fixed(duration(run["started_at"], run["finished_at"])),
            run["jobs_captured"], run["new_jobs"], run["jobs_scored"], run["matches"], run["document_sets"],
            f'<span class="run-note">{note}</span>',
        ))
    stats = "".join(
        f'<div class="stat{" feature" if feature else ""}"><strong>{text(value)}</strong><span>{text(label)}</span></div>'
        for value, label, feature in (
            (latest["jobs_captured"], "jobs saved by the latest run", True),
            (latest["matches"], f'matches at {latest["min_score"]}+', False),
            (latest["document_sets"], "document sets prepared", False),
        )
    )
    return f"""<div class="overline">Workspace insights</div><h1>Pipeline runs</h1>
<p class="subtitle">Each scheduled slot and each run started by hand, newest first. Times are in Sydney time.
Latest run: {text(when(latest["started_at"]))}, {text(STATUS_LABELS.get(latest["status"], latest["status"]).lower())}.</p>
<div class="stats">{stats}</div>
{table(("Started", "Trigger", "Outcome", "Duration", "Saved#", "New#", "Scored#", "Matches#", "Documents#", "Problem"), rows)}"""


def source_rows(run):
    results = run.get("source_results") or {}
    collections = run.get("collections") or {}
    rows = []
    for source in run.get("sources") or ():
        result = results.get(source)
        if result is None:
            rows.append((text(SOURCE_LABELS.get(source, source)), pill("idle", "No result recorded"), "", "", ""))
            continue
        saved = collections.get(result.get("run_id"), {})
        rows.append((
            text(SOURCE_LABELS.get(source, source)),
            pill(result.get("status", "idle")),
            result.get("saved", 0),
            fixed(duration(saved.get("started_at"), saved.get("finished_at"))),
            f'<span class="run-note">{text(result.get("error"))}</span>',
        ))
    return rows


def job_rows(jobs):
    rows = []
    for job in jobs:
        company, _, _ = posting_fields(job)
        company = next((line.strip() for line in (company or "").splitlines() if line.strip()), "")
        title = text(job["title"])
        if not job["company_blacklisted"]:  # The capture page does not open filtered companies.
            title = f'<a href="/captures/{job["id"]}">{title}</a>'
        url = job["canonical_url"] or ""
        source = "Indeed" if url.startswith("urn:manual:indeed:") else source_for_url(url) or "LinkedIn"
        score = job["display_score"]
        ready = all(document_file(job["id"], kind) for kind in ("resume", "cover-letter"))
        rows.append((
            title, text(company), text(source),
            text({"new": "New", "repost": "Repost", "duplicate": "Duplicate"}.get(job["capture_kind"], job["capture_kind"])),
            f"{score:.2f}".rstrip("0").rstrip(".") if score is not None else "—",
            text(job["listing"]),
            "Ready" if ready else "",
        ))
    return rows


def render_detail(run, jobs):
    fields = (
        ("Outcome", pill(run["status"])),
        ("Trigger", text(trigger_label(run))),
        ("Started", text(when(run["started_at"], "%d %b %Y, %H:%M:%S"))),
        ("Finished", text(when(run["finished_at"], "%d %b %Y, %H:%M:%S")) or "Still running"),
        ("Duration", text(duration(run["started_at"], run["finished_at"])) or "—"),
        ("Document threshold", f'{run["min_score"]}+'),
    )
    metadata = "".join(f"<div><dt>{label}</dt><dd>{value}</dd></div>" for label, value in fields)
    stats = "".join(
        f'<div class="stat{" feature" if feature else ""}"><strong>{value}</strong><span>{text(label)}</span></div>'
        for value, label, feature in (
            (run["jobs_captured"], "jobs saved", True),
            (run["new_jobs"], "new postings", False),
            (run["jobs_scored"], "scored", False),
            (run["matches"], f'matches at {run["min_score"]}+', False),
            (run["document_sets"], "document sets", False),
        )
    )
    error = f'<p class="run-error">{text(run["error_message"])}</p>' if run["error_message"] else ""
    stages = table(("Stage", "Outcome"), [
        (text(STAGE_LABELS[stage]),
         pill((run["stages"] or {}).get(stage, "not_run"), STAGE_OUTCOMES.get((run["stages"] or {}).get(stage, "not_run"))))
        for stage in STAGES
    ])
    sources = source_rows(run)
    source_table = (table(("Source", "Outcome", "Saved#", "Duration", "Problem"), sources) if sources
                    else "<p>This run did not collect from any source.</p>")
    job_table = (table(("Job", "Company", "Source", "Kind", "Score#", "Job Library", "Documents"), job_rows(jobs)) if jobs
                 else "<p>This run did not save any job.</p>")
    day = run["started_at"].astimezone(SYDNEY).date().isoformat()
    return f"""<div class="detail">
<a class="back" href="/runs">‹ Back to pipeline runs</a>
<div class="overline">Pipeline run {run["id"]}</div><h1>{text(when(run["started_at"], "%A, %d %B %Y, %H:%M"))}</h1>
<dl>{metadata}</dl>{error}
<div class="stats run-stats">{stats}</div>
<h2 class="visit-heading">Stages</h2>{stages}
<h2 class="visit-heading">Sources</h2>{source_table}
<h2 class="visit-heading">Jobs saved by this run</h2>{job_table}
<nav class="detail-links" aria-label="Related pages"><a href="/?date={day}">Open captured jobs for this day</a></nav>
</div>"""


def recent(conn):
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute("SELECT * FROM public.pipeline_runs ORDER BY started_at DESC, id DESC LIMIT %s", (LIST_LIMIT,))
        return cur.fetchall()


def one(conn, run_id):
    """A run with its saved collection runs and the jobs they saved, or None."""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute("SELECT * FROM public.pipeline_runs WHERE id = %s", (run_id,))
        run = cur.fetchone()
        if run is None:
            return None
        cur.execute(
            "SELECT id, started_at, finished_at FROM public.linkedin_collection_runs WHERE id = ANY(%s)",
            (run["collection_run_ids"],),
        )
        run["collections"] = {row["id"]: row for row in cur.fetchall()}
        cur.execute(
            f"""SELECT c.id, c.title, c.company, c.location, c.posted_label, c.capture_kind, c.company_blacklisted,
                       {DISPLAY_SCORE} AS display_score, {LISTING} AS listing, j.canonical_url
                FROM public.linkedin_job_captures c JOIN public.linkedin_jobs j ON j.id = c.job_id
                WHERE c.run_id = ANY(%s)
                ORDER BY display_score DESC NULLS LAST, c.id""",
            (run["collection_run_ids"],),
        )
        return run, cur.fetchall()


def list_page(conn):
    try:
        return render_list(recent(conn))
    except errors.UndefinedTable:
        return NOT_SET_UP


def detail_page(conn, run_id):
    """The page body for one run, or None when there is no such run."""
    try:
        found = one(conn, run_id)
    except errors.UndefinedTable:
        return NOT_SET_UP
    return render_detail(*found) if found else None
