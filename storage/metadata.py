"""Derive display and screening fields from the original LinkedIn capture."""

import re

METRO_NAMES = {
    "brisbane city": "Brisbane",
    "carlton": "Melbourne",
    "greater melbourne area": "Melbourne",
    "greater sydney area": "Sydney",
    "hornsby": "Sydney",
    "woollahra": "Sydney",
}
NON_CITY_LOCATIONS = {
    "australia", "australian capital territory", "new south wales", "northern territory",
    "queensland", "south australia", "tasmania", "victoria", "western australia",
    "act", "nsw", "nt", "qld", "sa", "tas", "vic", "wa", "remote", "hybrid", "on-site",
}
CLEARANCE_TERM = (
    r"(?:\b(?:government |defence )?security clearance\b|"
    r"\b(?:nv[\s-]*[12]|negative vetting(?:\s+level)?\s*(?:one|two|[12])|"
    r"positive vetting|tspv)\b|\b(?:baseline|pv|agsva) (?:security )?clearance\b)"
)
CLEARANCE_OPTIONAL = re.compile(
    r"\b(?:not (?:strictly )?(?:required|mandatory|needed|necessary)|no (?:active |current )?"
    r"(?:government |defence )?security clearance|optional|preferred|desirable|"
    r"nice to have|advantageous|a plus|an advantage|beneficial|highly regarded|well regarded|a bonus|ideally)\b", re.I,
)
CLEARANCE_REQUIRED = re.compile(
    rf"(?:\b(?:must|requires?|required to|need to|eligible to|ability to)\b.{{0,115}}{CLEARANCE_TERM}|"
    rf"{CLEARANCE_TERM}.{{0,65}}\b(?:required|mandatory|essential|a must|is must|ability to obtain)\b|"
    # "with a current Security Clearance (NV1 or NV2)", "hold an active NV1 clearance"
    rf"\b(?:active|current|existing|valid|hold(?:s|ing)?|holder of)\b.{{0,30}}{CLEARANCE_TERM}|"
    r"^\W*(?:active|current|valid)\s+(?:(?:government|defence)\s+)?security clearance\W*$|"
    r"^\W*(?:(?:government |defence )?security clearance\s*:\s*)?"
    r"(?:(?:active|current|valid)\s+)?"
    r"(?:nv[\s-]*[12]|negative vetting(?:\s+level)?\s*(?:one|two|[12])|positive vetting|baseline clearance)"
    r"(?:\s+(?:security )?clearance)?\W*$|"
    r"^\W*security clearance\s*:\s*(?:baseline|nv[\s-]*[12]|pv|positive vetting)\W*$)",
    re.I,
)
OUTSOURCED_HIRE = re.compile(
    r"\b(?:this (?:is|will be) an outsourced (?:role|position)|"
    r"(?:this|the) (?:role|position) (?:is|will be) outsourced|"
    r"hiring model\s*:\s*outsourced|"
    r"(?:be|are|will be) seconded to (?:our |a |the )?client|"
    r"labou?r hire (?:role|position|engagement|arrangement)|"
    r"(?:employed by us|on our payroll)[^.!?;]{0,90}"
    r"(?:placed with|assigned to|working (?:at|for)) (?:our |a |the )?client)\b", re.I,
)
DIRECT_HIRE = re.compile(
    r"\b(?:hiring model\s*:\s*direct hire|this (?:is|will be) (?:a )?direct hire|"
    r"direct employment (?:with|by) (?:the (?:client|employer|company)|us)|"
    r"(?:you(?:'ll| will) be|successful (?:candidate|applicant) will be) "
    r"(?:employed|hired) directly by)\b", re.I,
)
HIRING_NEGATION = re.compile(r"\b(?:not (?:an? )?|no |rather than )$", re.I)


def classify_hiring_model(description):
    """Classify the hiring arrangement when the posting states it explicitly."""
    text = " ".join(description.split())
    labels = {
        label
        for label, pattern in (("Outsourced", OUTSOURCED_HIRE), ("Direct hire", DIRECT_HIRE))
        if any(not HIRING_NEGATION.search(text[:match.start()]) for match in pattern.finditer(text))
    }
    return labels.pop() if len(labels) == 1 else None


def posting_fields(capture):
    company = capture.get("company")
    location = capture.get("location")
    posted = capture.get("posted_label")
    if company and not location:
        # Some earlier captures stored the complete LinkedIn header as company.
        lines = [line.strip() for line in company.splitlines() if line.strip()]
        if len(lines) == 2 and lines[0] == capture["title"] and " • " in lines[1]:
            company, location = lines[1].split(" • ", 1)
        elif len(lines) >= 3 and lines[1] == capture["title"] and " · " in lines[2]:
            location, label, *_ = lines[2].split(" · ")
            company = lines[0]
            if not posted and re.search(r"\b(?:ago|just now)\b", label, re.I):
                posted = label
    return company, location, posted


def derive_metadata(capture):
    _, location, _ = posting_fields(capture)
    locality = re.sub(r"\s*\([^)]*\)\s*$", "", (location or "").split(",", 1)[0]).strip()
    city = None if locality.casefold() in NON_CITY_LOCATIONS else (
        METRO_NAMES.get(locality.casefold(), locality) or None
    )
    description = capture["description"]
    clauses = re.split(r"[.!?;]\s+|\n", description)
    clearance_required = any(
        CLEARANCE_REQUIRED.search(clause) and not CLEARANCE_OPTIONAL.search(clause)
        for clause in (" ".join(part.split()).rstrip(".") for part in clauses)
    )
    return city, clearance_required


AMOUNT = r"(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)(?!\d)\s?(k\b)?(?!\s?(?:m|b|bn|mil|million|billion)\b)"
PAY = re.compile(rf"\$\s?{AMOUNT}(?:(?:\s?/\s?\w+)?\s*(?:-|–|—|to)\s*(?:(?:A|AU|AUD)?\s?\$\s?)?{AMOUNT})?", re.I)
PAY_PERIODS = (
    ("day", re.compile(r"per day|p[./]?d\b|/\s?day|a day|daily|day rate", re.I), (150, 3000)),
    ("hr", re.compile(r"per hour|p[./]?h\b|/\s?h(?:ou)?r|an hour|hourly", re.I), (20, 300)),
    ("year", re.compile(r"per annum|p[./]?a\b|a year|per year|/\s?y(?:ea)?r|annual|package|salary|super", re.I), (30000, 700000)),
)
NOT_PAY = re.compile(r"\s?(?:[\w-]+ ){0,2}(?:bonus|budget|allowance|voucher|funding|revenue|grant|donation)", re.I)
LEVELS = (
    ("Junior", re.compile(r"\b(?:junior|jr|graduate|grad|entry[- ]level|associate|intern|internship|trainee)\b|\b(?:engineer|developer) I\b", re.I)),
    ("Mid", re.compile(r"\b(?:mid|mid[- ]level|intermediate)\b|\b(?:engineer|developer) II\b", re.I)),
    ("Senior", re.compile(r"\b(?:senior|sr|snr)\b|\b(?:engineer|developer) III\b", re.I)),
)
LEAD = re.compile(r"\b(?:lead|principal|staff|head of)\b", re.I)


def pay_in(text, *, stated=False):
    """The first pay figure in the text as a short label, or None. A stated pay field needs no period word."""
    for match in PAY.finditer(text or ""):
        low, low_k, high, high_k = match.groups()
        after = text[match.end():match.end() + 45]
        if NOT_PAY.match(after):
            continue
        thousands = bool(low_k or high_k)
        low, high = (float(value.replace(",", "")) * (1000 if thousands and float(value.replace(",", "")) < 1000 else 1)
                     if value else None for value in (low, high))
        # The period word closest to the figure is the one that belongs to it.
        period = min(((found.start(), name) for name, words, _ in PAY_PERIODS if (found := words.search(after))),
                     default=(0, None))[1]
        if period is None:
            period = "year" if low >= 30000 else next(
                (name for name, _, (least, most) in PAY_PERIODS[:2] if stated and least <= low <= most), None)
        least, most = next((bounds for name, _, bounds in PAY_PERIODS if name == period), (1, 0))
        if not least <= low <= most or (high is not None and not low <= high <= most):
            continue
        show = (lambda value: f"${round(value / 1000)}k") if period == "year" else (lambda value: f"${value:,.0f}")
        label = show(low) if high is None or show(high) == show(low) else f"{show(low)}–{show(high)}"
        return label if period == "year" else f"{label}/{period}"
    return None


def pay_label(capture):
    """Pay the posting states, taken from its pay field, then its title, then its description."""
    return (pay_in(capture.get("salary_text"), stated=True) or pay_in(capture.get("title"), stated=True)
            or pay_in(capture.get("description")))


def level_label(capture):
    """Seniority the job title states: Junior, Mid, Senior, a span of them, or Lead."""
    title = capture.get("title") or ""
    if LEAD.search(title):
        return "Lead"
    found = [name for name, words in LEVELS if words.search(title)]
    return "–".join(dict.fromkeys((found[0], found[-1]))) if found else None
