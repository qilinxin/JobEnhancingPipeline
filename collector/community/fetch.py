"""A restrained single-threaded page reader: it follows robots.txt and spaces its requests."""

import gzip
import json
import re
import time
import urllib.error
import urllib.request
import urllib.robotparser
from datetime import datetime, timezone
from urllib.parse import urlsplit

# The reader identifies itself as an automated client and carries no personal details.
USER_AGENT = "Mozilla/5.0 (compatible; job-posting-reader/1.0; personal job search)"
ROBOTS_TOKEN = "job-posting-reader"
DEFAULT_DELAY = 2.5
TIMEOUT = 30
CHALLENGE_MARKERS = ("Just a moment...", "cf-challenge", "cf_chl_opt")


class FetchError(Exception):
    """One request failed: a timeout, a status other than 200, or an unreadable page."""


class Blocked(FetchError):
    """The site refused the request or asked for verification. The board stops; nothing is bypassed."""


class NotAllowed(FetchError):
    """robots.txt disallows the page, or the site's permitted visit time has not started."""


class FailureBudget:
    """Tolerate occasional failed requests; stop the board when several fail in a row."""

    def __init__(self, limit=3):
        self.limit = limit
        self.consecutive = 0
        self.total = 0

    def ok(self):
        self.consecutive = 0

    def failed(self, error):
        if isinstance(error, (Blocked, NotAllowed)):
            raise error
        self.consecutive += 1
        self.total += 1
        if self.consecutive >= self.limit:
            raise FetchError(f"{self.consecutive} requests failed in a row. Last error: {error}")


def parse_visit_time(robots_text):
    """Read `Visit-time: HHMM-HHMM` (UTC) as start and end minutes of the day."""
    match = re.search(r"(?im)^\s*visit-time\s*:\s*(\d{2})(\d{2})\s*-\s*(\d{2})(\d{2})", robots_text or "")
    if not match:
        return None
    start_hour, start_minute, end_hour, end_minute = (int(part) for part in match.groups())
    return start_hour * 60 + start_minute, end_hour * 60 + end_minute


def in_visit_window(window, now=None):
    if window is None:
        return True
    now = now or datetime.now(timezone.utc)
    minute = now.hour * 60 + now.minute
    start, end = window
    if start <= end:
        return start <= minute < end
    return minute >= start or minute < end


def decode(body, content_type):
    charset = None
    if content_type:
        match = re.search(r"charset=([\w-]+)", content_type, re.I)
        charset = match.group(1) if match else None
    if not charset:
        match = re.search(rb"charset=[\"']?([\w-]+)", body[:2048], re.I)
        charset = match.group(1).decode("ascii", "replace") if match else None
    charset = (charset or "utf-8").lower()
    if charset in ("gbk", "gb2312"):
        charset = "gb18030"
    try:
        return body.decode(charset, "replace")
    except LookupError:
        return body.decode("utf-8", "replace")


class HostRules:
    """What one site's robots.txt asks of this reader."""

    def __init__(self, robots_text, default_delay=DEFAULT_DELAY):
        self.parser = urllib.robotparser.RobotFileParser()
        self.parser.parse((robots_text or "").splitlines())
        self.visit_window = parse_visit_time(robots_text)
        delays = [default_delay]
        if delay := self.parser.crawl_delay(ROBOTS_TOKEN):
            delays.append(float(delay))
        rate = self.parser.request_rate(ROBOTS_TOKEN)
        if rate and rate.requests:
            delays.append(rate.seconds / rate.requests)
        self.delay = max(delays)

    def check(self, url, now=None):
        if not self.parser.can_fetch(ROBOTS_TOKEN, url):
            raise NotAllowed(f"robots.txt disallows {url}")
        if not in_visit_window(self.visit_window, now):
            start, end = self.visit_window
            raise NotAllowed(
                "Outside the visit time the site's robots.txt permits "
                f"(UTC {start // 60:02d}:{start % 60:02d}-{end // 60:02d}:{end % 60:02d})."
            )


class PoliteFetcher:
    def __init__(self, default_delay=DEFAULT_DELAY):
        self.default_delay = default_delay
        self.request_count = 0
        self._last_request = {}
        self._rules = {}

    def _wait(self, host, delay):
        last = self._last_request.get(host)
        if last is not None and (remaining := delay - (time.monotonic() - last)) > 0:
            time.sleep(remaining)
        self._last_request[host] = time.monotonic()

    def _raw_get(self, url, data=None, headers=None):
        request = urllib.request.Request(url, data=data, headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Accept-Encoding": "gzip",
            **(headers or {}),
        })
        self.request_count += 1
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
                body = response.read()
                if response.headers.get("Content-Encoding") == "gzip":
                    body = gzip.decompress(body)
                return response.status, response.headers.get("Content-Type"), body
        except urllib.error.HTTPError as error:
            return error.code, error.headers.get("Content-Type"), error.read() if error.fp else b""

    def rules_for(self, url):
        parts = urlsplit(url)
        host = parts.netloc
        if host not in self._rules:
            self._wait(host, self.default_delay)
            robots_text = None
            try:
                status, content_type, body = self._raw_get(f"{parts.scheme}://{host}/robots.txt")
                if status == 200:
                    robots_text = decode(body, content_type)
            except OSError:
                robots_text = None
            self._rules[host] = HostRules(robots_text, self.default_delay)
        return self._rules[host]

    def post_json(self, url, payload, headers=None):
        """Send a public search form as JSON and return the answer's text, under the same rules as get."""
        return self.get(url, data=json.dumps(payload).encode("utf-8"),
                        headers={"Content-Type": "application/json", "Accept": "application/json", **(headers or {})})

    def get(self, url, data=None, headers=None):
        """Return the page text, or raise NotAllowed, Blocked or FetchError."""
        host = urlsplit(url).netloc
        rules = self.rules_for(url)
        rules.check(url)
        last_error = None
        for attempt in range(2):
            self._wait(host, rules.delay if attempt == 0 else rules.delay * 3)
            try:
                status, content_type, body = self._raw_get(url, data, headers)
            except OSError as error:
                last_error = error
                continue
            text = decode(body, content_type)
            if status in (401, 403, 429) or any(marker in text[:4000] for marker in CHALLENGE_MARKERS):
                raise Blocked(f"The site refused the request or asked for verification (HTTP {status}): {url}")
            if status == 200:
                return text
            last_error = FetchError(f"HTTP {status}: {url}")
            if status == 404:
                break
        raise FetchError(str(last_error))
