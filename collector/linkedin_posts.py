"""Hiring posts on LinkedIn, read through a temporary tab in the dedicated Chrome window.

Recruiters and hiring managers often announce a role in an ordinary post instead of a
job listing. This board runs the post searches in `[linkedinposts]` of
config/workflow.toml in the signed-in browser, sorted by latest, and keeps posts that
announce an engineering role in Australia. Job seekers' posts and digests of many
unrelated roles are left out. The rules use keywords only and make no model call.

LinkedIn pauses an account's search after many searches in a short time, so this
board belongs to the full collection only, which runs twice a week. It stops as
soon as LinkedIn shows its pause notice.

A post in the search results carries no address of its own, so a post is identified
by its text, and the stored description says who posted it and how to find it. The
same advertisement reposted by several pages is one post.
"""

import hashlib
import re
from datetime import datetime, timezone
from random import uniform
from time import sleep
from urllib.parse import urlencode, urlsplit

from .careers import AUSTRALIA, is_engineering_role
from .community.fetch import Blocked, FetchError
from .community.screening import Rejected, description_with_details, keywords
from .community.text import tidy

KEY = "linkedinposts"
LABEL = "LinkedIn posts"
HOSTS = ()
SEARCH = "https://www.linkedin.com/search/results/content/"
SEARCH_URL = SEARCH + "?keywords=hiring%20software%20engineer%20sydney&sortBy=%22date_posted%22"
SEARCH_NAME = "LinkedIn hiring posts"
USES_BROWSER = True
LISTED = "hiring posts"
LANGUAGE = "english"
# The stored address of a post: the database reads the source from this form.
ADDRESS = "urn:post:linkedin-posts:{digest}"

POSTS = """() => [...document.querySelectorAll('main [role="listitem"]')].map(item => {
    const author = item.querySelector('a[href*="/in/"], a[href*="/company/"], a[href*="/showcase/"], a[href*="/school/"]');
    const menu = [...item.querySelectorAll('button[aria-label]')].map(button => button.getAttribute('aria-label'))
        .find(label => label.startsWith('Open control menu for post by ')) || '';
    return {
        author: menu.replace('Open control menu for post by ', '').trim(),
        author_url: author ? author.href.split('?')[0] : '',
        text: item.querySelector('[data-testid="expandable-text-box"]')?.innerText || '',
        card: item.innerText.slice(0, 600),
    };
})"""

HIRING = keywords(
    r"#hiring|\b(we|i)\s*(['’]?re|['’]?m| are| am)\s+(now\s+|currently\s+|actively\s+)?(hiring|looking for|seeking|recruiting)\b|"
    r"\b(is|are|now)\s+hiring\b|\bhiring\s*[:|!–-]|\bjob opening|\bopen (role|position)s?\b|\bvacanc(y|ies)\b|"
    r"\bjoin (our|my|the) team\b|\bapply (here|now|via|today|at)\b|\bopportunity (in|for|with)\b|\b(role|position)\s*:"
)
JOB_SEEKER = keywords(
    r"#opentowork|\bopen to (work|new|remote|international|full[- ]time|contract)?\s*(roles?|opportunit\w+|positions?)\b|"
    r"\b(i am|i['’]m|currently) (actively )?(looking|seeking|searching) for (a |an |my |new |the |next )*"
    r"(role|job|position|opportunit\w+|challenge)\b|\bhire me\b|\bavailable for (hire|work|new)\b"
)
# A digest lists many unrelated roles: numbered entries, or entries with their own link or "@Company @City".
DIGEST_ENTRY = re.compile(r"(?m)^.{3,120}\s@\S.{0,60}\s@\S|(?i:apply\s*:)\s*https?://|^\s*\d{1,2}[.)]\s+\S")
DIGEST_ENTRIES = 4
# Seconds between two searches, at least. LinkedIn pauses search after many in a short time.
MIN_DELAY = 20.0
MORE = re.compile(r"\n?\s*(?:…|\.\.\.)\s*more\s*$")
LINK = re.compile(r"https?://\S+")
ROLE_LEAD = re.compile(
    r"(?i)(?:#hiring\b|\bhiring\s*(?:an?\b|for\b|[:|!–-])?|\b(?:role|position|job title|title)\s*[:|–-]|\bjob opening!?\s*\|?|"
    r"\blooking for\s+(?:an?\b|experienced\b)?|\bseeking\s+(?:an?\b)?)\s*"
)
SEGMENT_END = re.compile(r"[\n|•·📍💰💼🌍🚀📅@]|https?://| [–—-] | in (?=[A-Z])| to join\b| who\b| with\b|[.!?](?:\s|$)|\(")
CITIES = {"sydney": "Sydney, NSW", "parramatta": "Sydney, NSW", "melbourne": "Melbourne, VIC", "brisbane": "Brisbane, QLD",
          "gold coast": "Gold Coast, QLD", "perth": "Perth, WA", "adelaide": "Adelaide, SA", "canberra": "Canberra, ACT",
          "hobart": "Hobart, TAS", "darwin": "Darwin, NT", "newcastle": "Newcastle, NSW", "wollongong": "Wollongong, NSW",
          "geelong": "Geelong, VIC"}
CITY = re.compile(r"(?i)\b(" + "|".join(CITIES) + r")\b")
AGE = re.compile(r"^(\d+)\s?(m|h|d|w|mo|yr)\b")
AGE_WORDS = {"m": "minute", "h": "hour", "d": "day", "w": "week", "mo": "month", "yr": "year"}
EMPLOYER = re.compile(r"(?:\bat\s+|@\s*)([A-Z0-9][\w&.'’\- ]{1,40}?)\s*(?:$|[|,•·(]| - )")
AGGREGATOR = re.compile(r"(?i)\bjobs?\b|\bcareers?\b|\bhiring\b|\bvacanc")


class Reader:
    """One temporary tab in the signed-in browser, with pauses a person would make."""

    def __init__(self, page, delay=6.0):
        self.page = page
        self.delay = max(delay, MIN_DELAY)
        self.request_count = 0

    def search(self, query, *, posted="past-24h", scrolls=3):
        if self.request_count:
            sleep(uniform(self.delay, self.delay * 1.6))
        self.request_count += 1
        address = SEARCH + "?" + urlencode({"keywords": query, "datePosted": f'"{posted}"', "sortBy": '"date_posted"'})
        self.page.goto(address, wait_until="domcontentloaded", timeout=30000)
        from . import linkedin  # Imported here: the LinkedIn reader imports the board registry.
        try:
            linkedin.check_access(self.page)
        except linkedin.StopCollection as stopped:
            raise Blocked(f"{stopped} Open LinkedIn in the dedicated Chrome window; nothing was bypassed.") from stopped
        if not urlsplit(self.page.url).path.startswith("/search/results/content"):
            raise Blocked("LinkedIn left the post search page.")
        results = self.page.locator('main [role="listitem"]')
        empty = self.page.get_by_text("No results found")
        paused = self.page.get_by_text(linkedin.SEARCH_PAUSED)
        try:
            results.or_(empty).or_(paused).first.wait_for(timeout=15000)
        except Exception as error:  # Playwright's timeout: neither posts nor a notice appeared.
            raise FetchError(f"LinkedIn showed no post results for '{query}'.") from error
        if paused.count():
            raise Blocked("LinkedIn paused search on this account for unusual search traffic. "
                          "Nothing was bypassed; leave post searches alone until LinkedIn lifts the pause.")
        # The results scroll inside the page's main panel, so the pointer rests on it first.
        box = self.page.locator("main").first.bounding_box()
        if box:
            self.page.mouse.move(box["x"] + box["width"] / 2, box["y"] + min(box["height"], 600) / 2)
        unchanged = 0
        for _ in range(scrolls):  # Stop early once two scrolls bring no further posts.
            before = results.count()
            self.page.mouse.wheel(0, 5000)
            self.page.wait_for_timeout(int(uniform(1800, 3200)))
            unchanged = unchanged + 1 if results.count() == before else 0
            if unchanged == 2:
                break
        return self.page.evaluate(POSTS)


def clean(text):
    """Drop emoji, hashtags' marks and decoration around a role name."""
    text = re.sub(r"[^\w\s&+#./,()'’:-]", " ", text or "")
    text = re.sub(r"#(?=\w)", "", text)
    return re.sub(r"\s+", " ", text).strip(" -–—:|,./")


def role_named(text):
    """The engineering role a post announces, or None. A lead such as "#hiring" or "Role:" is tried first."""
    candidates = []
    for match in ROLE_LEAD.finditer(text):
        rest = text[match.end():match.end() + 140]
        end = SEGMENT_END.search(rest)
        candidates.append(rest[:end.start()] if end else rest)
    for line in text.splitlines():
        candidates.extend(re.split(r"[|•·:]| [–—-] |https?://\S+", line))
    for candidate in candidates:
        title = re.sub(r"^\d+[.)]\s*", "", clean(candidate))
        title = re.sub(r"(?i)^(we(['’]re| are)|i['’]?m|now|urgent(ly)?|hiring|an?|the|experienced|for)\s+", "", title).strip()
        if 5 <= len(title) <= 80 and len(title.split()) <= 9 and is_engineering_role(title) and not HIRING.fullmatch(title):
            return title
    return None


def location_in(text):
    match = CITY.search(text)
    return CITIES[match[1].lower()] if match else "Australia"


def headline_and_age(card, author):
    """The line under the author's name and the post's age, from the top of a result card."""
    lines = [line.strip() for line in (card or "").splitlines() if line.strip()]
    lines = lines[lines.index(author) + 1:] if author in lines else lines[1:]
    headline = age = None
    for line in lines[:6]:
        if match := AGE.match(line):
            count, unit = int(match[1]), AGE_WORDS[match[2]]
            age = f"{count} {unit}{'' if count == 1 else 's'} ago"
            break
        if not line.startswith("•") and line not in ("Follow", "Feed post") and headline is None:
            headline = line
    return headline, age


def employer(author, author_url, headline):
    """The company a post is hiring for, when the author's page or headline names one."""
    path = urlsplit(author_url or "").path
    if path.startswith("/company/"):
        return None if AGGREGATOR.search(author or "") else author or None
    if path.startswith("/in/") and (match := EMPLOYER.search(headline or "")):
        return match[1].strip()
    return None


def post_address(text):
    """The stored address of a post: a digest of its words. Links are left out, since each repost shortens them anew."""
    words = " ".join(LINK.sub(" ", text or "").split()).casefold()
    return ADDRESS.format(digest=hashlib.sha256(words.encode()).hexdigest()[:20])


def rejection_reason(text, blocked_authors=(), author=""):
    """Why a post is not a job advertisement worth capturing, or None."""
    if any(name.casefold() in (author or "").casefold() for name in blocked_authors):
        return "author on the blocked list"
    if JOB_SEEKER.search(text):
        return "job seeker's post"
    if len(DIGEST_ENTRY.findall(text)) >= DIGEST_ENTRIES:
        return "digest of many roles"
    if not HIRING.search(text):
        return "not a hiring post"
    if not AUSTRALIA.search(text):
        return "no Australian location"
    return None


def candidate_from(post, blocked_authors=()):
    """A capture candidate for a hiring post, or the reason it is left out."""
    text = MORE.sub("", tidy(post.get("text")))
    if len(text) < 80:
        return None, "too short to describe a role"
    if reason := rejection_reason(text, blocked_authors, post.get("author")):
        return None, reason
    title = role_named(text)
    if not title:
        return None, "no engineering role named"
    return {"url": post_address(text), "title": title, "text": text,
            "author": post.get("author") or "", "author_url": post.get("author_url") or "", "card": post.get("card") or ""}, None


def window(days):
    """LinkedIn's date filter that covers a look-back of this many days."""
    return "past-24h" if days <= 1 else "past-week" if days <= 7 else "past-month"


def listing(reader, options):
    blocked = options.get("blocked_authors") or ()
    days = int(options.get("max_age_days", 1))
    scrolls = int(options.get("scrolls", 6))
    for query in options.get("queries") or ():
        posts = reader.search(query, posted=window(days), scrolls=scrolls)
        kept, reasons = [], {}
        for post in posts:
            candidate, reason = candidate_from(post, blocked)
            if candidate:
                kept.append(candidate)
            else:
                reasons[reason] = reasons.get(reason, 0) + 1
        left_out = ", ".join(f"{count} {reason}" for reason, count in sorted(reasons.items(), key=lambda item: -item[1]))
        print(f"LinkedIn posts '{query}': {len(posts)} posts, {len(kept)} hiring posts for engineering roles in Australia"
              f"{' (left out: ' + left_out + ')' if left_out else ''}.", flush=True)
        yield from kept


# A word LinkedIn's search reads as written: letters and digits, with an apostrophe or hyphen inside.
PLAIN_WORD = re.compile(r"[A-Za-z0-9]+(?:['’-][A-Za-z0-9]+)*")
PHRASE_WORDS = (5, 8)
DETAILS_HEADING = "\n\nListing details\n"


def phrases(text):
    """Runs of plain words that stand together in the post, in order.

    A quoted search finds only words that follow each other in the post, so a run ends at a line break,
    a link, a hashtag, an emoji, a symbol such as | or /, and after a word that carries punctuation.
    """
    for line in LINK.sub(" \x00 ", text or "").splitlines():
        run = []
        for token in line.split():
            word = token.rstrip(",.;:!?")
            if PLAIN_WORD.fullmatch(word):
                run.append(word)
            if run and (word != token or not PLAIN_WORD.fullmatch(word)):
                yield run
                run = []
        if run:
            yield run


def find_address(text):
    """A LinkedIn search that leads back to the post: words that stand together in it, quoted."""
    shortest, longest = PHRASE_WORDS
    runs = list(phrases(text))
    words = next((run for run in runs if len(run) >= shortest), max(runs, key=len, default=None))
    return SEARCH + "?" + urlencode({"keywords": '"' + " ".join(words[:longest]) + '"'}) if words else None


def post_text(description):
    """The post's own words, without the listing details stored after them."""
    return (description or "").split(DETAILS_HEADING, 1)[0]


def find_link(description):
    """The search address for a stored post, for the Job Library's link to it.

    It is built from the post's words each time, so a post stored with an earlier, weaker search gets the current one.
    """
    match = re.search(r"(?m)^Find the post: (\S+)$", description or "")
    if not match or not match[1].startswith(SEARCH):
        return None
    return find_address(post_text(description)) or match[1]


def post_links(description, limit=3):
    """The links written in the post itself, such as where to apply."""
    links = []
    for link in LINK.findall(post_text(description)):
        link = link.rstrip(".,;:!?)]}\"'")
        if link.startswith("https://") and link not in links:
            links.append(link)
    return links[:limit]


def author_page(description):
    """The LinkedIn page of whoever posted, where the post is listed among their recent ones."""
    match = re.search(r"(?m)^Author's page: (https://www\.linkedin\.com/\S+)$", description or "")
    return match[1] if match else None


def record_from(candidate):
    text = candidate["text"]
    author = candidate["author"]
    headline, age = headline_and_age(candidate.get("card"), author)
    if not text:
        raise Rejected("the post has no text")
    return {
        "canonical_url": candidate["url"],
        "title": candidate["title"],
        "company": employer(author, candidate["author_url"], headline),
        "location": location_in(text),
        "description": description_with_details(text, (
            ("Posted by", f"{author} ({headline})" if author and headline else author or None),
            ("Author's page", candidate["author_url"] or None),
            ("Find the post", find_address(text)),
            ("How to apply", "Follow the link in the post, or message its author on LinkedIn."),
        )),
        "posted_label": age,
        "captured_at": datetime.now(timezone.utc).isoformat(),
    }


def read(reader, candidate):
    """The search results already hold the whole post, so reading one opens no page."""
    return record_from(candidate)
