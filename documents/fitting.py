"""Fit a resume to its pages with scored bullets.

The model chooses the bullets a posting calls for without seeing the page, so its plan often
runs over two pages or leaves a third of each empty. Here the rendered pages are measured:
while a page has room, the strongest unused bullet of the master is added to a role on that
page, and when the pages overflow the weakest bullet is removed. Every added bullet is the
master's own verified wording.
"""
import re

from documents import bullet_scores
from documents.bullet_scores import DOCUMENTS
from scoring.requirements import normalized

BLANK_SHARE = float(DOCUMENTS.get("page_blank_share", 0.11))
FILL_MIN_SCORE = int(DOCUMENTS.get("fill_min_score", 30))
ROLE_MIN_BULLETS = int(DOCUMENTS.get("role_min_bullets", 3))
ROLE_MAX_BULLETS = 12
MAX_RENDERS = 30
# Three bullets in a row that do not fit mean the room left on the page is smaller than a bullet.
MAX_REJECTED = 3
# A second page that is mostly empty while a third exists holds what spilled from the first.
SPILL_PAGE = 0.35
SAME_WORDS = 0.7
WORD = re.compile(r"[a-z0-9]+")
# Words every bullet has; two bullets about the same platform are not the same bullet for sharing them.
COMMON = frozenset("a an and the of for to in on at with using by from as that which it its into through used use".split())


def blank_share(image):
    """The share of a rendered page below its last line of text, the bottom margin included."""
    from PIL import Image

    with Image.open(image) as page:
        grey = page.convert("L")
        box = grey.point(lambda value: 255 if value < 200 else 0).getbbox()
        return 1.0 if box is None else 1 - box[3] / grey.height


def page_groups(roles):
    """The roles that share a page: the approved five-role layout breaks the page before the third role."""
    indexes = [role["role_index"] for role in roles]
    return [indexes[:2], indexes[2:]] if len(indexes) == 5 else [indexes]


def same_bullet(first, second):
    """Whether two bullets say the same thing: one holds the other, or most of their words are shared."""
    first, second = normalized(first), normalized(second)
    if first in second or second in first:
        return True
    words, other = set(WORD.findall(first)) - COMMON, set(WORD.findall(second)) - COMMON
    return bool(words and other) and len(words & other) / min(len(words), len(other)) >= SAME_WORDS


def scored_plan(plan, sources, posting):
    """Give each planned bullet the score of the master bullet it quotes, and list each role's unused master bullets.

    Returns (scores, pools): scores maps id(bullet) to a number; pools maps a role index to its unused
    bullets, strongest first, as plan bullets carrying the master's wording.
    """
    scores, pools = {}, {}
    # Added bullets carry bold only when the plan's own bullets do, so a role reads as one piece.
    emphasis = any("**" in bullet["text"] for role in plan["resume_roles"] for bullet in role["bullets"])
    for role in plan["resume_roles"]:
        master = bullet_scores.bullets_of(sources[role["role_index"]])
        used = set()
        for bullet in role["bullets"]:
            quote = normalized(bullet["master_quote"])
            quoted = [text for text in master if quote in normalized(text) or normalized(text) in quote]
            used.update(quoted)
            scores[id(bullet)] = max((bullet_scores.score(text, posting)["score"] for text in quoted),
                                     default=bullet_scores.score(bullet["text"], posting)["score"])
        unused = [text for text in master if text not in used and not any(same_bullet(text, bullet["text"]) for bullet in role["bullets"])]
        pool = [{"text": text if emphasis else text.replace("**", ""), "master_quote": text} for text in unused]
        for bullet in pool:
            scores[id(bullet)] = bullet_scores.score(bullet["text"], posting)["score"]
        pools[role["role_index"]] = sorted((bullet for bullet in pool if scores[id(bullet)] >= FILL_MIN_SCORE),
                                           key=lambda bullet: -scores[id(bullet)])
    return scores, pools


def take_out(bullets, bullet):
    """Remove this very bullet, not another one with the same words."""
    del bullets[next(position for position, other in enumerate(bullets) if other is bullet)]


def fit(plan, roles, scores, pools, measure):
    """Add and remove bullets in the plan until the pages are full and no more than two.

    `measure()` builds and renders the resume from the plan as it stands and returns each page's blank share.
    Returns the changes made, for the run's record. Raises ValueError when the pages cannot be brought to two.
    """
    groups = page_groups(roles)
    by_role = {role["role_index"]: role["bullets"] for role in plan["resume_roles"]}
    changes, rejected, added = [], [0] * len(groups), None
    pages = measure()
    for _ in range(MAX_RENDERS):
        if len(pages) > 2:
            group = 0 if len(groups) > 1 and pages[1] > SPILL_PAGE else len(groups) - 1
            if added and added[0] == group:  # The bullet just added is what no longer fits: take it back.
                _, role, bullet = added
                take_out(by_role[role], bullet)
                changes.pop()
                rejected[group] += 1
            else:
                floor = ROLE_MIN_BULLETS if any(len(by_role[role]) > ROLE_MIN_BULLETS for role in groups[group]) else 1
                weakest = min(((scores[id(bullet)], -position, role, bullet) for role in groups[group] if len(by_role[role]) > floor
                               for position, bullet in enumerate(by_role[role])), key=lambda item: item[:2], default=None)
                if weakest is None:
                    break
                take_out(by_role[weakest[2]], weakest[3])
                changes.append({"change": "removed", "role_index": weakest[2], "score": weakest[0], "text": weakest[3]["text"]})
            added = None
            pages = measure()
            continue
        added = None
        # A page that does not exist yet is empty; a single group only has its last page to fill.
        blanks = [pages[index] if index < len(pages) else 1.0 for index in range(len(groups))] if len(groups) > 1 else \
                 [pages[-1] if len(pages) == 2 else 1.0]
        best = None
        for group in sorted(range(len(groups)), key=lambda index: -blanks[index]):
            if blanks[group] <= BLANK_SHARE or rejected[group] >= MAX_REJECTED:
                continue
            best = max(((scores[id(pools[role][0])], role) for role in groups[group]
                        if pools.get(role) and len(by_role[role]) < ROLE_MAX_BULLETS), default=None)
            if best:
                break
        if best is None:
            break
        bullet = pools[best[1]].pop(0)
        # The planned order is kept: the new bullet goes above the first planned bullet that scores lower.
        place = next((position for position, other in enumerate(by_role[best[1]]) if scores[id(other)] < best[0]), len(by_role[best[1]]))
        by_role[best[1]].insert(place, bullet)
        added = (group, best[1], bullet)
        changes.append({"change": "added", "role_index": best[1], "score": best[0], "text": bullet["text"]})
        pages = measure()
    if len(pages) > 2:
        if added:  # The renders ran out on a bullet that does not fit.
            take_out(by_role[added[1]], added[2])
            changes.pop()
            pages = measure()
        if len(pages) > 2:
            raise ValueError("resume does not fit its page budget; choose fewer or shorter bullets without shrinking typography.")
    return changes, pages
