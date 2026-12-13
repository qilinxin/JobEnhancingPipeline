"""Sydney Today (sydneytoday.com) job classifieds, read in the dedicated Chrome window.

The site answers scripted requests with a verification page, so this board opens one
temporary tab in the signed-in browser, reads the public category pages a visitor
would see, and closes the tab. A verification or sign-in page stops the board.
Contact details that the site hides behind a button stay hidden; the posting link
leads to them.
"""

import re
import urllib.robotparser
from datetime import datetime, timedelta, timezone
from time import sleep
from urllib.parse import urljoin, urlsplit

from .fetch import ROBOTS_TOKEN, Blocked, FetchError, NotAllowed
from .screening import Rejected, description_with_details, is_technology_role, rejection_reason, \
    requires_permanent_residency
from .text import SYDNEY, tidy, updated_at

KEY = "sydneytoday"
LABEL = "Sydney Today"
HOSTS = ("www.sydneytoday.com", "sydneytoday.com")
BASE = "https://www.sydneytoday.com"
# Category pages have path-style addresses; robots.txt disallows only the query-string search.
CATEGORIES = {"5224": "IT and programming", "5226": "Internet and telecommunications"}
SEARCH_URL = f"{BASE}/job_information-ha0-na0-ex0-hy5224"
SEARCH_NAME = "Sydney Today Jobs"
USES_BROWSER = True

POSTING_PATH = re.compile(r"/job_information/(\d+)/?")
CHALLENGE_TITLE = re.compile(r"just a moment|attention required|access denied|verify you are human", re.I)
LIST_ITEMS = """() => [...document.querySelectorAll('.yp-list-item')].map(item => ({
    href: item.querySelector('a[href*="/job_information/"]')?.getAttribute('href') || '',
    title: [...(item.querySelector('.yp-list-title')?.childNodes || [])]
        .filter(node => node.nodeType === Node.TEXT_NODE).map(node => node.textContent).join(' ').trim(),
    pinned: !!item.querySelector('.yp-list-title .mtg-pill_red'),
    suburb: item.querySelector('.yp-list-tags a[href*="-ha"]:not([href*="-ha0-"]) .mtg-pill')?.innerText.trim() || '',
    updated: item.querySelector('.yp-list-mix')?.innerText.trim() || '',
}))"""
POSTING = """() => ({
    title: document.querySelector('h1')?.innerText.trim() || '',
    body: document.querySelector('.yp-descriprion')?.innerText || '',
    updated: [...document.querySelectorAll('.yp-toolbar__item')].map(item => item.innerText.trim())
        .find(text => text.includes('更新时间')) || '',
    details: [...document.querySelectorAll('.yp-detail')].map(row => {
        const name = row.querySelector('.yp-detail__name')?.innerText.trim() || '';
        return [name, row.innerText.replace(name, '').trim()];
    }),
    contact: document.querySelector('.yp-contact-name')?.innerText.replace('联系人', '').trim() || '',
})"""
DETAIL_LABELS = {"工作性质": "Job type", "工资水平": "Pay", "签证要求": "Visa requirement",
                 "学历要求": "Education", "工作亮点": "Highlights"}


class Reader:
    """One temporary browser tab with the same spacing and robots.txt checks as the HTTP reader."""

    def __init__(self, page, delay=4.0):
        self.page = page
        self.delay = delay
        self.request_count = 0
        self._robots = None

    def open(self, url):
        if self._robots is None:
            self._robots = urllib.robotparser.RobotFileParser()
            self._goto(f"{BASE}/robots.txt")
            self._robots.parse(self.page.inner_text("body").splitlines())
        if not self._robots.can_fetch(ROBOTS_TOKEN, url):
            raise NotAllowed(f"robots.txt disallows {url}")
        self._goto(url)
        return self.page

    def _goto(self, url):
        if self.request_count:
            sleep(self.delay)
        self.request_count += 1
        response = self.page.goto(url, wait_until="domcontentloaded", timeout=20000)
        path = urlsplit(self.page.url).path
        if urlsplit(self.page.url).hostname not in HOSTS or re.match(r"/(login|register)\b", path):
            raise Blocked("Sydney Today redirected to a sign-in or external page.")
        if (response and response.status in {401, 403, 429, 503}) or CHALLENGE_TITLE.search(self.page.title()):
            raise Blocked("Sydney Today shows a verification page. Open it in the dedicated Chrome window; "
                          "no verification was bypassed.")


def posting_url(href):
    match = POSTING_PATH.fullmatch(urlsplit(urljoin(BASE, href)).path)
    return f"{BASE}/job_information/{match[1]}" if match else None


def candidates_from(items, now=None, max_age_days=30):
    """Keep recent technology posts from one category page; pinned posts are site-wide advertisements."""
    cutoff = (now or datetime.now(SYDNEY)) - timedelta(days=max_age_days)
    for item in items:
        url = posting_url(item.get("href") or "")
        updated = updated_at(item.get("updated"), now)
        if not url or item.get("pinned") or not updated or updated < cutoff:
            continue
        # List titles start with the suburb; the posting page has the title alone.
        if is_technology_role(item.get("title") or ""):
            yield {"url": url, "title": item["title"], "suburb": item.get("suburb") or ""}


def listing(reader, options):
    for category in options.get("categories") or list(CATEGORIES):
        page = reader.open(f"{BASE}/job_information-ha0-na0-ex0-hy{category}")
        try:
            page.locator(".yp-list-item").first.wait_for(state="attached", timeout=10000)
        except Exception as error:  # Playwright's timeout; the page has no list to read.
            raise FetchError(f"Sydney Today category {category} shows no posting list.") from error
        items = page.evaluate(LIST_ITEMS)
        found = list(candidates_from(items, max_age_days=int(options.get("max_age_days", 30))))
        print(f"Sydney Today category {category}: {len(items)} posts, {len(found)} recent technology posts.", flush=True)
        yield from found


def record_from(candidate, posting):
    """Build the capture record from a posting page's fields, or raise Rejected."""
    title = posting.get("title") or candidate["title"]
    body = tidy(posting.get("body"))
    if not body:
        raise Rejected("the post has no description")
    details = {name: value for name, value in posting.get("details") or [] if name and value and value != "不限"}
    if reason := rejection_reason(title, body, details.get("公司名称", "")):
        raise Rejected(reason)
    visa = details.get("签证要求", "")
    suburb = candidate.get("suburb") or ""
    updated = re.search(r"\d{4}-\d{1,2}-\d{1,2}", posting.get("updated") or "")
    return {
        "canonical_url": candidate["url"],
        "title": title,
        "company": details.get("公司名称") or None,
        "location": f"Sydney, NSW ({suburb})" if suburb and suburb != "Sydney" else "Sydney, NSW",
        "description": description_with_details(body, (
            *((label, details.get(name)) for name, label in DETAIL_LABELS.items()),
            ("Contact", posting.get("contact")),
            ("How to apply", "Contact details are shown on the original posting."),
        ), pr_required=requires_permanent_residency(visa, f"{title}\n{body}")),
        "posted_label": f"Updated {updated[0]}" if updated else None,
        "salary_text": details.get("工资水平") or None,
        "captured_at": datetime.now(timezone.utc).isoformat(),
    }


def read(reader, candidate):
    page = reader.open(candidate["url"])
    try:
        page.locator(".yp-descriprion").first.wait_for(state="attached", timeout=10000)
    except Exception as error:
        raise FetchError(f"No description on {candidate['url']}") from error
    return record_from(candidate, page.evaluate(POSTING))
