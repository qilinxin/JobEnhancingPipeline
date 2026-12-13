"""Version history: its order, the generated changelog and the pages that show it."""
import unittest
from datetime import date
from pathlib import Path

from core.releases import RELEASES, SERIES, VERSION, changelog
from web import releases
from web.library_view import render_shell

ROOT = Path(__file__).resolve().parents[1]


class ReleaseTests(unittest.TestCase):
    def test_releases_run_from_newest_to_oldest(self):
        versions = [tuple(int(part) for part in release["version"].split(".")) for release in RELEASES]
        self.assertEqual(versions, sorted(set(versions), reverse=True))
        self.assertEqual(VERSION, RELEASES[0]["version"])
        dates = [date.fromisoformat(release["date"]) for release in RELEASES]
        self.assertEqual(dates, sorted(dates, reverse=True))
        for release in RELEASES:
            self.assertIn(release["version"].split(".")[0], SERIES)
            self.assertTrue(release["title"] and release["changes"])

    def test_changelog_file_matches_the_release_history(self):
        self.assertEqual((ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), changelog())

    def test_every_page_links_its_version_to_the_release_notes(self):
        for guest in (False, True):
            page = render_shell("Captured jobs", "<p>body</p>", guest=guest)
            self.assertIn(f'<a class="version-link" href="/releases" title="Release notes for version {VERSION}"', page)
            self.assertIn(f"<span>v{VERSION}</span>", page)

    def test_release_notes_list_every_version_and_mark_the_running_one(self):
        page = releases.page()
        for release in RELEASES:
            self.assertIn(f'id="v{release["version"]}"', page)
        self.assertEqual(page.count('class="release-version current"'), 1)
        self.assertIn(f'<span class="release-version current">v{VERSION}</span>', page)
        self.assertIn("13 Dec 2026", page)
        self.assertIn("Job seekers&#x27; posts", page)


if __name__ == "__main__":
    unittest.main()
