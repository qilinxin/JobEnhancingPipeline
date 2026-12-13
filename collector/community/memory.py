"""Remember the posts a board's reader left out, so later runs do not open them again.

The record lives in the ignored `local/` directory. It is dropped when the screening
rules change, and each entry lapses after a month, so a post is judged again under
new rules and an edited post gets a second look.
"""

import hashlib
import json
import os
from datetime import date, timedelta
from pathlib import Path

from . import screening

DEFAULT_PATH = Path(__file__).resolve().parents[2] / "local/community/left_out.json"
KEEP_DAYS = 30


def rules_version():
    return hashlib.sha256(Path(screening.__file__).read_bytes()).hexdigest()[:16]


class LeftOut:
    def __init__(self, path=None, *, today=None, version=None):
        self.path = Path(path or os.environ.get("JOB_COMMUNITY_LEFT_OUT", DEFAULT_PATH))
        self.today = today or date.today()
        self.version = version or rules_version()
        self.posts = {}
        try:
            stored = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            stored = {}
        if isinstance(stored, dict) and stored.get("rules") == self.version:
            oldest = (self.today - timedelta(days=KEEP_DAYS)).isoformat()
            self.posts = {url: entry for url, entry in (stored.get("posts") or {}).items()
                          if isinstance(entry, dict) and str(entry.get("seen", "")) >= oldest}

    def __contains__(self, url):
        return url in self.posts

    def add(self, url, reason):
        self.posts[url] = {"reason": str(reason), "seen": self.today.isoformat()}

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps({"rules": self.version, "posts": self.posts}, ensure_ascii=False, indent=1),
                             encoding="utf-8")
        temporary.replace(self.path)
