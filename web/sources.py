"""List the job sources with a link to each board, for the administrator."""
from html import escape

from collector import careers
from collector.community.collect import board_options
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


def company_pages(options=None):
    """The configured companies as (name, career page address), in the order of the settings file."""
    options = board_options(careers.KEY) if options is None else options
    return [(name, careers.career_page(platform, board)) for name, platform, board in careers.companies(options)]


def render(sources, companies=()):
    def row(name, language, url, jobs, latest):
        if url:
            link = f'<a class="source-link" href="{escape(url)}" target="_blank" rel="noopener">{escape(name)} ↗</a>'
            website = escape(url.split("/")[2])
        else:  # Company careers has no single site; its companies are linked below the table.
            link = f'<a class="source-link" href="#companies">{escape(name)}</a>'
            website = f"{len(companies)} company page{'' if len(companies) == 1 else 's'}"
        captured = latest.astimezone(SYDNEY).strftime("%d %b %Y").lstrip("0") if latest else "Nothing stored yet"
        return (f'<tr><td>{link}</td><td>{LANGUAGES.get(language, escape(language))}</td>'
                f'<td class="source-address">{website}</td><td class="number">{jobs}</td><td>{captured}</td></tr>')

    rows = "".join(row(*source) for source in sources)
    links = "".join(
        f'<a class="source-link company-link" href="{escape(url)}" target="_blank" rel="noopener">{escape(name)} ↗</a>'
        for name, url in companies
    )
    company_list = f'''<h2 id="companies" class="section-title">Company career pages</h2>
<p class="subtitle">Engineering roles in Australia are read from these companies' own job pages. The list is in config/workflow.toml.</p>
<div class="company-links">{links}</div>''' if companies else ""
    return f'''<div class="overline">Workspace</div><h1>Sources</h1>
<p class="subtitle">The boards the pipeline reads. A source name opens the board's job listings in a new tab.</p>
<div class="run-scroll"><table class="visit-table source-table"><thead><tr><th>Source</th><th>Language</th><th>Website</th><th class="number">Jobs stored</th><th>Last captured</th></tr></thead><tbody>{rows}</tbody></table></div>
{company_list}'''


def page(conn):
    return render(load(conn), company_pages())
