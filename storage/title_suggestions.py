"""Suggest title filters from the scores so far.

Every posting that is collected costs a company review and a score. A phrase whose
titles were scored many times without one of them reaching the library, and without one
application, marks roles that can be skipped at collection. The suggestions are only
shown; a filter is added by the owner.
"""
import re
from collections import defaultdict

from .title_blacklist import TITLE_ALLOWED
from .visibility import DISPLAY_SCORE, VISIBLE_MIN_SCORE

MIN_JOBS = 5        # scored postings a phrase needs before it is suggested
MARGIN = 5          # the best of them must stay this far below the score the library shows
MAX_WORDS = 3
LIMIT = 12
WORD = re.compile(r"[a-z0-9][a-z0-9+#.]*")
# Words that say nothing about the kind of role on their own.
PLAIN = frozenset("a an and at for in of on or the to with - sydney melbourne brisbane perth australia remote hybrid "
                  "contract permanent role roles opportunity months month".split())
# Seniority alone can be a filter, but it does not start or end a longer phrase.
LEVELS = frozenset("senior sr junior jr mid principal staff graduate associate".split())


def scored_titles(conn):
    """(title, displayed score, applied) for the latest scored capture of each job that no filter hides yet."""
    return conn.execute(
        f"""SELECT DISTINCT ON (c.job_id) c.title, {DISPLAY_SCORE}, j.applied_at IS NOT NULL
            FROM public.linkedin_job_captures c JOIN public.linkedin_jobs j ON j.id = c.job_id
            WHERE c.match_score IS NOT NULL AND c.capture_kind <> 'duplicate'
              AND NOT c.company_blacklisted AND NOT c.clearance_required AND {TITLE_ALLOWED}
            ORDER BY c.job_id, c.captured_at DESC"""
    ).fetchall()


def phrases(title, max_words=MAX_WORDS):
    """The runs of up to max_words neighbouring words in a title."""
    found = set()
    for part in re.split(r"[^\w\s+#.]+", (title or "").lower()):  # a phrase does not cross punctuation
        words = WORD.findall(part)
        for size in range(1, max_words + 1):
            for start in range(len(words) - size + 1):
                run = words[start:start + size]
                edges = {run[0], run[-1]}
                if not all(word in PLAIN or word.isdigit() for word in run) and not edges & PLAIN and not (size > 1 and edges & LEVELS):
                    found.add(" ".join(run))
    return found


def matcher(keyword):
    """The same match a stored title filter makes."""
    literal = r"\s+".join(re.escape(word) for word in keyword.split())
    return re.compile(rf"(?<!\w){literal}(?!\w)", re.IGNORECASE)


def suggest(rows, *, threshold=VISIBLE_MIN_SCORE - MARGIN, min_jobs=MIN_JOBS, limit=LIMIT):
    """Phrases whose scored titles all stayed below the threshold and were never applied to.

    Returns [{"keyword", "jobs", "best", "examples"}], the most frequent first. A phrase
    is left out when a shorter suggested phrase already covers it.
    """
    rows = [(title, score, applied) for title, score, applied in rows if title]
    counts, reached = defaultdict(int), set()
    for title, score, applied in rows:
        for phrase in phrases(title):
            counts[phrase] += 1
            if applied or score >= threshold:
                reached.add(phrase)
    suggestions = []
    for phrase in sorted((phrase for phrase, count in counts.items() if count >= min_jobs and phrase not in reached),
                         key=lambda phrase: (len(phrase.split()), -counts[phrase], phrase)):
        if any(matcher(chosen["keyword"]).search(phrase) for chosen in suggestions):
            continue
        pattern = matcher(phrase)  # the count a filter would really have, checked against every title
        matched = [(title, score, applied) for title, score, applied in rows if pattern.search(title)]
        if len(matched) < min_jobs or any(applied or score >= threshold for _, score, applied in matched):
            continue
        titles = list(dict.fromkeys(title for title, _, _ in sorted(matched, key=lambda item: -item[1])))
        scores = [score for _, score, _ in matched]
        suggestions.append({"keyword": phrase, "jobs": len(matched), "best": max(scores),
                            "average": sum(scores) / len(scores), "examples": titles[:2]})
    return sorted(suggestions, key=lambda item: (-item["jobs"], item["keyword"]))[:limit]


def current(conn):
    return suggest(scored_titles(conn))
