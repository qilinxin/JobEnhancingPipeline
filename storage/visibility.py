"""Shared Job Library score and visibility rules."""

from zoneinfo import ZoneInfo

from .title_blacklist import TITLE_ALLOWED
from core.settings import SETTINGS

CLIENT_DELIVERY_PENALTY = int(SETTINGS["scoring"]["client_delivery_penalty"])
VISIBLE_MIN_SCORE = int(SETTINGS["scoring"]["visible_min_score"])

THIN_POSTING_LENGTH = int(SETTINGS["scoring"].get("thin_posting_length", 0))
THIN_POSTING_PENALTY = int(SETTINGS["scoring"].get("thin_posting_penalty", 0))

SYDNEY = ZoneInfo("Australia/Sydney")
# A short posting names few requirements, so a strong match on them says less.
# Length in UTF-8 bytes: Chinese text says more per character than English.
THIN_POSTING = f"octet_length(c.description) < {THIN_POSTING_LENGTH}"
DISPLAY_SCORE = f"""CASE WHEN c.match_score IS NULL THEN NULL ELSE GREATEST(c.match_score
    - CASE WHEN c.delivery_reviewed_at IS NOT NULL AND c.reviewed_delivery_model = 'Client delivery'
           THEN {CLIENT_DELIVERY_PENALTY} ELSE 0 END
    - CASE WHEN {THIN_POSTING} THEN {THIN_POSTING_PENALTY} ELSE 0 END, 0)
END"""


def is_thin(description):
    """The same rule as THIN_POSTING, for a posting already loaded. A row without its text is not judged."""
    return description is not None and len(description.encode("utf-8")) < THIN_POSTING_LENGTH


def score_adjustments(row):
    """[(reason, points)] taken off the base score of a loaded capture, matching DISPLAY_SCORE."""
    adjustments = []
    if row.get("delivery_reviewed_at") and row.get("reviewed_delivery_model") == "Client delivery":
        adjustments.append(("outsourcing adjustment", CLIENT_DELIVERY_PENALTY))
    if is_thin(row.get("description")) and THIN_POSTING_PENALTY:
        adjustments.append(("limited detail adjustment", THIN_POSTING_PENALTY))
    return adjustments
VISIBLE_CAPTURES = f"""
    c.capture_kind <> 'duplicate' AND NOT c.company_blacklisted AND NOT c.clearance_required
    AND {TITLE_ALLOWED}
    AND (c.match_score IS NULL OR ({DISPLAY_SCORE}) >= {VISIBLE_MIN_SCORE})
"""
