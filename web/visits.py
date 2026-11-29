"""Record guest activity and summarise it for the administrator."""
import hashlib
from html import escape
from urllib.parse import urlsplit

from psycopg import errors
from psycopg.rows import dict_row

EVENTS = {
    "landing": "Opened the sign-in page",
    "guest_session": "Started a guest session",
    "page": "Viewed a page",
    "download": "Downloaded a sample",
}
RETENTION_DAYS = 90
# Link previews, uptime checks and scripts are listed but kept out of the totals.
AUTOMATED = "bot|crawl|spider|slurp|preview|monitor|curl|wget|python|http-client|headless"
HUMAN = f"(user_agent <> '' AND user_agent !~* '{AUTOMATED}')"
NUMBER = ' class="number"'


def client_address(headers, fallback):
    """Return the viewer address that CloudFront or a load balancer forwarded."""
    forwarded = (headers.get("X-Forwarded-For") or "").split(",")[0].strip()
    return forwarded or fallback


def visitor_key(day, address, user_agent):
    """Daily pseudonym that counts distinct visitors without storing an address."""
    return hashlib.sha256(f"{day.isoformat()}|{address}|{user_agent}".encode()).hexdigest()[:16]


def referrer_host(value, own_hosts):
    """Keep only the host of an external referrer."""
    try:
        host = urlsplit(value or "").hostname
    except ValueError:
        return None
    if not host or host in own_hosts:
        return None
    return host[:100]


def record(conn, event, path, headers, address, day, own_hosts=()):
    if event not in EVENTS:
        raise ValueError(f"Unknown visit event: {event}")
    user_agent = (headers.get("User-Agent") or "")[:200]
    conn.execute(
        """INSERT INTO public.web_visits (event, path, visitor, referrer, user_agent)
           VALUES (%s, %s, %s, %s, %s)""",
        (event, path[:200], visitor_key(day, client_address(headers, address), user_agent),
         referrer_host(headers.get("Referer"), own_hosts) if event == "landing" else None, user_agent),
    )
    if event == "guest_session":
        conn.execute("DELETE FROM public.web_visits WHERE occurred_at < now() - make_interval(days => %s)",
                     (RETENTION_DAYS,))


def summary(conn, timezone):
    """Return totals, daily counts, pages, referrers and recent events for the last 30 days."""
    counts = f"""count(DISTINCT visitor) FILTER (WHERE {HUMAN}) AS visitors,
        count(*) FILTER (WHERE event = 'landing' AND {HUMAN}) AS landings,
        count(*) FILTER (WHERE event = 'guest_session' AND {HUMAN}) AS guest_sessions,
        count(*) FILTER (WHERE event = 'page' AND {HUMAN}) AS pages,
        count(*) FILTER (WHERE event = 'download' AND {HUMAN}) AS downloads"""
    with conn.cursor(row_factory=dict_row) as cur:
        totals = {}
        for days in (7, 30):
            cur.execute(f"SELECT {counts} FROM public.web_visits WHERE occurred_at >= now() - make_interval(days => %s)", (days,))
            totals[days] = cur.fetchone()
        cur.execute(
            f"""SELECT (occurred_at AT TIME ZONE %s)::date AS day, {counts}
                FROM public.web_visits WHERE occurred_at >= now() - interval '30 days'
                GROUP BY 1 ORDER BY 1 DESC""", (timezone,))
        daily = cur.fetchall()
        cur.execute(
            f"""SELECT path, count(*) AS views, count(DISTINCT visitor) AS visitors
                FROM public.web_visits
                WHERE event IN ('page', 'download') AND {HUMAN} AND occurred_at >= now() - interval '30 days'
                GROUP BY path ORDER BY views DESC, path LIMIT 20""")
        pages = cur.fetchall()
        cur.execute(
            f"""SELECT referrer, count(*) AS landings, count(DISTINCT visitor) AS visitors
                FROM public.web_visits
                WHERE event = 'landing' AND referrer IS NOT NULL AND {HUMAN}
                  AND occurred_at >= now() - interval '30 days'
                GROUP BY referrer ORDER BY landings DESC, referrer LIMIT 20""")
        referrers = cur.fetchall()
        cur.execute(
            f"""SELECT (occurred_at AT TIME ZONE %s)::timestamp(0) AS seen, event, path, visitor, referrer,
                       user_agent, NOT {HUMAN} AS automated
                FROM public.web_visits ORDER BY occurred_at DESC, id DESC LIMIT 50""", (timezone,))
        recent = cur.fetchall()
    return {"totals": totals, "daily": daily, "pages": pages, "referrers": referrers, "recent": recent}


def table(headings, rows, empty):
    """Render a table. A heading ending in '#' marks a right-aligned number column."""
    if not rows:
        return f"<p>{escape(empty)}</p>"
    numeric = [heading.endswith("#") for heading in headings]
    head = "".join(f'<th{NUMBER if number else ""}>{escape(heading.rstrip("#"))}</th>'
                   for heading, number in zip(headings, numeric))
    body = "".join(
        "<tr>" + "".join(f'<td{NUMBER if number else ""}>{escape(str(value))}</td>'
                         for value, number in zip(row, numeric)) + "</tr>"
        for row in rows
    )
    return f'<table class="visit-table"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>'


def render(data):
    week, month = data["totals"][7], data["totals"][30]
    stats = "".join(
        f'<div class="stat{" feature" if feature else ""}"><strong>{value}</strong><span>{escape(label)}</span></div>'
        for value, label, feature in (
            (week["visitors"], "visitors in 7 days", True),
            (month["visitors"], "visitors in 30 days", False),
            (month["guest_sessions"], "guest sessions in 30 days", False),
            (month["downloads"], "sample downloads in 30 days", False),
        )
    )
    daily = table(
        ("Date", "Visitors#", "Sign-in page#", "Guest sessions#", "Page views#", "Downloads#"),
        [(row["day"], row["visitors"], row["landings"], row["guest_sessions"], row["pages"], row["downloads"])
         for row in data["daily"]],
        "No visits have been recorded in the last 30 days.",
    )
    pages = table(("Page", "Views#", "Visitors#"),
                  [(row["path"], row["views"], row["visitors"]) for row in data["pages"]],
                  "No guest page views yet.")
    referrers = table(("Came from", "Arrivals#", "Visitors#"),
                      [(row["referrer"], row["landings"], row["visitors"]) for row in data["referrers"]],
                      "No external referrer has been recorded. Many apps and browsers do not send one.")
    recent = table(
        ("Time (Sydney)", "Event", "Page", "Came from", "Visitor", "Browser"),
        [(row["seen"], EVENTS.get(row["event"], row["event"]), row["path"], row["referrer"] or "",
          row["visitor"][:8], ("Automated: " if row["automated"] else "") + (row["user_agent"] or "not sent")[:80])
         for row in data["recent"]],
        "No visits have been recorded.",
    )
    return f"""
<div class="overline">Workspace insights</div><h1>Visitors</h1>
<p class="subtitle">Guest activity on this site for the last 30 days. Totals exclude link previews, monitors and scripts.
A visitor is a daily pseudonym built from the address and browser; the address itself is not stored.
Records older than {RETENTION_DAYS} days are deleted.</p>
<div class="stats">{stats}</div>
<h2 class="visit-heading">By day</h2>{daily}
<h2 class="visit-heading">Pages and downloads</h2>{pages}
<h2 class="visit-heading">Where visitors came from</h2>{referrers}
<h2 class="visit-heading">Latest 50 events</h2>{recent}"""


def page(conn, timezone):
    try:
        return render(summary(conn, timezone))
    except errors.UndefinedTable:
        return """<div class="overline">Workspace insights</div><h1>Visitors</h1>
<p class="subtitle">Visitor statistics are not set up in this database yet.
Apply <code>storage/sql/add_web_visits.sql</code> with <code>python -m storage.migrate</code>.</p>"""
