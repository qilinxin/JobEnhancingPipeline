"""Serve a read-only view of the local PostgreSQL job captures."""

import argparse
import os
import re
from datetime import date, datetime, time, timedelta
from html import escape, unescape
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from socketserver import TCPServer
from urllib.parse import parse_qs, quote, urlencode, urlsplit

from psycopg import Error
from psycopg.rows import dict_row

from collector.linkedin_posts import author_page, find_link, post_links
from documents.files import DOCUMENT_TYPES, document_file
from web import applications, auth, releases, runs, sources, visits
from web.sample_jobs import SAMPLES, sample_job, sample_rows
from web.library_view import render_shell, render_library, source_group, day_range, admin_tabs, page_tabs, ADMIN_PAGES, CSS as LIBRARY_CSS, SCRIPT as LIBRARY_SCRIPT
from storage.blacklist import set_blacklisted
from storage.metadata import level_label, pay_label, posting_fields
from storage.postgres import connect
from storage import application_events, title_suggestions
from storage.run_health import current_problems
from storage.title_blacklist import TITLE_ALLOWED, set_title_keyword
from scoring.requirements import CATEGORY_LABELS, LEVELS
from storage.visibility import DISPLAY_SCORE, SYDNEY, VISIBLE_CAPTURES, VISIBLE_MIN_SCORE, is_thin, score_adjustments

STYLESHEET = LIBRARY_CSS
CAPTURE_PATH = re.compile(r"/captures/([0-9]{1,18})(?:/download/(resume|cover-letter))?")
RUN_PATH = re.compile(r"/runs/([0-9]{1,18})")
PUBLIC_SAMPLES = Path(__file__).resolve().parents[1] / "local/public_samples"
DOCUMENTS = {"resume": "Resume", "cover-letter": "Cover letter"}

def html(value):
    return escape(str(value)) if value is not None else ""


def public_origins(port, configured):
    origins = {f"http://127.0.0.1:{port}", f"http://localhost:{port}"}
    for origin in configured:
        origin = origin.strip().rstrip("/")
        parts = urlsplit(origin)
        if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username or parts.password or parts.path or parts.query or parts.fragment:
            raise ValueError("Public origins must be HTTP(S) origins without paths or credentials.")
        origins.add(origin)
    return origins


def local_time(value):
    return value.astimezone(SYDNEY).strftime("%Y-%m-%d %H:%M %Z")


def match_score(value):
    return f"{value:.2f}".rstrip("0").rstrip(".") if value is not None else ""


def format_match_details(value):
    items = []
    for line in (value or "").splitlines():
        line = re.sub(r"^[-*•]\s+", "", line.strip())
        if not line:
            continue
        label, separator, content = line.partition(": ")
        if label == "Score breakdown" and separator:
            breakdown = re.match(
                r"((?:[^,\n]+?\s+\d+(?:\.\d+)?/\d+(?:\.\d+)?)(?:,\s*[^,\n]+?\s+\d+(?:\.\d+)?/\d+(?:\.\d+)?)*)"
                r"(?:\.\s*|$)",
                content,
            )
            if breakdown:
                scores = "".join(f"<li>{html(score.strip())}</li>" for score in breakdown[1].split(","))
                note = content[breakdown.end():]
                extra = f"<p>{html(note)}</p>" if note else ""
                items.append(f"<li><strong>{label}</strong><ul>{scores}</ul>{extra}</li>")
                continue
        if separator and label in {"Resume evidence", "Gaps and requirements to verify"}:
            items.append(f"<li><strong>{label}</strong><div>{html(content)}</div></li>")
        else:
            items.append(f"<li>{html(line)}</li>")
    return f'<ul class="match-details">{"".join(items)}</ul>' if items else ""


def format_requirement_ledger(ledger):
    """Show compact score dimensions; retain the source ledger in PostgreSQL."""
    if not isinstance(ledger, dict) or ledger.get("version") not in (1, 2):
        return ""
    rows = []
    for category, label in [("poster", "Job poster minimums"), *CATEGORY_LABELS.items()]:
        levels = (4, 3, 2, 1) if category in {"technical", "preferred"} else (None,)
        for level in levels:
            items = [item for item in ledger.get("requirements", [])
                     if ("poster" if item.get("poster_requirement") else item["category"]) == category
                     and (level is None or item["required_level"] == level)]
            if not items:
                continue
            dimension = html(label)
            if level is not None:
                dimension += f'<small>{html(LEVELS[level])} · weight {level}</small>'
            evidence = []
            for state, status in (("met", "Evidenced"), ("partial", "Partial"), ("unverified", "To confirm")):
                names = [html(item["name"]) for item in items if item["status"] == state]
                if names:
                    evidence.append(f'<span class="evidence-summary {state}"><strong>{status}:</strong> {", ".join(names)}.</span>')
            earned = sum(item["earned"] for item in items)
            available = sum(item["available"] for item in items)
            rows.append(f'<tr><th scope="row">{dimension}</th><td class="requirement-score">{earned:.2f} / {available:.2f}</td><td>{" ".join(evidence)}</td></tr>')
    return ('<div class="requirement-ledger"><table class="requirement-table"><thead><tr><th scope="col">Dimension</th><th scope="col">Score</th><th scope="col">Evidence / gaps</th></tr></thead><tbody>'
            + ''.join(rows) + '</tbody></table>'
            + f'<p class="rubric-note">Base score {ledger["base_score"]:.2f} · Java alignment ×{ledger.get("java_factor", 1):g}. '
              'Depth weights: expert 4, proficient 3, working knowledge 2, familiarity 1. '
              '“To confirm” means not evidenced in the current master.</p></div>')


def model_label(row):
    if not row["delivery_reviewed_at"]:
        return "Pending review"
    return {
        "In-house": "In-house",
        "Client delivery": "Outsourced",
    }.get(row["reviewed_delivery_model"], "Unconfirmed")


def application_company(row):
    company, _, _ = posting_fields(row)
    company_name = unescape(company or "").split(" (", 1)[0]
    company_name = re.sub(r"[^\w]+", "_", company_name).strip("_")[:40].rstrip("_")
    return company_name or f"Job_{row['id']}"


def application_filename(row, kind, suffix, *, include_role=False):
    parts = ["William", application_company(row)]
    if include_role:
        role_words = re.findall(r"[^\W_]+", unescape(row["title"] or ""))[:2]
        parts.extend(word[:20] for word in role_words)
    parts.append("Coverletter" if kind == "cover-letter" else kind)
    return "_".join(parts) + suffix


def layout(title, body, *, history="", active=None):
    active = active or {"Company filters": "companies", "Title filters": "titles", "Visitors": "visitors",
                        "Pipeline runs": "runs", "Sources": "sources", "Applications": "applications"}.get(title, "jobs")
    if active in {key for key, _, _ in ADMIN_PAGES}:
        body = admin_tabs(active) + body
    return render_shell(title, f'<div class="workspace-page">{body}</div>', active=active, history=history)


def company_blacklist(conn):
    rows = conn.execute(
        """SELECT b.company_name, b.reason, count(c.id)
           FROM public.linkedin_company_blacklist b
           LEFT JOIN public.linkedin_job_captures c ON c.company_key = b.company_key
           GROUP BY b.company_key ORDER BY lower(b.company_name)"""
    )
    companies = "".join(
        f"""<li><div><strong>{html(name)}</strong><div>{count} hidden captures</div>
{f'<div>{html(reason)}</div>' if reason else ''}</div>
<form action="/blacklist" method="post"><input type="hidden" name="company" value="{html(name)}">
<button name="action" value="remove">Remove</button></form></li>"""
        for name, reason, count in rows
    )
    return layout("Company filters", f"""
<div class="overline">Workspace preferences</div><h1>Company filters</h1>
<p class="subtitle">Hide companies you do not want to include in your job search.</p>
<form class="blacklist-form" action="/blacklist" method="post">
  <label>Company name <input name="company" required maxlength="200"></label>
  <label>Reason <input name="reason" maxlength="500" placeholder="Optional"></label>
  <button name="action" value="add">Add company</button>
</form>
{f'<ul class="blacklist-companies">{companies}</ul>' if companies else '<p>No company filters have been added.</p>'}
""", history=detail_capture_history(conn))


def title_blacklist(conn, *, guest=False):
    rows = conn.execute("SELECT keyword FROM public.linkedin_title_blacklist ORDER BY keyword")
    if guest:
        items = "".join(f"<li><strong>{html(keyword)}</strong></li>" for keyword, in rows)
        rules = f'<ul class="blacklist-companies">{items}</ul>' if items else '<p>No title filters have been added.</p>'
        return render_shell("Title filters", f"""
<h1>Title filters</h1>
<p>Matching job titles are skipped during collection and hidden from the Job Library.</p>
{rules}
""", active="titles", guest=True, history=detail_capture_history(conn))
    items = "".join(
        f"""<li><strong>{html(keyword)}</strong>
<form action="/title-blacklist" method="post">
  <input type="hidden" name="keyword" value="{html(keyword)}">
  <button name="action" value="remove">Remove</button>
</form></li>"""
        for (keyword,) in rows
    )
    suggested = "".join(
        f"""<tr><td><strong>{html(item["keyword"])}</strong></td><td class="number">{item["jobs"]}</td>
<td class="number">{item["average"]:.0f}</td><td class="number">{item["best"]:.0f}</td>
<td>{html("; ".join(item["examples"]))}</td>
<td><form action="/title-blacklist" method="post"><input type="hidden" name="keyword" value="{html(item["keyword"])}">
<button class="applied-button" name="action" value="add">Add filter</button></form></td></tr>"""
        for item in title_suggestions.current(conn)
    )
    suggestions = f"""
<h2 class="section-title">Suggested filters</h2>
<p class="subtitle">Titles with these words were reviewed and scored at least {title_suggestions.MIN_JOBS} times. None scored above
{VISIBLE_MIN_SCORE - title_suggestions.MARGIN} and none was applied to. A filter skips such titles at collection, before they cost a review.</p>
<div class="run-scroll"><table class="visit-table"><thead><tr><th>Keyword</th><th class="number">Postings scored</th>
<th class="number">Average score</th><th class="number">Best score</th><th>Examples</th><th></th></tr></thead><tbody>{suggested}</tbody></table></div>
""" if suggested else ""
    return layout("Title filters", f"""
<div class="overline">Workspace preferences</div><h1>Title filters</h1>
<p>Matching job titles are skipped during collection and hidden from the Job Library.</p>
<form class="blacklist-form" action="/title-blacklist" method="post">
  <label>Title keyword or phrase <input name="keyword" required maxlength="200" placeholder="e.g. sales"></label>
  <button name="action" value="add">Add keyword</button>
</form>
{f'<ul class="blacklist-companies">{items}</ul>' if items else '<p>No title filters have been added.</p>'}
{suggestions}
""", history=detail_capture_history(conn))


def status_buttons(row, *, keyword=""):
    buttons = []
    for status, label, undo in (
        ("applied", "Applied", "Undo"),
        ("excluded", "Exclude", "Restore"),
    ):
        marked = row[f"{status}_at"] is not None
        action = "unmark" if marked else "mark"
        text = undo if marked else label
        endpoint = "/applied" if status == "applied" else "/excluded"
        search_field = f'<input type="hidden" name="q" value="{html(keyword)}">' if keyword else ""
        buttons.append(f"""
<form action="{endpoint}" method="post">
  <input type="hidden" name="capture_id" value="{row['id']}">
  {search_field}
  <button class="applied-button" name="action" value="{action}">{text}</button>
</form>""")
    return f'<div class="status-buttons">{"".join(buttons)}</div>'


def list_jobs(conn, selected_date, *, show_applied=False, show_excluded=False, keyword="", guest=False, samples=(),
              sources_shown="", days=1):
    status_filter = (
        "j.excluded_at IS NOT NULL" if show_excluded else
        f"j.excluded_at IS NULL AND (j.applied_at IS NOT NULL) = %s AND {VISIBLE_CAPTURES}"
    )
    status_params = () if show_excluded else (show_applied,)
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            f"""SELECT (captured_at AT TIME ZONE %s)::date AS day,
                      count(DISTINCT c.job_id) FILTER (WHERE {status_filter}) AS total
               FROM public.linkedin_job_captures c JOIN public.linkedin_jobs j ON j.id = c.job_id
               GROUP BY 1 ORDER BY 1 DESC""",
            (SYDNEY.key, *status_params),
        )
        dates = cur.fetchall()
        day = selected_date or (dates[0]["day"] if dates else datetime.now(SYDNEY).date())
        if keyword and guest:
            job_filter = f"""{status_filter}
                AND strpos(lower(concat_ws(' ', c.title, c.city, c.location,
                    array_to_string(c.key_technologies, ' '))), lower(%s)) > 0"""
            job_params = (*status_params, keyword)
        elif keyword:
            job_filter = f"""NOT c.company_blacklisted AND {TITLE_ALLOWED}
                AND strpos(lower(concat_ws(' ', c.title, c.company, c.city, c.location,
                    array_to_string(c.key_technologies, ' '), c.description)), lower(%s)) > 0"""
            job_params = (keyword,)
        else:
            days = day_range(days)
            start = datetime.combine(day - timedelta(days=days - 1), time.min, tzinfo=SYDNEY)
            end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=SYDNEY)
            job_filter = f"c.captured_at >= %s AND c.captured_at < %s AND {status_filter}"
            job_params = (start, end, *status_params)
        # public.job_sources says which language each source belongs to.
        language = source_group(sources_shown)
        postings = f"""public.linkedin_job_captures c
                   JOIN public.linkedin_jobs j ON j.id = c.job_id
                   JOIN public.job_sources s ON s.name = j.source
                   WHERE {job_filter}
                     AND c.display_duplicate_of IS NULL"""
        cur.execute(
            f"""SELECT * FROM (
                   SELECT DISTINCT ON (c.job_id)
                          c.id, title, company, location, city, posted_label, captured_at,
                          {DISPLAY_SCORE} AS display_score, delivery_reviewed_at, reviewed_delivery_model,
                          key_technologies, salary_text, description, citizenship_pr_required,
                          j.canonical_url, j.applied_at, j.excluded_at,
                          s.name AS source, s.language AS source_language
                   FROM {postings}{" AND s.language = %s" if language else ""}
                   ORDER BY c.job_id, captured_at DESC, c.id DESC
               ) AS latest
               ORDER BY display_score DESC NULLS LAST, captured_at DESC, id DESC""",
            (*job_params, language) if language else job_params,
        )
        rows = cur.fetchall()
        cur.execute(f"SELECT s.language, count(DISTINCT c.job_id) AS total FROM {postings} GROUP BY 1", job_params)
        source_counts = {row["language"]: row["total"] for row in cur.fetchall()}
        cur.execute("SELECT name, language FROM public.job_sources ORDER BY position")
        sources = [(row["name"], row["language"]) for row in cur.fetchall()]
    notices = () if guest else current_problems(conn, runs.SOURCE_LABELS)
    return render_library(rows, dates, day, show_applied=show_applied, show_excluded=show_excluded,
                          keyword=keyword, guest=guest, samples=samples, sources_shown=language,
                          sources=sources, source_counts=source_counts, days=days, notices=notices)


def detail_capture_history(conn, selected_day=None):
    """Keep the default capture-date navigation available throughout the workspace."""
    rows = conn.execute(
        f"""SELECT (c.captured_at AT TIME ZONE %s)::date AS day,
                   count(DISTINCT c.job_id) FILTER (
                       WHERE j.applied_at IS NULL AND j.excluded_at IS NULL
                         AND {VISIBLE_CAPTURES}
                   ) AS total
            FROM public.linkedin_job_captures c
            JOIN public.linkedin_jobs j ON j.id = c.job_id
            GROUP BY 1 ORDER BY 1 DESC""",
        (SYDNEY.key,),
    ).fetchall()
    return "".join(
        f'<a class="day{ " active" if day == selected_day else ""}" '
        f'href="/?date={day.isoformat()}"'
        f'{ " aria-current=page" if day == selected_day else ""}>'
        f'<span>{day:%d %B}</span><small>{total}</small></a>'
        for day, total in rows
    )


def job_detail(conn, capture_id):
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            f"""SELECT c.*, {DISPLAY_SCORE} AS display_score, j.linkedin_job_id, j.canonical_url, j.source, j.applied_at, j.excluded_at, j.outcome
               FROM public.linkedin_job_captures AS c
               JOIN public.linkedin_jobs AS j ON j.id = c.job_id
               WHERE c.id = %s AND NOT c.company_blacklisted""",
            (capture_id,),
        )
        row = cur.fetchone()
    if row is None:
        return None
    link = ""
    if urlsplit(row["canonical_url"]).scheme == "https":  # A posting entered by hand has no page to open.
        link = (
            f'<a href="{html(row["canonical_url"])}" '
            f'target="_blank" rel="noopener">View on {html(row["source"])}</a>'
        )
    elif address := find_link(row["description"]):
        # A LinkedIn post has no address of its own here: the links written in it come first, then two ways back to it.
        targets = [(url, f"Link in the post ({html(urlsplit(url).hostname)})") for url in post_links(row["description"])]
        targets.append((address, "Find the post on LinkedIn"))
        if author := author_page(row["description"]):
            targets.append((author, "Author's page"))
        link = "".join(f'<a href="{html(url)}" target="_blank" rel="noopener noreferrer">{label}</a>' for url, label in targets)
    company, _, _ = posting_fields(row)
    delivery_review = "<p>Company research pending.</p>"
    if row["delivery_reviewed_at"]:
        model = model_label(row)
        sources = "".join(
            f'<li><a href="{html(source)}">{html(urlsplit(source).netloc)}</a></li>'
            for source in (row["delivery_review_sources"] or [])
            if source.startswith("https://") and urlsplit(source).hostname
        )
        source_list = f"<ul>{sources}</ul>" if sources else ""
        delivery_review = f"<p><strong>{html(model)}</strong></p><p>{html(row['delivery_review_notes'])}</p>{source_list}"
    fields = [
        ("Company", company),
        ("City", row["city"]),
        ("Level", level_label(row)),
        ("Pay", pay_label(row)),
        ("Pay as posted", row["salary_text"]),
        ("LinkedIn job ID", row["linkedin_job_id"]),
        ("Captured", local_time(row["captured_at"])),
    ]
    metadata = "".join(
        f"<div><dt>{label}</dt><dd>{html(value)}</dd></div>" for label, value in fields if value
    )
    description = re.sub(r"\n(?:[^\S\n]*\n){2,}", "\n\n", row["description"])
    score = match_score(row["display_score"]) or "Not scored yet"
    score_note = ""
    if row["display_score"] != row["match_score"]:
        taken = "".join(f", {reason} −{points}" for reason, points in score_adjustments(row))
        score_note = f' <span>(Base score {match_score(row["match_score"])}{taken})</span>'
    details = format_match_details(row["match_details"])
    ledger = format_requirement_ledger(row.get("match_breakdown"))
    if ledger:
        details = ""
    if row["clearance_required"]:
        clearance_note = "<p>Security clearance is required by this posting.</p>"
    else:
        clearance_note = ""
        if is_thin(row["description"]):
            clearance_note = ("<p>This posting gives little detail, so the score rests on few requirements. "
                              "Read the posting before relying on the score.</p>")
        if row["citizenship_pr_required"]:
            clearance_note += "<p>This posting requires Australian citizenship, permanent residency or permanent work rights. It is scored like any other posting.</p>"
        details = details or ("" if ledger else "<p>No match details available yet.</p>")
    downloads = []
    for kind, label in DOCUMENTS.items():
        path = document_file(capture_id, kind)
        if path:
            downloads.append(
                f'<a href="/captures/{capture_id}/download/{kind}">'
                f'Download {label.lower()} ({path.suffix[1:].upper()})</a>'
            )
        else:
            downloads.append(f'<span class="document-pending">{label} not generated yet</span>')
    listings = ""
    if row["display_duplicate_of"]:
        listings = (f'<p class="other-listings">This listing repeats '
                    f'<a href="/captures/{int(row["display_duplicate_of"])}">an earlier listing of the same role</a>.</p>')
    elif others := conn.execute(
            """SELECT c.id, j.source, c.captured_at FROM public.linkedin_job_captures c
               JOIN public.linkedin_jobs j ON j.id = c.job_id
               WHERE c.display_duplicate_of = %s AND NOT c.company_blacklisted ORDER BY c.id""", (capture_id,)).fetchall():
        listings = '<p class="other-listings">Also listed: ' + ", ".join(
            f'<a href="/captures/{other_id}">{html(source)}, {captured.astimezone(SYDNEY).strftime("%d %b").lstrip("0")}</a>'
            for other_id, source, captured in others) + ".</p>"
    outcome = ""
    if row["applied_at"]:  # What came of the application is recorded where it was marked.
        applied_on = row["applied_at"].astimezone(SYDNEY).strftime("%d %B %Y").lstrip("0")
        outcome = (f'<div class="outcome-row"><span>Applied on {applied_on}</span>'
                   f'{applications.outcome_form(capture_id, row["outcome"], back=f"/captures/{capture_id}")}</div>'
                   f'{applications.timeline(application_events.for_job(conn, row["job_id"]))}')
    return layout(row["title"], f"""
<div class="detail">
<a class="back" href="/?date={row['captured_at'].astimezone(SYDNEY).date().isoformat()}">‹ Back to captured jobs</a>
<div class="overline">Opportunity overview</div><h1>{html(row['title'])}</h1>
<dl>{metadata}</dl>
<nav class="detail-links" aria-label="Job and application links">{link}{"".join(downloads)}</nav>
{listings}
{status_buttons(row)}
{outcome}
<section class="description"><h2>Match details</h2><p>Match score <strong>{score}</strong>{score_note}</p>
  {clearance_note}{details}{ledger}</section>
<section class="description"><h2>Job description</h2><div class="prewrap">{html(description)}</div></section>
<section class="description"><h2>Company research</h2>{delivery_review}</section>
</div>""", history=detail_capture_history(conn, row["captured_at"].astimezone(SYDNEY).date()))


def sample_match_page(job, *, guest, history, samples=()):
    ledger = job["ledger"]
    evidence = "".join(
        f'<tr><th scope="row">{html(item["name"])}</th>'
        f'<td>{html(item["jd_quote"])}</td>'
        f'<td>{html(item["resume_quote"] or item["explanation"])}</td>'
        f'<td>{item["earned"]:.2f} / {item["available"]:.2f}</td></tr>'
        for item in ledger["requirements"]
    )
    downloads = "".join(
        f'<a href="/samples/{html(kind)}">Download {html(label)} (DOCX)</a>'
        for kind, label in samples
    )
    reference = '<button type="button" class="sample-posting" disabled>View original posting</button>'
    download_panel = f'<nav class="detail-links" aria-label="Sample resources">{reference}{downloads}</nav>'
    return render_shell("Sample match", f"""<div class="workspace-page detail">
<a class="back" href="/sample">‹ Back to sample matches</a>
<div class="heading"><div><div class="overline">Illustrative role</div>
<h1>{html(job["title"])}</h1>
<p class="subtitle">An original composite scored with the pipeline rubric.</p></div>
<div class="stat feature"><strong>{job["display_score"]:.2f}</strong><span>match score / 100</span></div></div>
{download_panel}<section class="description"><h2>Job description</h2><div class="prewrap">{html(job["description"])}</div></section>
<section class="description"><h2>Match detail</h2>{format_requirement_ledger(ledger)}
<div class="requirement-ledger"><table class="requirement-table"><thead><tr>
<th scope="col">Requirement</th><th scope="col">What the role needs</th>
<th scope="col">Evidence / gap</th><th scope="col">Points</th></tr></thead>
<tbody>{evidence}</tbody></table></div></section></div>""", guest=guest, history=history)


class JobsHandler(BaseHTTPRequestHandler):
    def respond(self, status, body, content_type="text/html; charset=utf-8", filename=None):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        if filename:
            fallback = re.sub(r"[^a-zA-Z0-9._-]", "_", filename)
            disposition = f'attachment; filename="{fallback}"'
            if fallback != filename:
                disposition += f"; filename*=UTF-8''{quote(filename, safe='')}"
            self.send_header("Content-Disposition", disposition)
        self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'self'; script-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def token(self):
        return auth.session_token(self.headers.get("Cookie"))

    def redirect(self, destination, cookie=None):
        self.send_response(HTTPStatus.SEE_OTHER)
        self.send_header("Location", destination)
        self.send_header("Cache-Control", "no-store")
        if cookie is not None:
            self.send_header("Set-Cookie", auth.session_cookie(cookie, os.environ.get("JOB_SECURE_COOKIE") == "1"))
        self.send_header("Content-Length", "0")
        self.end_headers()

    def record_visit(self, event, path):
        """Record guest activity. A statistics failure must never interrupt the page."""
        try:
            origins = getattr(self.server, "public_origins", ())
            with connect() as conn:
                visits.record(conn, event, path, self.headers, self.client_address[0],
                              datetime.now(SYDNEY).date(), {urlsplit(origin).hostname for origin in origins})
        except Error as exc:
            self.log_error("Visitor record: %s", exc)

    def sample_path(self, kind):
        path = PUBLIC_SAMPLES / f"{kind}.docx"
        return path if kind in DOCUMENTS and path.is_file() and not path.is_symlink() else None

    def do_GET(self):
        target = urlsplit(self.path)
        if target.path == "/style.css":
            self.respond(HTTPStatus.OK, STYLESHEET, "text/css; charset=utf-8")
            return
        if target.path == "/library.css":
            self.respond(HTTPStatus.OK, LIBRARY_CSS, "text/css; charset=utf-8")
            return
        if target.path == "/library.js":
            self.respond(HTTPStatus.OK, LIBRARY_SCRIPT, "text/javascript; charset=utf-8")
            return
        capture = CAPTURE_PATH.fullmatch(target.path)
        run = RUN_PATH.fullmatch(target.path)
        try:
            if target.path == "/healthz":
                with connect() as conn:
                    conn.execute("SELECT username FROM public.web_users LIMIT 0")
                self.respond(HTTPStatus.OK, '{"status":"ok"}', "application/json; charset=utf-8")
                return
            if target.path == "/login":
                self.record_visit("landing", "/login")
                self.respond(HTTPStatus.OK, auth.login_page())
                return
            with connect() as conn:
                permissions = auth.permissions(conn, self.token())
            if not permissions:
                self.redirect("/login")
                return
            guest = "jobs:private" not in permissions
            if target.path in {"/samples/resume", "/samples/cover-letter"} and "portfolio:read" in permissions:
                kind = target.path.rsplit("/", 1)[1]
                path = self.sample_path(kind)
                if path:
                    if guest:
                        self.record_visit("download", target.path)
                    self.respond(HTTPStatus.OK, path.read_bytes(), DOCUMENT_TYPES[".docx"], f"sample-{kind}.docx")
                else:
                    self.respond(HTTPStatus.NOT_FOUND, auth.frame("Sample unavailable", "<h1>Sample unavailable</h1>"))
                return
            if "portfolio:read" in permissions and (
                target.path == "/sample" or target.path.startswith("/sample/")
            ):
                if target.path == "/sample":
                    keyword = parse_qs(target.query).get("q", [""])[0].strip()[:200]
                    rows = [row for row in sample_rows() if keyword.casefold() in
                            " ".join((row["title"], *row["key_technologies"])).casefold()]
                    with connect() as conn:
                        history = detail_capture_history(conn)
                    body = render_library(rows, [], datetime.now(SYDNEY).date(),
                                          keyword=keyword, guest=guest, demo=True, history_override=history)
                else:
                    slug = target.path.removeprefix("/sample/")
                    if slug not in SAMPLES:
                        self.respond(HTTPStatus.NOT_FOUND, auth.frame("Sample not found", "<h1>Sample not found</h1>"))
                        return
                    samples = [(kind, label) for kind, label in (
                        ("resume", "public master resume"), ("cover-letter", "public cover letter"),
                    ) if self.sample_path(kind)]
                    with connect() as conn:
                        body = sample_match_page(sample_job(slug), guest=guest,
                                                 history=detail_capture_history(conn), samples=samples)
                if guest:
                    self.record_visit("page", target.path)
                self.respond(HTTPStatus.OK, body.replace(
                    "<!-- session-controls -->", f'<div class="session-controls">{auth.LOGOUT}</div>'
                ))
                return
            if guest and (target.path not in {"/", "/title-blacklist", "/releases"} or "portfolio:read" not in permissions):
                self.respond(HTTPStatus.FORBIDDEN, auth.frame("Access denied", "<h1>Access denied</h1>"))
                return
            if target.path == "/":
                query = parse_qs(target.query)
                keyword = query.get("q", [""])[0].strip()
                if len(keyword) > 200 or "\x00" in keyword:
                    self.respond(HTTPStatus.BAD_REQUEST, layout("Invalid search", "<h1>Invalid search keyword</h1>"))
                    return
                value = query.get("date", [None])[0]
                try:
                    selected_date = date.fromisoformat(value) if value else None
                    if selected_date and not 1 < selected_date.year < 9999:
                        raise ValueError("Date is out of range")
                except ValueError:
                    self.respond(HTTPStatus.BAD_REQUEST, layout("Invalid date", "<h1>Invalid date</h1>"))
                    return
                with connect() as conn:
                    body = list_jobs(conn, selected_date, show_applied=not guest and not keyword and query.get("applied") == ["1"],
                                     show_excluded=not guest and not keyword and query.get("excluded") == ["1"],
                                     keyword=keyword, guest=guest,
                                     sources_shown=query.get("sources", [""])[0],
                                     days=query.get("days", [""])[0],
                                     samples=[(kind, label) for kind, label in DOCUMENTS.items()
                                              if guest and self.sample_path(kind)])
            elif target.path == "/blacklist":
                with connect() as conn:
                    body = company_blacklist(conn)
            elif target.path == "/title-blacklist":
                with connect() as conn:
                    body = title_blacklist(conn, guest=guest)
            elif target.path == "/releases":
                with connect() as conn:
                    body = render_shell("Release notes", f'<div class="workspace-page">{releases.page()}</div>',
                                        active="releases", history=detail_capture_history(conn), guest=guest)
            elif target.path == "/visitors":
                with connect() as conn:
                    body = layout("Visitors", visits.page(conn, SYDNEY.key), history=detail_capture_history(conn))
            elif target.path == "/runs":
                with connect() as conn:
                    body = layout("Pipeline runs", runs.list_page(conn), history=detail_capture_history(conn))
            elif target.path == "/sources":
                with connect() as conn:
                    body = layout("Sources", sources.page(conn), history=detail_capture_history(conn))
            elif target.path == "/applications":
                with connect() as conn:
                    body = layout("Applications", applications.page(conn), history=detail_capture_history(conn))
            elif run:
                with connect() as conn:
                    body = runs.detail_page(conn, int(run[1]))
                    if body is not None:
                        body = layout(f"Run {int(run[1])}", body, history=detail_capture_history(conn), active="runs")
            elif capture:
                capture_id = int(capture[1])
                kind = capture[2]
                with connect() as conn:
                    if kind:
                        with conn.cursor(row_factory=dict_row) as cur:
                            cur.execute(
                                """SELECT id, title, company, location, posted_label
                                   FROM public.linkedin_job_captures WHERE id = %s AND NOT company_blacklisted""",
                                (capture_id,),
                            )
                            row = cur.fetchone()
                        path = document_file(capture_id, kind) if row else None
                        if path:
                            try:
                                document = path.read_bytes()
                            except OSError:
                                pass
                            else:
                                with conn.cursor(row_factory=dict_row) as cur:
                                    cur.execute(
                                        """SELECT id, title, company, location, posted_label
                                           FROM public.linkedin_job_captures
                                           WHERE id <> %s AND (captured_at AT TIME ZONE %s)::date = (
                                               SELECT (captured_at AT TIME ZONE %s)::date
                                               FROM public.linkedin_job_captures WHERE id = %s
                                           )""",
                                        (capture_id, SYDNEY.key, SYDNEY.key, capture_id),
                                    )
                                    company_name = application_company(row).casefold()
                                    include_role = any(
                                        application_company(peer).casefold() == company_name
                                        and document_file(peer["id"], kind)
                                        for peer in cur
                                    )
                                filename = application_filename(row, kind, path.suffix, include_role=include_role)
                                self.respond(HTTPStatus.OK, document, DOCUMENT_TYPES[path.suffix], filename)
                                return
                        body = None
                    else:
                        body = job_detail(conn, capture_id)
            else:
                body = None
        except Error as exc:
            self.log_error("Database: %s", exc)
            self.respond(
                HTTPStatus.SERVICE_UNAVAILABLE,
                layout("Database unavailable", "<h1>Database unavailable</h1><p>Check your local PostgreSQL server and connection settings.</p>"),
            )
            return
        if body is None:
            title = "Run not found" if run else "Document not found" if capture and capture[2] else "Capture not found"
            self.respond(HTTPStatus.NOT_FOUND, layout(title, f"<h1>{title}</h1>"))
        else:
            if guest:
                self.record_visit("page", target.path)
            controls = f'<div class="session-controls">{auth.LOGOUT}</div>'
            self.respond(HTTPStatus.OK, body.replace("<!-- session-controls -->", controls))

    def do_POST(self):
        if self.path not in {"/blacklist", "/title-blacklist", "/applied", "/excluded", "/outcome", "/login", "/guest", "/logout"}:
            self.respond(HTTPStatus.NOT_FOUND, layout("Page not found", "<h1>Page not found</h1>"))
            return
        port = self.server.server_port
        origins = getattr(self.server, "public_origins", public_origins(port, []))
        origin = self.headers.get("Origin")
        fetch_site = self.headers.get("Sec-Fetch-Site")
        # An already-open page can suppress Origin through its referrer policy.
        # Use the browser's same-origin assertion only on a configured host.
        trusted_hosts = {urlsplit(value).netloc for value in origins}
        same_origin_form = (
            origin in (None, "null")
            and fetch_site == "same-origin"
            and self.headers.get("Host") in trusted_hosts
        )
        if (origin not in origins and not same_origin_form) or fetch_site == "cross-site":
            if self.path in {"/login", "/guest"}:
                self.respond(HTTPStatus.FORBIDDEN, auth.login_page(
                    "The browser blocked this sign-in request. Open Job Library directly in a browser tab and try again."
                ))
            else:
                self.respond(HTTPStatus.FORBIDDEN, layout("Request rejected", "<h1>Open Job Library to make changes.</h1>"))
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 <= length <= 8192:
                raise ValueError("Invalid form size.")
            form = parse_qs(self.rfile.read(length).decode("utf-8"), max_num_fields=20)
            action = form.get("action", [""])[0]
            with connect() as conn:
                if self.path == "/logout":
                    auth.logout(conn, self.token())
                    self.redirect("/login", "")
                    return
                if self.path in {"/login", "/guest"}:
                    username = form.get("username", [""])[0].strip().lower()
                    password = form.get("password", [""])[0]
                    if self.path == "/guest":
                        username, password = "guest", ""
                    elif username != "william" or not 0 < len(password) <= 256:
                        self.respond(HTTPStatus.UNAUTHORIZED, auth.login_page("Invalid username or password."))
                        return
                    token, status = auth.login(conn, username, password, self.token())
                    if token:
                        if username == "guest":
                            self.record_visit("guest_session", "/guest")
                        self.redirect("/", token)
                    else:
                        message = "Too many attempts. Try again in one minute." if status == 429 else "Invalid username or password."
                        self.respond(status, auth.login_page(message))
                    return
                if "jobs:write" not in auth.permissions(conn, self.token()):
                    self.respond(HTTPStatus.FORBIDDEN, auth.frame("Access denied", "<h1>Access denied</h1>"))
                    return
                if self.path == "/blacklist":
                    if action not in {"add", "remove"}:
                        raise ValueError("Invalid filter action.")
                    set_blacklisted(conn, form.get("company", [""])[0], form.get("reason", [""])[0],
                                    remove=action == "remove")
                    redirect = "/blacklist"
                elif self.path == "/title-blacklist":
                    if action not in {"add", "remove"}:
                        raise ValueError("Invalid filter action.")
                    set_title_keyword(conn, form.get("keyword", [""])[0], remove=action == "remove")
                    redirect = "/title-blacklist"
                elif self.path == "/outcome":
                    capture_id = form.get("capture_id", [""])[0]
                    if action != "set" or not re.fullmatch(r"[0-9]{1,18}", capture_id):
                        raise ValueError("Invalid application outcome.")
                    if not applications.set_outcome(conn, int(capture_id), form.get("outcome", [""])[0]):
                        self.respond(HTTPStatus.NOT_FOUND, layout("Application not found", "<h1>Application not found</h1>"))
                        return
                    back = form.get("back", [""])[0]
                    redirect = back if back == f"/captures/{int(capture_id)}" else "/applications"
                else:
                    capture_id = form.get("capture_id", [""])[0]
                    if action not in {"mark", "unmark"} or not re.fullmatch(r"[0-9]{1,18}", capture_id):
                        raise ValueError("Invalid application action.")
                    status_column = "excluded_at" if self.path == "/excluded" else "applied_at"
                    # Undoing an application also forgets what came of it.
                    clear_outcome = ", outcome = NULL, outcome_at = NULL" if (status_column, action) == ("applied_at", "unmark") else ""
                    capture = conn.execute(
                        f"""UPDATE public.linkedin_jobs AS j
                           SET {status_column} = CASE WHEN %s THEN COALESCE(j.{status_column}, now()) ELSE NULL END
                               {clear_outcome}
                           FROM public.linkedin_job_captures AS c
                           WHERE c.id = %s AND c.job_id = j.id AND NOT c.company_blacklisted
                           RETURNING c.captured_at""",
                        (action == "mark", int(capture_id)),
                    ).fetchone()
                    if capture is None:
                        self.respond(HTTPStatus.NOT_FOUND, layout("Capture not found", "<h1>Capture not found</h1>"))
                        return
                    captured_at, = capture
                    redirect = f"/?date={captured_at.astimezone(SYDNEY).date().isoformat()}"
                    # A view of several days returns to the same days, not to the capture's own day.
                    if (days := day_range(form.get("days", [""])[0])) > 1:
                        redirect = f"/?date={date.fromisoformat(form.get('date', [''])[0]).isoformat()}&days={days}"
                    if keyword := form.get("q", [""])[0]:
                        redirect = "/?" + urlencode({"q": keyword})
                    elif action == "unmark":
                        redirect += "&excluded=1" if status_column == "excluded_at" else "&applied=1"
                    if group := source_group(form.get("sources", [""])[0]):
                        redirect += "&sources=" + group
        except ValueError as exc:
            self.respond(HTTPStatus.BAD_REQUEST, layout("Invalid request", f"<p>{html(exc)}</p>"))
            return
        except Error as exc:
            self.log_error("Database: %s", exc)
            self.respond(HTTPStatus.SERVICE_UNAVAILABLE, layout("Database unavailable", "<h1>Database unavailable</h1>"))
            return
        self.redirect(redirect)


class LocalJobsServer(ThreadingHTTPServer):
    def server_bind(self):
        # A loopback-only server already has its address. Skip reverse DNS.
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1", help="Bind address; containers use 0.0.0.0.")
    parser.add_argument("--public-origin", action="append", default=None, help="Additional trusted browser origin for a published port or reverse proxy.")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    configured = args.public_origin if args.public_origin is not None else [value for value in os.environ.get("PUBLIC_ORIGINS", "").split(",") if value.strip()]
    origins = public_origins(args.port, configured)
    with LocalJobsServer((args.host, args.port), JobsHandler) as server:
        server.public_origins = origins
        print(f"Job Library http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
