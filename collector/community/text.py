"""Turn posting HTML into text and read the date formats the boards use."""

import html
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

SYDNEY = ZoneInfo("Australia/Sydney")

BLOCK_BREAK = re.compile(r"<\s*(br|/p|/div|/li|/tr|/h[1-6])\b[^>]*>", re.I)
DROPPED = re.compile(r"<(script|style|ins|iframe)\b.*?</\1\s*>", re.I | re.S)
TAG = re.compile(r"<[^>]+>")
DATE = re.compile(r"(\d{1,4})-(\d{1,2})-(\d{1,4})(?:\s+(\d{1,2}):(\d{2}))?")
AGE = re.compile(r"(\d+)\s*(分钟|小时|天|周|个月|年)前")
AGE_UNITS = {"分钟": timedelta(minutes=1), "小时": timedelta(hours=1), "天": timedelta(days=1),
             "周": timedelta(weeks=1), "个月": timedelta(days=30), "年": timedelta(days=365)}


def html_to_text(fragment):
    text = DROPPED.sub("", fragment or "")
    # Line breaks in the source carry no meaning; real ones come from <br>, </p> and similar tags.
    text = re.sub(r"\s*\n\s*", " ", text)
    text = BLOCK_BREAK.sub("\n", text)
    text = html.unescape(TAG.sub("", text)).replace("\xa0", " ")
    lines = []
    for line in (re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()):
        if line or (lines and lines[-1]):
            lines.append(line)
    return "\n".join(lines).strip()


def tidy(text):
    """Collapse runs of spaces and blank lines in text read from a rendered page."""
    lines = []
    for line in (re.sub(r"[ \t\xa0]+", " ", line).strip() for line in (text or "").splitlines()):
        if line or (lines and lines[-1]):
            lines.append(line)
    return "\n".join(lines).strip()


def forum_date(text):
    """Read `2026-3-3 15:18` or `7-12-2026` as Sydney time."""
    match = DATE.search(text or "")
    if not match:
        return None
    first, month, last, hour, minute = match.groups()
    if len(first) == 4:
        year, day = int(first), int(last)
    elif len(last) == 4:
        year, day = int(last), int(first)
    else:
        return None
    try:
        return datetime(year, int(month), day, int(hour or 0), int(minute or 0), tzinfo=SYDNEY)
    except ValueError:
        return None


def updated_at(label, now=None):
    """Read `17小时前更新`, `2天前更新` or `2026-10-06更新` as an approximate Sydney time."""
    now = now or datetime.now(SYDNEY)
    if match := AGE.search(label or ""):
        return now - int(match[1]) * AGE_UNITS[match[2]]
    if re.search(r"刚刚|刚才", label or ""):
        return now
    return forum_date(label)


def from_epoch(seconds):
    try:
        seconds = int(seconds)
    except (TypeError, ValueError):
        return None
    return datetime.fromtimestamp(seconds, SYDNEY) if seconds > 0 else None
