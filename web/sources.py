"""List the job sources with a link to each board, for the administrator."""
from html import escape

from storage.visibility import SYDNEY

LANGUAGES = {"english": "English", "chinese": "Chinese"}


def load(conn):
    return conn.execute(
        """SELECT s.name, s.language, s.url, count(DISTINCT j.id), max(c.captured_at)
           FROM public.job_sources s
           LEFT JOIN public.linkedin_jobs j ON j.source = s.name
           LEFT JOIN public.linkedin_job_captures c ON c.job_id = j.id
           GROUP BY s.name ORDER BY s.position"""
    ).fetchall()


def render(sources):
    rows = "".join(
        f'<tr><td><a class="source-link" href="{escape(url)}" target="_blank" rel="noopener">{escape(name)} ↗</a></td>'
        f'<td>{LANGUAGES.get(language, escape(language))}</td>'
        f'<td class="source-address">{escape(url.split("/")[2])}</td>'
        f'<td class="number">{jobs}</td>'
        f'<td>{latest.astimezone(SYDNEY).strftime("%d %b %Y").lstrip("0") if latest else "Nothing stored yet"}</td></tr>'
        for name, language, url, jobs, latest in sources
    )
    return f'''<div class="overline">Workspace</div><h1>Sources</h1>
<p class="subtitle">The boards the pipeline reads. A source name opens the board's job listings in a new tab.</p>
<div class="run-scroll"><table class="visit-table source-table"><thead><tr><th>Source</th><th>Language</th><th>Website</th><th class="number">Jobs stored</th><th>Last captured</th></tr></thead><tbody>{rows}</tbody></table></div>'''


def page(conn):
    return render(load(conn))
