"""Render the live Job Library using the approved preview layout."""
import re
from collections import Counter
from datetime import timedelta
from html import escape, unescape
from pathlib import Path
from urllib.parse import urlencode

from core.releases import VERSION
from documents.files import document_file
from storage.metadata import level_label, pay_label, posting_fields
from storage.visibility import SYDNEY, is_thin

CSS = Path(__file__).with_name('library.css').read_text()
SCRIPT = Path(__file__).with_name('library.js').read_text()


def icon(name):
    paths = {
        'search': '<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/>',
        'shield': '<path d="M12 3 5 6v5.5c0 4.3 2.9 7.6 7 9.5 4.1-1.9 7-5.2 7-9.5V6z"/><path d="m9 12 2 2 4-4"/>',
        'calendar': '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18M8 3v4M16 3v4"/>',
        'briefcase': '<rect x="3" y="7" width="18" height="14" rx="2"/><path d="M8 7V4h8v3M3 12h18"/>',
        'list': '<path d="M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01"/>',
        'grid': '<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>',
        'sliders': '<path d="M3 6h18M3 12h18M3 18h18M8 3v6M16 9v6M9 15v6"/>',
        'activity': '<path d="M3 12h4l3-8 4 16 3-8h4"/>',
        'tag': '<path d="M20.6 13.4 13.4 20.6a2 2 0 0 1-2.8 0L3 13V3h10l7.6 7.6a2 2 0 0 1 0 2.8Z"/><path d="M7.5 7.5h.01"/>',
    }
    return f'<svg viewBox="0 0 24 24" aria-hidden="true">{paths[name]}</svg>'


def safe(value):
    return escape(str(value)) if value is not None else ''


# The list can show one language's boards. public.job_sources gives each source its language;
# these are the names the page shows for the two languages.
SOURCE_GROUPS = {'english': ('English', 'English job boards'), 'chinese': ('Chinese', 'Chinese community boards')}


# The list shows one capture day, or the days up to and including it.
RANGES = (1, 3, 7)


def day_range(value):
    """The number of days a request names, or 1 for a single day."""
    return int(value) if str(value) in {str(days) for days in RANGES} else 1


def range_label(day, days):
    first = day - timedelta(days=days - 1)
    if days == 1:
        return day.strftime('%A, %d %B %Y')
    start = f'{first.day} {first:%B %Y}' if first.year != day.year else f'{first.day} {first:%B}' if first.month != day.month else str(first.day)
    return f'{start} – {day.day} {day:%B %Y}'


def source_group(value):
    """The language a request names, or '' for every source."""
    return value if value in SOURCE_GROUPS else ''


# The administrator's pages share one sidebar entry and switch between each other with these tabs.
ADMIN_PAGES = (('runs', '/runs', 'Pipeline runs'), ('sources', '/sources', 'Sources'), ('visitors', '/visitors', 'Visitors'),
               ('companies', '/blacklist', 'Company filters'), ('titles', '/title-blacklist', 'Title filters'))


def page_tabs(label, pages, active):
    return f'<nav class="filter-tabs" aria-label="{label}">' + ''.join(
        f'<a href="{url}" class="filter-tab{" active" if key == active else ""}"'
        + (' aria-current="page"' if key == active else '') + f'>{name}</a>'
        for key, url, name in pages
    ) + '</nav>'


def admin_tabs(active):
    return page_tabs('Admin pages', ADMIN_PAGES, active)


def render_shell(title, body, *, active='jobs', history='', script=False, guest=False):
    # A guest has no Admin entry and may read the title filters, so those keep an entry of their own for a guest.
    if guest and active == 'titles':
        active = 'filters'
    elif active in {key for key, _, _ in ADMIN_PAGES}:
        active = 'admin'
    items = []
    for key, url, label, symbol in (
        ('jobs', '/', 'Captured jobs', 'briefcase'),
        ('applications', '/applications', 'Applications', 'list'),
        ('filters', '/title-blacklist', 'Filters', 'sliders'),
        ('admin', ADMIN_PAGES[0][1], 'Admin', 'shield'),
    ):
        if key in ({'admin', 'applications'} if guest else {'filters'}):
            continue
        classes = 'navitem active' if key == active else 'navitem'
        content = f'{icon(symbol)}<span>{label}</span>'
        if guest:
            items.append(f'<a class="{classes}" href="{url}">{content}</a>')
        else:
            current = ' aria-current="page"' if key == active else ''
            items.append(f'<a class="{classes}" href="{url}"{current}>{content}</a>')
    navigation = ''.join(items)
    if guest:
        history = '<a class="day" href="/sample"><span>Sample match</span></a>' + history
    history = f'<div class="eyebrow">Capture history</div><nav class="dates" aria-label="Capture dates">{history}</nav>' if history else ''
    scripts = '<script src="/library.js" defer></script>' if script else ''
    mobile_nav = '<nav class="mobile-nav" aria-label="Workspace navigation">' + navigation + '</nav>'
    footer = '<strong>Guest preview</strong>' if guest else '<strong>Private job workspace</strong>'
    if guest:
        mobile_nav = ''
    workspace_label = 'Guest preview' if guest else 'Personal workspace'
    version = (f'<a class="version-link" href="/releases" title="Release notes for version {VERSION}" '
               f'aria-label="Version {VERSION}: open the release notes">{icon("tag")}<span>v{VERSION}</span></a>')
    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{safe(title)} · Job Library</title><link rel="stylesheet" href="/library.css">{scripts}</head><body>
<aside class="sidebar"><a href="/" class="brand"><span class="brandmark">JL</span>Job Library</a>{navigation}{history}<div class="sidebarfooter">{footer}</div></aside>
<div class="shell"><header class="topbar"><div class="breadcrumb"><a href="/">Workspace</a><span>/</span><strong>{safe(title)}</strong></div><a href="/" class="mobilebrand"><span class="brandmark">JL</span>Job Library</a><div class="topbar-session">{version}<span class="workspace-label">{workspace_label}</span><!-- session-controls --></div></header>{mobile_nav}<main>{body}</main></div></body></html>'''


def render_library(rows, dates, day, *, show_applied=False, show_excluded=False, keyword='', guest=False, samples=(), demo=False, history_override=None,
                   sources_shown='', sources=(), source_counts=None, days=1, notices=()):
    """rows hold the chosen language only; sources lists (name, language) and source_counts the roles in each language."""
    sources_shown = '' if demo else source_group(sources_shown)
    days = 1 if demo or keyword else day_range(days)
    first_day = day - timedelta(days=days - 1)

    def view_url(view='', capture_day=day, group=None, span=None):
        query = {'date': capture_day.isoformat()}
        if (span := days if span is None else span) > 1: query['days'] = span
        if view: query[view] = '1'
        if group := sources_shown if group is None else group: query['sources'] = group
        return '/?' + urlencode(query)

    # Each language's count covers the whole view, so the switch shows what the other language holds.
    if source_counts is None:
        source_counts = Counter(row.get('source_language') for row in rows)

    read_only = guest or demo
    current = 'excluded' if show_excluded else 'applied' if show_applied else ''
    heading = 'Sample match' if demo else 'Search results' if keyword else {'excluded': 'Excluded jobs', 'applied': 'Applied jobs', '': 'Captured jobs'}[current]
    links = []
    date_options = []
    for entry in dates:
        capture_day = entry['day']
        active = not keyword and capture_day == day
        url = safe(view_url(current, capture_day))
        in_range = not keyword and not active and first_day <= capture_day < day
        links.append(f'<a class="day{ " active" if active else " inrange" if in_range else ""}" href="{url}"{ " aria-current=page" if active else ""}><span>{capture_day:%d %B}</span><small>{entry["total"]}</small></a>')
        date_options.append(f'<option value="{url}"{ " selected" if capture_day == day else ""}>{capture_day:%d %B %Y} · {entry["total"]} jobs</option>')
    strong = sum(r['display_score'] is not None and r['display_score'] >= 75 for r in rows)
    ready = 0
    per_source = Counter()
    cards = []
    for row in rows:
        company, location, _ = posting_fields(row)
        company = next((line.strip() for line in (company or '').splitlines() if line.strip() and line.strip() != row['title']), 'Company not stated')
        company = unescape(company)
        initials = ''.join(part[0] for part in re.findall(r'\w+', company)[:2]).upper()
        if guest:
            company = initials[:1] or '—'
            initials = company
        source = 'Sample' if demo else row['source']
        per_source[source] += 1
        score = row['display_score']
        score_number = float(score) if score is not None else -1
        score_text = f'{score_number:.2f}'.rstrip('0').rstrip('.') if score is not None else '—'
        docs = {} if demo else {kind: document_file(row['id'], kind) for kind in ('resume', 'cover-letter')}
        complete = bool(docs) and all(docs.values()); ready += int(complete)
        document_links = ''.join(f'<a href="/captures/{row["id"]}/download/{kind}">{label}</a>' for kind, label in (('resume','Resume'), ('cover-letter','Cover letter')) if docs.get(kind))
        if guest:
            document_links = 'Documents ready' if complete else ''
        title = safe(row['title'])
        if demo:
            title_markup = f'<a href="/sample/{safe(row["sample_slug"])}">{title}</a>'
        else:
            title_markup = title if guest else f'<a href="/captures/{row["id"]}">{title}</a>'
        model = {'In-house':'In-house', 'Client delivery':'Outsourced'}.get(row['reviewed_delivery_model'], 'Unconfirmed') if row['delivery_reviewed_at'] else 'Pending review'
        mode_match = re.search(r'\b(hybrid|remote|on[ -]site)\b', location or '', re.I)
        city = row['city'] or location or 'Location not stated'
        mode = ' · ' + mode_match[0].title() if mode_match and mode_match[0].lower() not in city.lower() else ''
        captured = f'<span class="dot">·</span><span>{row["captured_at"].astimezone(SYDNEY):%d %b %Y}</span>' if (keyword or days > 1) and not demo else ''
        tags = ''.join(f'<span class="tag">{safe(t)}</span>' for t in (row['key_technologies'] or []))
        facts = ''.join(f'<span class="fact">{safe(fact)}</span>' for fact in (level_label(row), pay_label(row)) if fact)
        if row.get('citizenship_pr_required'):
            facts += '<span class="fact flag">Citizenship or PR required</span>'
        if is_thin(row.get('description')):
            facts += '<span class="fact flag" title="A short posting: the score rests on few requirements">Limited detail</span>'
        forms = []
        for status in ('applied', 'excluded'):
            if read_only:
                label = 'Mark applied' if status == 'applied' else 'Exclude'
                forms.append(f'<button type="button" disabled>{label}</button>')
                continue
            marked = row[f'{status}_at'] is not None
            label = ('Undo applied' if marked else 'Mark applied') if status == 'applied' else ('Restore' if marked else 'Exclude')
            search_field = f'<input type="hidden" name="q" value="{safe(keyword)}">' if keyword else ''
            if sources_shown:
                search_field += f'<input type="hidden" name="sources" value="{sources_shown}">'
            if days > 1:
                search_field += f'<input type="hidden" name="date" value="{day.isoformat()}"><input type="hidden" name="days" value="{days}">'
            forms.append(f'<form action="/{status}" method="post"><input type="hidden" name="capture_id" value="{row["id"]}">{search_field}<button name="action" value="{ "unmark" if marked else "mark"}" aria-label="{safe(label)}: {safe(row["title"])}">{label}</button></form>')
        cards.append(f'''<article class="jobrow" data-source="{safe(source)}" data-score="{score_number}">
<div class="jobmain"><div class="companyicon" aria-hidden="true">{safe(initials)}</div><div class="jobinfo">
<h2 class="jobtitle">{title_markup}</h2>
<div class="companyline"><span>{safe(company)}</span><span class="dot">·</span><span>{safe(city)}{safe(mode)}</span><span class="source{ ' linkedin' if source == 'LinkedIn' else ''}">{safe(source)}</span>{facts}{captured}</div>
<div class="tags">{tags}<span class="type"><i></i>{model}</span><span class="documentlinks">{document_links or 'Documents not generated'}</span></div></div></div>
<div class="score{ ' pending' if score is None else ''}" aria-label="Match score: {score_text}"><strong>{score_text}</strong><small>{'PENDING' if score is None else 'MATCH SCORE'}</small><progress class="scoreline" max="100" value="{max(0,min(100,score_number))}" aria-label="Match score progress"></progress></div>
<div class="actions"><div class="status-buttons">{''.join(forms)}</div></div></article>''')
    navigation = []
    for value, label in (('', 'Captured jobs'), ('applied', 'Applied'), ('excluded', 'Excluded')):
        active = current == value and not keyword
        if read_only and value:
            navigation.append(f'<span class="tab" aria-disabled="true">{label}</span>')
            continue
        navigation.append(f'<a class="tab" href="{safe(view_url(value))}"{ " aria-current=page" if active else ""}>{label}</a>')
    list_url = '/sample' if demo else view_url()
    clear = f'<a class="clearsearch" href="{safe(list_url)}">Clear search for “{safe(keyword)}”</a>' if keyword else ''
    empty = '<p class="empty">No jobs match this view. Choose another capture date or search across all dates.</p>' if not rows else ''
    date_label = 'Illustrative dataset' if demo else 'Across all capture dates' if keyword else range_label(day, days)
    # One line under the title says what the view holds; counts that are zero are left out.
    counts = [(len(rows), 'roles', ''), (strong, '75+ matches', ' feature'), (ready, 'document sets', '')]
    counts += [(count, label, '') for count, label in (
        (sum(row['display_score'] is None for row in rows), 'not scored'),
        (sum(bool(row.get('citizenship_pr_required')) for row in rows), 'citizenship or PR'),
    ) if count]
    stats = ''.join(f'<div class="stat{kind}"><strong>{count}</strong><span>{label}</span></div>' for count, label, kind in counts)
    if len(per_source) > 1:
        stats += '<div class="stat"><span>' + ' · '.join(f'{safe(name)} {count}' for name, count in per_source.most_common()) + '</span></div>'
    source_options = ''.join(f'<option>{safe(name)}</option>' for name, language in sources
                             if not sources_shown or language == sources_shown)

    def group_url(group):
        if keyword:
            return '/?' + urlencode({'q': keyword, **({'sources': group} if group else {})})
        return view_url(current, group=group)
    groups = '' if demo else '<nav class="sourcegroups" aria-label="Source language">' + ''.join(
        f'<a href="{safe(group_url(group))}" title="{hint}"{" aria-current=page" if group == sources_shown else ""}>{label} <small>{count}</small></a>'
        for group, (label, hint), count in (('', ('All', 'Every source'), sum(source_counts.values())),
                                            *((group, names, source_counts.get(group, 0)) for group, names in SOURCE_GROUPS.items()))
    ) + '</nav>'
    group_field = f'<input type="hidden" name="sources" value="{sources_shown}">' if sources_shown else ''
    ranges = '' if demo or keyword else '<nav class="sourcegroups ranges" aria-label="Days shown">' + ''.join(
        f'<a href="{safe(view_url(current, span=span))}" title="{"This capture day" if span == 1 else f"The {span} days up to this date"}"'
        f'{" aria-current=page" if span == days else ""}>{span} day{"" if span == 1 else "s"}</a>' for span in RANGES
    ) + '</nav>'
    subtitle = '<p class="subtitle">Explore five original roles and open each card for its scoring breakdown.</p>' if demo else ''
    attention = ''
    if notices:  # What the recent pipeline runs left wrong; shown to the owner only.
        attention = ('<div class="health-notice" role="status"><strong>Needs attention</strong><ul>'
                     + ''.join(f'<li>{safe(notice)}</li>' for notice in notices)
                     + '</ul><a href="/runs">Open pipeline runs</a></div>')
    body = f'''{attention}<div class="heading summary"><div class="headline"><h1>{heading}</h1><span class="daylabel">{date_label}</span>{ranges}</div><div class="stats">{stats}</div></div>{subtitle}
<div class="mobilehistory"><label for="captureDate" class="searchlabel">Capture date</label><select id="captureDate">{''.join(date_options)}</select></div>
<div class="toolbar"><form class="job-search" method="get" action="/" role="search"><label class="search"><span class="searchlabel">Search all capture dates</span>{icon('search')}<input name="q" type="search" maxlength="200" value="{safe(keyword)}" placeholder="Search all dates: title, company or technology…"></label>{group_field}<button class="searchbutton">Search</button></form>{groups}<select id="source" class="select" aria-label="Filter source"><option value="all">All sources</option>{source_options}</select><select id="minimum" class="select" aria-label="Minimum match score"><option value="-1">Any score</option><option value="75">75+ matches</option><option value="85">85+ matches</option></select><div class="viewtoggle" aria-label="List density"><button id="comfortable" aria-label="Comfortable layout" aria-pressed="true">{icon('grid')}</button><button id="compact" aria-label="Compact layout" aria-pressed="false">{icon('list')}</button></div></div>{clear}
<nav class="tabsbar" aria-label="Job status">{navigation[0]}<button class="tab" id="shortlist" aria-pressed="false">75+ matches <small>{strong}</small></button>{''.join(navigation[1:])}<span class="sort">Sorted by <strong>best match ↓</strong></span></nav>
<div class="listmeta"><strong id="showing">{len(rows)} opportunities</strong><span class="local-filter-note">Source and score filters apply to this view</span></div><section class="list" aria-label="Job list">{''.join(cards)}{empty}<p class="empty" id="filteredEmpty" hidden>No jobs match these filters. Try another source or match score.</p></section><footer class="footer"><span class="hint">{date_label}</span><button class="reset" id="resetFilters">Reset filters</button></footer>'''
    if demo:
        body = (body.replace('action="/" role="search"', 'action="/sample" role="search"')
                .replace('Search all dates: title, company or technology…', 'Search sample roles…')
                .replace('Search all capture dates', 'Search sample roles')
                .replace('<option value="all">All sources</option>', '<option value="all">All sources</option><option>Sample</option>')
                .replace('Documents not generated', 'Illustrative role'))
    history = ''.join(links) if history_override is None else history_override
    if guest:
        body = body.replace('title, company or technology', 'title, location or technology')
        downloads = ''.join(f'<a href="/samples/{safe(kind)}">{safe(label)} template</a>'
                            for kind, label in samples)
        if downloads:
            body += f'<div class="toolbar documentlinks">{downloads}</div>'
        return render_shell(heading, body, history=history, script=True, guest=True)
    return render_shell(heading, body, history=history, script=True)
