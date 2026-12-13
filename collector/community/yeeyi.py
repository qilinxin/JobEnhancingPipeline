"""Yeeyi (yeeyi.com) job classifieds.

List and posting pages are server-rendered Next.js pages with their data in
`__NEXT_DATA__`. Each city's list is ordered by refresh time, newest first.
"""

import json
import re
from datetime import datetime, timedelta, timezone

from .fetch import FetchError
from .screening import (Rejected, contacts_in, description_with_details, is_technology_role, normalize_phone,
                        rejection_reason, requires_permanent_residency, unique)
from .text import SYDNEY, from_epoch, html_to_text

KEY = "yeeyi"
LABEL = "Yeeyi"
HOSTS = ("www.yeeyi.com", "yeeyi.com")
BASE = "https://www.yeeyi.com/classified-advertisement/au"
SEARCH_URL = f"{BASE}/sydney/jobs/"
SEARCH_NAME = "Yeeyi Jobs"
USES_BROWSER = False

CITIES = {
    "sydney": "Sydney, NSW", "melbourne": "Melbourne, VIC", "brisbane": "Brisbane, QLD",
    "gold-coast": "Gold Coast, QLD", "adelaide": "Adelaide, SA", "perth": "Perth, WA",
    "canberra": "Canberra, ACT", "hobart": "Hobart, TAS",
}
# Position names appear only on posting pages. Yeeyi numbers its technology positions
# in this block; the posting page then confirms the name before a post is captured.
TECHNOLOGY_POSITION_IDS = frozenset(str(number) for number in range(36, 48)) - {"38"}
NEXT_DATA = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)


def list_url(city, page):
    return f"{BASE}/{city}/jobs/" + (f"?page={page}" if page > 1 else "")


def posting_url(city, thread_id):
    return f"{BASE}/{city}/jobs/{thread_id}/"


def page_props(page_html):
    match = NEXT_DATA.search(page_html)
    if not match:
        raise FetchError("The Yeeyi page has no __NEXT_DATA__ block; its layout may have changed.")
    return json.loads(match.group(1)).get("props", {}).get("pageProps", {})


def parse_list(page_html):
    posts = []
    for raw in page_props(page_html).get("pageData") or []:
        if not raw.get("tid") or raw.get("ad_id"):
            continue
        posts.append({
            "thread_id": str(raw["tid"]),
            "title": (raw.get("subject") or "").strip(),
            "position_id": str(raw.get("position_id") or ""),
            "refreshed_at": from_epoch(raw.get("refresh")),
            "pinned": str(raw.get("iftopad") or "0") != "0",
        })
    return posts


def parse_posting(page_html):
    """Read a posting page. Returns None when the post was deleted or the page carries no data."""
    info = (page_props(page_html).get("houseRentDetails") or {}).get("threadInfo") or {}
    head = info.get("section_2") or {}
    if not head.get("tid"):
        return None
    facts = {row[0]: row[1] for row in info.get("section_3") or [] if len(row) >= 2 and row[1]}
    contact = {row[0]: row[1] for row in info.get("section_5") or [] if len(row) >= 2 and row[1]}
    body = html_to_text((info.get("section_4") or {}).get("message") or "")
    found = contacts_in(body)

    def fact(name):
        value = str(facts.get(name) or "").strip()
        return "" if value == "不限" else value

    return {
        "title": (head.get("subject") or "").strip(),
        "body": body,
        "company": fact("公司名称"),
        "location": (fact("工作地点") or str(head.get("address") or "")).strip(),
        "position": fact("职位名称"),
        "job_type": fact("招聘类型"),
        "visa": fact("签证要求"),
        "salary": fact("工资待遇"),
        "experience": fact("工作经验"),
        "education": fact("最低学历"),
        "contact_name": str(contact.get("姓名") or "").strip(),
        "phones": unique([normalize_phone(value) for value in (contact.get("电话"), head.get("tel")) if value]
                         + found["phones"]),
        "wechats": unique([str(contact.get("微信") or "").strip()] + found["wechats"]),
        "emails": found["emails"],
        "posted_at": from_epoch(head.get("dateline")),
    }


def listing(fetcher, options):
    """Yield technology posts refreshed within the configured number of days, newest first in each city."""
    cutoff = datetime.now(SYDNEY) - timedelta(days=int(options.get("max_age_days", 7)))
    for city in options.get("cities") or list(CITIES):
        if city not in CITIES:
            raise ValueError(f"Unknown Yeeyi city: {city}")
        last_page = int(options.get("max_pages", 15))
        for page in range(1, last_page + 1):
            posts = parse_list(fetcher.get(list_url(city, page)))
            recent = [post for post in posts if post["refreshed_at"] and post["refreshed_at"] >= cutoff]
            for post in recent:
                if is_technology_role(post["title"]) or post["position_id"] in TECHNOLOGY_POSITION_IDS:
                    yield {"url": posting_url(city, post["thread_id"]), "title": post["title"], "city": city}
            print(f"Yeeyi {city} page {page}: {len(posts)} posts, {len(recent)} within range.", flush=True)
            # Pinned posts sit above the dated list, so only an all-old page ends the city.
            if not any(post in recent for post in posts if not post["pinned"]):
                break
            if page == last_page:
                print(f"Yeeyi {city}: stopped at the page limit ({last_page}) with posts still within range. "
                      "Raise max_pages to read further back.", flush=True)


def read(fetcher, candidate):
    """Return the capture record for one candidate, or raise Rejected."""
    posting = parse_posting(fetcher.get(candidate["url"]))
    if posting is None:
        raise Rejected("the post was deleted")
    title = posting["title"] or candidate["title"]
    if not is_technology_role(title, posting["position"]):
        raise Rejected("not a technology role")
    if reason := rejection_reason(title, posting["body"], posting["company"]):
        raise Rejected(reason)
    if not posting["body"]:
        raise Rejected("the post has no description")
    suburb = posting["location"].split(",", 1)[0].strip()
    metro = CITIES[candidate["city"]]
    location = f"{metro} ({suburb})" if suburb and suburb.casefold() != metro.split(",")[0].casefold() else metro
    description = description_with_details(posting["body"], (
        ("Position", posting["position"]), ("Job type", posting["job_type"]), ("Pay", posting["salary"]),
        ("Visa requirement", posting["visa"]), ("Experience", posting["experience"]),
        ("Education", posting["education"]), ("Address", posting["location"]),
        ("Contact", posting["contact_name"]), ("Phone", ", ".join(posting["phones"])),
        ("WeChat", ", ".join(posting["wechats"])), ("Email", ", ".join(posting["emails"])),
    ), pr_required=requires_permanent_residency(posting["visa"], f"{title}\n{posting['body']}"))
    return {
        "canonical_url": candidate["url"],
        "title": title,
        "company": posting["company"] or None,
        "location": location,
        "description": description,
        "posted_at": posting["posted_at"].isoformat() if posting["posted_at"] else None,
        "salary_text": posting["salary"] or None,
        "captured_at": datetime.now(timezone.utc).isoformat(),
    }
