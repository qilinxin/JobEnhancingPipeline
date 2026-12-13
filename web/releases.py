"""Show the version history behind the version label in the page header."""
from datetime import date
from html import escape

from core.releases import RELEASES, SERIES, VERSION


def page():
    sections, series = [], None
    for release in RELEASES:
        major = release["version"].split(".")[0]
        if major != series:
            series = major
            sections.append(f'<h2 class="visit-heading">{major}.x · {escape(SERIES[major])}</h2>')
        current = " current" if release["version"] == VERSION else ""
        released = date.fromisoformat(release["date"]).strftime("%d %b %Y").lstrip("0")
        changes = "".join(f"<li>{escape(change)}</li>" for change in release["changes"])
        sections.append(
            f'<section class="release" id="v{escape(release["version"])}"><h3>'
            f'<span class="release-version{current}">v{escape(release["version"])}</span>'
            f'<span class="release-title">{escape(release["title"])}</span>'
            f'<span class="release-date">{released}</span></h3><ul>{changes}</ul></section>'
        )
    return f'''<div class="overline">Workspace</div><h1>Release notes</h1>
<p class="subtitle">This Job Library runs version {escape(VERSION)}. The newest release comes first.</p>
{"".join(sections)}'''
