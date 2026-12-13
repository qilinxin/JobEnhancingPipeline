"""Company career pages, read from the public job feeds of their applicant-tracking platforms.

Greenhouse, Lever, Ashby and Workable each publish a company's open roles as JSON for
job-board embedding; no sign-in is involved. `[careers]` in config/workflow.toml lists
the companies. Only engineering roles located in Australia are captured, and a role
already stored is not read again. SmartRecruiters is left out: its robots.txt disallows
the feed.
"""

import html
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

from .community.fetch import FetchError
from .community.screening import Rejected, description_with_details, keywords
from .community.text import html_to_text, tidy

KEY = "careers"
LABEL = "Company careers"
# Each platform hosts the posting pages of every company on it; a job's address is on one of these.
HOSTS = ("job-boards.greenhouse.io", "boards.greenhouse.io", "jobs.lever.co", "jobs.ashbyhq.com",
         "apply.workable.com")
SEARCH_URL = "https://boards-api.greenhouse.io/v1/boards"
SEARCH_NAME = "Company career pages"
USES_BROWSER = False
LISTED = "engineering roles"
LANGUAGE = "english"

ENGINEERING = keywords(
    r"\b(engineers?|engineering|developers?|programmers?|architects?|devops|sre|software|"
    r"full[- ]?stack|back[- ]?end|front[- ]?end|java)\b"
)
# Engineering titles outside software development.
OTHER_ENGINEERING = keywords(
    r"\b(sales|pre[- ]?sales|solutions?|support|hardware|mechanical|electrical|civil|manufacturing|"
    r"field|facilities|recruit\w*|talent|marketing)\b"
)
AUSTRALIA = re.compile(
    r"(?i:\b(australia|sydney|melbourne|brisbane|perth|adelaide|canberra|hobart|darwin|gold coast|"
    r"new south wales|queensland|tasmania)\b)|\b(NSW|VIC|QLD|ACT|ANZ)\b|^AU\b|\bAU$"
)


def is_engineering_role(title):
    title = title or ""
    return bool(ENGINEERING.search(title)) and not OTHER_ENGINEERING.search(title)


def australian(*places):
    """The first place that names Australia or one of its cities, or None."""
    return next((place for place in places if place and AUSTRALIA.search(place)), None)


def parsed(value):
    """Read an ISO date, a date-time or a millisecond timestamp as an aware date-time."""
    try:
        if isinstance(value, (int, float)):
            return datetime.fromtimestamp(value / 1000, timezone.utc)
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError, OSError, OverflowError):
        return None


def place(city=None, region=None, country=None):
    return ", ".join(part for part in (city, region, country) if part)


def greenhouse(board, feed):
    for job in feed.get("jobs") or []:
        offices = [office.get("name") or office.get("location") for office in job.get("offices") or []]
        yield {
            "url": f"https://job-boards.greenhouse.io/{quote(board)}/jobs/{job['id']}",
            "title": job.get("title"),
            "places": [(job.get("location") or {}).get("name"), *offices],
            "posted": parsed(job.get("first_published") or job.get("updated_at")),
            "description": html_to_text(html.unescape(job.get("content") or "")),
        }


def lever(board, feed):
    for job in feed if isinstance(feed, list) else []:
        categories = job.get("categories") or {}
        sections = [job.get("descriptionPlain") or html_to_text(job.get("description") or "")]
        sections += [f"{item.get('text', '')}\n{html_to_text(item.get('content') or '')}" for item in job.get("lists") or []]
        sections.append(job.get("additionalPlain") or html_to_text(job.get("additional") or ""))
        places = [categories.get("location"), *(categories.get("allLocations") or [])]
        if job.get("country") == "AU":
            places = [spot if "australia" in spot.lower() else f"{spot}, Australia" for spot in places if spot] or ["Australia"]
        yield {
            "url": job.get("hostedUrl") or f"https://jobs.lever.co/{quote(board)}/{job['id']}",
            "title": job.get("text"),
            "places": places,
            "posted": parsed(job.get("createdAt")),
            "description": tidy("\n\n".join(section.strip() for section in sections if section and section.strip())),
            "details": (("Workplace", (job.get("workplaceType") or "").capitalize() or None),
                        ("Employment type", categories.get("commitment"))),
        }


def ashby(board, feed):
    for job in feed.get("jobs") or []:
        if job.get("isListed") is False:
            continue
        spots = [job, *(job.get("secondaryLocations") or [])]
        places = []
        for spot in spots:
            address = (spot.get("address") or {}).get("postalAddress") or {}
            places.append(place(address.get("addressLocality"), address.get("addressRegion"), address.get("addressCountry"))
                          or spot.get("location"))
        yield {
            "url": job.get("jobUrl") or f"https://jobs.ashbyhq.com/{quote(board)}/{job['id']}",
            "title": job.get("title"),
            "places": places,
            "posted": parsed(job.get("publishedAt")),
            "description": tidy(job.get("descriptionPlain") or html_to_text(job.get("descriptionHtml") or "")),
            "details": (("Workplace", job.get("workplaceType")),
                        ("Employment type", re.sub(r"(?<=[a-z])(?=[A-Z])", " ", job.get("employmentType") or "") or None),
                        ("Pay", (job.get("compensation") or {}).get("compensationTierSummary"))),
        }


def workable(board, feed):
    for job in feed.get("jobs") or []:
        spots = job.get("locations") or [job]
        yield {
            "url": f"https://apply.workable.com/j/{job['shortcode']}",
            "title": job.get("title"),
            "places": [place(spot.get("city"), spot.get("region") or spot.get("state"), spot.get("country")) for spot in spots],
            "posted": parsed(job.get("published_on") or job.get("created_at")),
            "description": html_to_text(job.get("description") or ""),
            "details": (("Workplace", "Remote" if job.get("telecommuting") else None),
                        ("Employment type", job.get("employment_type"))),
        }


# Platform name -> (feed address for a company's board, reader of that feed).
PLATFORMS = {
    "greenhouse": ("https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true", greenhouse),
    "lever": ("https://api.lever.co/v0/postings/{board}?mode=json", lever),
    "ashby": ("https://api.ashbyhq.com/posting-api/job-board/{board}?includeCompensation=true", ashby),
    "workable": ("https://apply.workable.com/api/v1/widget/accounts/{board}?details=true", workable),
}
# The page a person opens to browse a company's roles; the Sources page links it.
CAREER_PAGES = {
    "greenhouse": "https://job-boards.greenhouse.io/{board}",
    "lever": "https://jobs.lever.co/{board}",
    "ashby": "https://jobs.ashbyhq.com/{board}",
    "workable": "https://apply.workable.com/{board}/",
}


def companies(options):
    """The configured companies as (name, platform, board); an entry with an unknown platform is an error."""
    for entry in options.get("companies") or []:
        name, platform, board = entry.get("name"), entry.get("platform"), entry.get("board")
        if not name or not board or platform not in PLATFORMS:
            raise ValueError(f"Unusable [careers] company entry: {entry}. Platforms: {', '.join(PLATFORMS)}.")
        yield name, platform, board


def career_page(platform, board):
    return CAREER_PAGES[platform].format(board=quote(board))


def read_json(reader, url):
    try:
        return json.loads(reader.get(url))
    except ValueError as error:
        raise FetchError(f"The feed is not JSON: {url}") from error


def roles(company, jobs, *, now=None, max_age_days=30):
    """Keep the recent engineering roles located in Australia from one company's feed."""
    cutoff = (now or datetime.now(timezone.utc)) - timedelta(days=max_age_days)
    counts = {"open": 0, "australia": 0, "engineering": 0}
    kept = []
    for job in jobs:
        counts["open"] += 1
        location = australian(*job.get("places") or [])
        if not job.get("title") or not location:
            continue
        counts["australia"] += 1
        if not is_engineering_role(job["title"]):
            continue
        counts["engineering"] += 1
        if job.get("posted") and job["posted"] < cutoff:
            continue
        kept.append({**job, "title": job["title"].strip(), "company": company, "location": location})
    return kept, counts


def listing(reader, options):
    max_age_days = int(options.get("max_age_days", 30))
    for company, platform, board in companies(options):
        address, feed_reader = PLATFORMS[platform]
        try:
            jobs = list(feed_reader(board, read_json(reader, address.format(board=quote(board)))))
        except FetchError as error:  # One company's feed must not stop the others.
            print(f"{company} skipped: {error}", file=sys.stderr, flush=True)
            continue
        kept, counts = roles(company, jobs, max_age_days=max_age_days)
        print(f"{company}: {counts['open']} open roles, {counts['australia']} in Australia, "
              f"{counts['engineering']} engineering, {len(kept)} within {max_age_days} days.", flush=True)
        yield from kept


def record_from(candidate, description):
    description = (description or "").strip()
    if not description:
        raise Rejected("the posting has no description")
    posted = candidate.get("posted")
    return {
        "canonical_url": candidate["url"],
        "title": candidate["title"],
        "company": candidate["company"],
        "location": candidate["location"],
        "description": description_with_details(description, candidate.get("details") or ()),
        "posted_label": f"Posted {posted.date().isoformat()}" if posted else None,
        "captured_at": datetime.now(timezone.utc).isoformat(),
    }


def read(reader, candidate):
    """The feed already holds each role's description, so reading a role makes no request."""
    return record_from(candidate, candidate.get("description"))
