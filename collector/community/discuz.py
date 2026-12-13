"""Job forums that run on Discuz!: FreeOZ and Oursteps.

A thread list gives the title, author and dates; the first post of a thread is the job description.
"""

import html
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from .screening import Rejected, contacts_in, description_with_details, is_technology_role, rejection_reason, \
    requires_permanent_residency
from .text import SYDNEY, forum_date, html_to_text

THREAD_ROW = re.compile(r'<tbody id="(?:normalthread|stickthread)_(\d+)"(.*?)</tbody>', re.S)
TITLE = re.compile(r'<a\b[^>]*class="(?:s )?xst"[^>]*>(.*?)</a>', re.S)
THREAD_TYPE = re.compile(r"<em>\[<a\b[^>]*>(.*?)</a>\]</em>", re.S)
BY_CELL = re.compile(r'<td class="by[^"]*">(.*?)</td>', re.S)
CITE = re.compile(r"<cite>(.*?)</cite>", re.S)
SPAN_TITLE = re.compile(r'<span[^>]*title="([^"]+)"')
FIRST_POST = re.compile(r'<td class="t_f" id="postmessage_\d+"[^>]*>(.*?)</td>', re.S)
POSTED_ON = re.compile(r'<em id="authorposton\d+">(.*?)</em>', re.S)
NOISE_BLOCKS = (
    re.compile(r'<div class="attach_nopermission.*?</span>\s*</div>', re.S),
    re.compile(r'<i class="pstatus">.*?</i>', re.S),
    re.compile(r'<div class="quote">.*?</div>', re.S),
)
LOGIN_WALL = re.compile(r"您需要登录后才可以|阅读权限高于|没有权限访问|抱歉，您尚未登录")
STATES = {"NSW", "VIC", "QLD", "WA", "SA", "ACT", "NT", "TAS"}


def cell_date(cell):
    match = SPAN_TITLE.search(cell)
    return forum_date(match.group(1) if match else html_to_text(cell))


def parse_list(page_html):
    threads = []
    for thread_id, block in THREAD_ROW.findall(page_html):
        title = TITLE.search(block)
        if not title:
            continue
        cells = BY_CELL.findall(block)
        thread_type = THREAD_TYPE.search(block)
        state = html_to_text(thread_type.group(1)) if thread_type else ""
        threads.append({
            "thread_id": thread_id,
            "title": html.unescape(html_to_text(title.group(1))),
            "posted_at": cell_date(CITE.sub("", cells[0])) if cells else None,
            "state": state if state in STATES else "",
        })
    return threads


def parse_thread(page_html):
    """Return the first post's text and date, or None when it is missing or behind a sign-in."""
    match = FIRST_POST.search(page_html)
    if not match:
        return None
    fragment = match.group(1)
    for pattern in NOISE_BLOCKS:
        fragment = pattern.sub("", fragment)
    posted = POSTED_ON.search(page_html)
    return {"body": html_to_text(fragment), "posted_at": cell_date(posted.group(1)) if posted else None}


@dataclass(frozen=True)
class Forum:
    KEY: str
    LABEL: str
    HOSTS: tuple
    list_url: str    # Contains {page}.
    thread_url: str  # Contains {thread_id}.
    USES_BROWSER: bool = False

    @property
    def SEARCH_URL(self):
        return self.list_url.format(page=1)

    @property
    def SEARCH_NAME(self):
        return f"{self.LABEL} Jobs"

    def listing(self, fetcher, options):
        """Yield technology threads started within the configured number of days."""
        cutoff = datetime.now(SYDNEY) - timedelta(days=int(options.get("max_age_days", 30)))
        for page in range(1, int(options.get("max_pages", 2)) + 1):
            threads = parse_list(fetcher.get(self.list_url.format(page=page)))
            recent = [thread for thread in threads if thread["posted_at"] and thread["posted_at"] >= cutoff]
            for thread in recent:
                if is_technology_role(thread["title"]):
                    yield {"url": self.thread_url.format(thread_id=thread["thread_id"]), **thread}
            print(f"{self.LABEL} page {page}: {len(threads)} threads, {len(recent)} within range.", flush=True)
            if not recent or len(threads) < 20:
                break

    def read(self, fetcher, candidate):
        page_html = fetcher.get(candidate["url"])
        thread = parse_thread(page_html)
        if thread is None:
            raise Rejected("the thread needs sign-in" if LOGIN_WALL.search(page_html) else "the thread has no readable post")
        if reason := rejection_reason(candidate["title"], thread["body"]):
            raise Rejected(reason)
        if not thread["body"]:
            raise Rejected("the thread has no description")
        found = contacts_in(thread["body"])
        posted_at = thread["posted_at"] or candidate["posted_at"]
        return {
            "canonical_url": candidate["url"],
            "title": candidate["title"],
            "company": None,
            "location": candidate["state"] or None,
            "description": description_with_details(thread["body"], (
                ("Phone", ", ".join(found["phones"])), ("WeChat", ", ".join(found["wechats"])),
                ("Email", ", ".join(found["emails"])),
            ), pr_required=requires_permanent_residency("", f"{candidate['title']}\n{thread['body']}")),
            "posted_at": posted_at.isoformat() if posted_at else None,
            "captured_at": datetime.now(timezone.utc).isoformat(),
        }


FREEOZ = Forum(
    KEY="freeoz", LABEL="FreeOZ", HOSTS=("www.freeoz.org", "freeoz.org"),
    list_url="https://www.freeoz.org/ibbs/forum-7075-{page}.html",
    thread_url="https://www.freeoz.org/ibbs/thread-{thread_id}-1-1.html",
)
OURSTEPS = Forum(
    KEY="oursteps", LABEL="Oursteps", HOSTS=("www.oursteps.com.au", "oursteps.com.au"),
    list_url="https://www.oursteps.com.au/bbs/forum.php?mod=forumdisplay&fid=140&page={page}",
    thread_url="https://www.oursteps.com.au/bbs/forum.php?mod=viewthread&tid={thread_id}",
)
