"""Validate requirement evidence and calculate an auditable score ledger."""
import re
import unicodedata

CATEGORY_POINTS = {"technical": 70, "experience": 10, "domain": 10, "preferred": 10}
CATEGORY_LABELS = {"technical": "Required technical skills", "experience": "Experience and scope",
                   "domain": "Domain and responsibilities", "preferred": "Preferred qualifications"}
LEVELS = {0: "No evidence", 1: "Familiarity / exposure", 2: "Working knowledge",
          3: "Hands-on proficiency", 4: "Expert / production ownership"}


def normalized(text):
    text = unicodedata.normalize("NFKC", text).translate(str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"', "–": "-", "—": "-"}))
    text = text.replace("**", "").replace("`", "")
    return re.sub(r"\s+", " ", text).strip().casefold()


POSTER_HEADING = "requirements added by the job poster"
POSTER_SHARE = 0.30


def poster_experience_lines(description):
    """Recognise explicitly separate, consecutive numeric experience requirements."""
    lines = [normalized(line).lstrip("•●▪- ") for line in description.splitlines()]
    required = set()
    for index, line in enumerate(lines):
        if line.rstrip(":") != POSTER_HEADING:
            continue
        for item in lines[index + 1:]:
            if not item:
                continue
            if not re.match(r"^\d+\s*\+?\s+years?\s+of\s+(?:work\s+)?experience\s+with\s+.+", item):
                break
            required.add(item.rstrip("."))
    return required


def calculate_requirements(items, description, resume, title=""):
    """Score the requirements. Each one quotes the posting, in its description or its title, and the resume master."""
    if not items:
        raise ValueError("No job requirements were returned.")
    poster_lines = poster_experience_lines(description)
    poster_items = [item for item in items if normalized(item["jd_quote"]).rstrip(".") in poster_lines]
    if len(poster_items) != len(poster_lines) or {
        normalized(item["jd_quote"]).rstrip(".") for item in poster_items
    } != poster_lines:
        raise ValueError("Each individually listed poster experience minimum needs one exact requirement quote.")
    if any(item["required_level"] != 4 for item in poster_items):
        raise ValueError("Individually listed poster experience minimums require level 4.")
    regular_items = [item for item in items if item not in poster_items]
    totals = {}
    seen = set()
    for item in items:
        category = item["category"]
        level, evidence = item["required_level"], item["evidence_level"]
        if category not in CATEGORY_POINTS or level not in (1, 2, 3, 4) or evidence not in LEVELS:
            raise ValueError("Invalid requirement category or evidence level.")
        key = (category, normalized(item["name"]))
        if key in seen or not key[1]:
            raise ValueError("Empty or duplicate requirement.")
        seen.add(key)
        jd_quote = normalized(item["jd_quote"])
        # Short community posts often state the role only in the title.
        if not jd_quote or (jd_quote not in normalized(description) and jd_quote not in normalized(title or "")):
            raise ValueError(f"Requirement quote is not present in the job title or description: {item['name']}")
        quote = normalized(item["resume_quote"])
        if evidence and (not quote or quote not in normalized(resume)):
            raise ValueError(f"Evidence quote is not present in the verified resume master: {item['name']}")
        if item in regular_items:
            totals[category] = totals.get(category, 0) + level
    poster_share = (POSTER_SHARE if regular_items else 1) if poster_items else 0
    normalization = 100 * (1 - poster_share) / sum(CATEGORY_POINTS[c] for c in totals) if totals else 0
    ledger = []
    for item in items:
        poster_requirement = item in poster_items
        if poster_requirement:
            maximum = 100 * poster_share / len(poster_items)
        else:
            maximum = CATEGORY_POINTS[item["category"]] * normalization * item["required_level"] / totals[item["category"]]
        credit = min(item["evidence_level"] / item["required_level"], 1)
        ledger.append(dict(item, available=maximum, earned=maximum * credit,
                           poster_requirement=poster_requirement,
                           status="met" if credit == 1 else "partial" if credit else "unverified"))
    score = round(sum(item["earned"] for item in ledger), 2)
    core = [item for item in ledger if item["category"] == "technical" and item["required_level"] >= 3]
    core_total = sum(item["available"] for item in core)
    core_credit = sum(item["earned"] for item in core) / core_total if core_total else 1
    core_cap = 59 if core_credit < 0.5 else 74 if core_credit < 0.75 else 100
    uncapped_score = score
    score = min(score, core_cap)
    breakdown = ", ".join(
        f"{CATEGORY_LABELS[c]} {sum(i['earned'] for i in ledger if i['category'] == c and not i['poster_requirement']):.2f}/{CATEGORY_POINTS[c]*normalization:.2f}"
        for c in CATEGORY_POINTS if c in totals
    )
    if core_cap < 100:
        breakdown += f", Core technical coverage {core_credit:.0%}; score capped at {core_cap}"
    if poster_items:
        earned = sum(item["earned"] for item in ledger if item["poster_requirement"])
        poster_breakdown = f"Job poster minimums {earned:.2f}/{100*poster_share:.2f}"
        breakdown = ", ".join(part for part in (poster_breakdown, breakdown) if part)
    return score, {"version": 2, "base_score": score, "uncapped_score": uncapped_score, "core_coverage": core_credit, "core_cap": core_cap, "requirements": ledger}, breakdown
