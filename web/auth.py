"""Server-side sessions and the isolated public portfolio."""
import hashlib
from html import escape
from http.cookies import CookieError, SimpleCookie
import os
import re
import secrets

from storage.passwords import verify_password

COOKIE_NAME = os.environ.get("JOB_SESSION_COOKIE", "job_session")
if not re.fullmatch(r"[A-Za-z0-9_-]+", COOKIE_NAME):
    raise ValueError("Invalid JOB_SESSION_COOKIE name.")
LOGOUT = '<form method="post" action="/logout"><button type="submit">Sign out</button></form>'


def token_hash(token):
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def session_token(header):
    jar = SimpleCookie()
    try:
        jar.load(header or "")
    except CookieError:
        return ""
    cookie = jar.get(COOKIE_NAME)
    return cookie.value if cookie and re.fullmatch(r"[A-Za-z0-9_-]{43}", cookie.value) else ""


def permissions(conn, token):
    if not token:
        return set()
    rows = conn.execute("""
        SELECT p.permission FROM public.web_sessions s
        JOIN public.web_users u ON u.username = s.username AND u.enabled
        JOIN public.web_permissions p ON p.role = u.role
        WHERE s.token_hash = %s AND s.expires_at > now()
    """, (token_hash(token),))
    return {permission for permission, in rows}


def logout(conn, token):
    if token:
        conn.execute("DELETE FROM public.web_sessions WHERE token_hash=%s", (token_hash(token),))


def login(conn, username, password, previous):
    if username == "william":
        # One atomic allowance per account, shared by all web replicas.
        allowed = conn.execute("""
            INSERT INTO public.web_login_attempts AS a VALUES ('william', now(), 1)
            ON CONFLICT (username) DO UPDATE SET
                attempts = CASE WHEN a.window_start <= now() - interval '1 minute'
                                THEN 1 ELSE a.attempts + 1 END,
                window_start = CASE WHEN a.window_start <= now() - interval '1 minute'
                                    THEN now() ELSE a.window_start END
            WHERE a.attempts < 5 OR a.window_start <= now() - interval '1 minute'
            RETURNING attempts
        """).fetchone()
        if not allowed:
            return None, 429
    if username not in {"william", "guest"}:
        return None, 401
    row = conn.execute(
        "SELECT password_hash FROM public.web_users WHERE username=%s AND enabled", (username,)
    ).fetchone()
    if not row or (username == "william" and not verify_password(password, row[0])):
        return None, 401
    token = secrets.token_urlsafe(32)
    with conn.transaction():
        logout(conn, previous)
        conn.execute("DELETE FROM public.web_sessions WHERE expires_at <= now()")
        conn.execute("""
            INSERT INTO public.web_sessions VALUES (%s, %s, now() + interval '8 hours')
        """, (token_hash(token), username))
    return token, 303


def session_cookie(token, secure):
    value = f"{COOKIE_NAME}={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age={28800 if token else 0}"
    return value + ("; Secure" if secure else "")


def frame(title, body):
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{escape(title)} · Job Library</title><link rel="stylesheet" href="/library.css"></head>
<body class="access-page"><main class="access-panel">{body}</main></body></html>"""


def login_page(message=""):
    error = f'<p class="access-error" role="alert">{escape(message)}</p>' if message else ""
    return frame("Sign in", f"""
<span class="brandmark">JL</span><h1>Job Library</h1>{error}
<form method="post" action="/login" class="access-form">
<label for="username">Username</label><input id="username" name="username" autocomplete="username" required maxlength="32">
<label for="password">Password</label><input id="password" name="password" type="password" autocomplete="current-password" required maxlength="256">
<button type="submit">Sign in</button></form>
<form method="post" action="/guest"><button class="access-secondary" type="submit">Explore as guest</button></form>""")


def portfolio_page(samples):
    cards = "".join(
        f"<article><h2>{title}</h2><p>{company} · Match {score}/100</p></article>"
        for title, company, score in (
            ("Early-stage Software Engineer", "Company P", 83),
            ("Senior Java Engineer", "Company B", 91),
            ("Systems Integration Engineer", "Company C", 76),
        )
    )
    links = "".join(f'<li><a href="/samples/{kind}">{label}</a></li>' for kind, label in samples)
    downloads = f'<h2>Application samples</h2><ul>{links}</ul>' if links else ""
    return frame("Guest portfolio", f"""
<div class="access-heading"><span class="brandmark">JL</span>{LOGOUT}</div>
<h1>Job matching demo</h1>
<p>Illustrative roles and scores. Select William’s sign-in to access the private workspace.</p>
<div class="demo-cards">{cards}</div>{downloads}
<section><h2>How a match is scored</h2><p>In the Java example, verified Spring Boot and SQL
experience earns credit. Kafka remains a gap when the résumé contains no direct evidence.</p></section>""")
