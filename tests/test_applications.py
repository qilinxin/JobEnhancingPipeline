"""Applications page: outcomes, reply rates by score, source and company, and who may see it."""
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from storage.migrate import MIGRATIONS
from web import applications
from web.library_view import render_shell

NOW = datetime(2026, 12, 14, 12, tzinfo=timezone.utc)


def applied(capture_id, title, company, source, days_ago, outcome=None, score=80.0, replied_after=3):
    at = NOW - timedelta(days=days_ago)
    return (capture_id, title, company, source, at, outcome, at + timedelta(days=replied_after) if outcome else None, score)


ROWS = [
    applied(1, "Java Developer", "Acme & Co", "SEEK", 2),
    applied(2, "Backend Engineer", "Acme & Co", "SEEK", 20, "rejected", 78.0),
    applied(3, "Software Engineer", "Birch", "LinkedIn", 30, "interview", 91.5),
    applied(4, "Platform Engineer", None, "LinkedIn posts", 25, None, 64.0),
    applied(5, "Developer", "Cedar", "Company careers", 6, "offer", None),
]


class ApplicationsPageTests(unittest.TestCase):
    def test_tally_counts_replies_interviews_and_waiting(self):
        self.assertEqual(applications.tally(ROWS), {"applied": 5, "replied": 3, "interviews": 2, "rejected": 1, "waiting": 2})
        self.assertEqual(applications.rate(3, 5), "60%")
        self.assertEqual(applications.rate(0, 0), "–")
        self.assertEqual([applications.band(score) for score in (75, 74.9, 60, 12, None)],
                         ["75 and over", "60 to 74", "60 to 74", "Under 60", "Not scored"])

    def test_page_shows_totals_breakdowns_and_one_form_per_application(self):
        page = applications.render(ROWS, NOW)
        self.assertIn("<strong>5</strong><span>applications</span>", page)
        self.assertIn("<strong>3 (60%)</strong><span>replies</span>", page)
        self.assertIn("<strong>1</strong><span>quiet over 14 days</span>", page)
        # Score bands: 75 and over holds captures 1, 2 and 3; two of the three replied.
        self.assertIn('<tr><td>75 and over</td><td class="number">3</td><td class="number">2</td><td class="number">67%</td>', page)
        self.assertIn('<tr><td>Not scored</td><td class="number">1</td>', page)
        self.assertIn('<tr><td>LinkedIn posts</td><td class="number">1</td><td class="number">0</td><td class="number">0%</td>', page)
        # A company is listed when applied to twice or when it replied; a single silent one is not.
        self.assertIn("<td>Acme &amp; Co</td>", page.split("Every application")[0])
        self.assertNotIn("Company not named", page.split("Every application")[0])
        self.assertEqual(page.count('action="/outcome"'), 5)
        self.assertIn('<option value="interview" selected>Interview</option>', page)
        self.assertIn('<a class="source-link" href="/captures/3">Software Engineer</a>', page)

    def test_an_empty_page_says_how_to_start(self):
        self.assertIn("No job is marked as applied yet", applications.render([], NOW))

    def test_an_unknown_outcome_is_refused_before_the_database_is_asked(self):
        with self.assertRaisesRegex(ValueError, "Invalid application outcome"):
            applications.set_outcome(None, 1, "ghosted")

    def test_the_outcome_columns_come_from_a_migration_and_match_the_page(self):
        self.assertEqual(MIGRATIONS[-1], "add_application_outcomes.sql")
        sql = (Path(__file__).resolve().parents[1] / "storage/sql/add_application_outcomes.sql").read_text(encoding="utf-8")
        for value, _ in applications.OUTCOMES:
            self.assertIn(f"'{value}'", sql)

    def test_guests_do_not_see_the_applications_entry(self):
        self.assertIn('href="/applications"', render_shell("Captured jobs", ""))
        self.assertNotIn('href="/applications"', render_shell("Captured jobs", "", guest=True))


if __name__ == "__main__":
    unittest.main()
