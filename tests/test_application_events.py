"""Application events: how replies move an outcome on, and how they are shown."""
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from storage import application_events
from storage.application_events import next_outcome
from storage.migrate import MIGRATIONS
from web import applications

T0 = datetime(2026, 12, 1, 9, tzinfo=timezone.utc)
LATER = T0 + timedelta(days=3)


class NextOutcomeTests(unittest.TestCase):
    def test_an_acknowledgement_is_not_a_reply(self):
        self.assertIsNone(next_outcome(None, None, "acknowledged", T0))
        self.assertIsNone(next_outcome("interview", T0, "acknowledged", LATER))

    def test_the_first_reply_sets_the_outcome_and_its_time(self):
        self.assertEqual(next_outcome(None, None, "recruiter_call", T0), ("recruiter_call", T0))

    def test_the_outcome_moves_forward_and_never_back(self):
        self.assertEqual(next_outcome("recruiter_call", T0, "interview", LATER), ("interview", LATER))
        self.assertEqual(next_outcome("interview", T0, "offer", LATER), ("offer", LATER))
        self.assertIsNone(next_outcome("interview", T0, "recruiter_call", LATER))

    def test_the_same_outcome_seen_earlier_moves_its_time_back(self):
        self.assertEqual(next_outcome("recruiter_call", LATER, "recruiter_call", T0), ("recruiter_call", T0))
        self.assertIsNone(next_outcome("recruiter_call", T0, "recruiter_call", LATER))

    def test_a_rejection_counts_only_when_it_came_later(self):
        self.assertEqual(next_outcome("interview", T0, "rejected", LATER), ("rejected", LATER))
        self.assertIsNone(next_outcome("interview", LATER, "rejected", T0))
        self.assertEqual(next_outcome("rejected", T0, "interview", LATER), ("interview", LATER))
        self.assertIsNone(next_outcome("rejected", LATER, "interview", T0))


class RecordChecksTests(unittest.TestCase):
    """These are refused before the database is asked, so no connection is needed."""

    def test_an_unknown_kind_or_source_is_refused(self):
        for kind, source in (("ghosted", "manual"), ("interview", "outlook")):
            with self.assertRaisesRegex(ValueError, "Invalid application event"):
                application_events.record(None, 1, kind, T0, source=source, message_id="m1")

    def test_a_time_without_an_offset_is_refused(self):
        with self.assertRaisesRegex(ValueError, "offset"):
            application_events.record(None, 1, "interview", datetime(2026, 12, 1, 9))

    def test_an_email_event_needs_its_message_id(self):
        with self.assertRaisesRegex(ValueError, "message id"):
            application_events.record(None, 1, "interview", T0, source="gmail")


class EventPagesTests(unittest.TestCase):
    def test_the_table_comes_from_a_migration_and_lists_every_kind(self):
        self.assertIn("add_application_events.sql", MIGRATIONS)
        self.assertLess(MIGRATIONS.index("add_application_outcomes.sql"), MIGRATIONS.index("add_application_events.sql"))
        sql = (Path(__file__).resolve().parents[1] / "storage/sql/add_application_events.sql").read_text(encoding="utf-8")
        for value, _ in application_events.KINDS:
            self.assertIn(f"'{value}'", sql)
        for source in application_events.SOURCES:
            self.assertIn(f"'{source}'", sql)
        # The cloud data sync truncates linkedin_jobs, which a foreign key from this table would stop.
        self.assertNotIn("REFERENCES", sql)

    def test_an_outcome_is_every_kind_but_the_acknowledgement(self):
        self.assertEqual([value for value, _ in applications.OUTCOMES], ["recruiter_call", "interview", "offer", "rejected"])
        self.assertEqual(applications.LABELS["recruiter_call"], "Recruiter reply")

    def test_a_job_timeline_lists_events_with_where_they_came_from(self):
        events = [("acknowledged", T0, "gmail", "example.com", "Thanks for applying <now>"),
                  ("recruiter_call", LATER, "manual", None, None)]
        page = applications.timeline(events)
        self.assertIn("<time>1 Dec</time><strong>Application received</strong><span>example.com · Thanks for applying &lt;now&gt;</span>", page)
        self.assertIn("<time>4 Dec</time><strong>Recruiter reply</strong><span>Recorded by hand</span>", page)
        self.assertEqual(applications.timeline([]), "")

    def test_the_applications_page_lists_the_latest_replies(self):
        row = (7, "Java Developer", "Acme & Co", "SEEK", T0, "recruiter_call", LATER, 80.0)
        events = [(7, "Java Developer", "Acme & Co", "recruiter_call", LATER, "gmail", "acme.example", "Your application")]
        page = applications.render([row], LATER, events)
        self.assertIn("Latest replies", page)
        self.assertIn('<td>4 Dec</td><td><a class="source-link" href="/captures/7">Java Developer</a></td><td>Acme &amp; Co</td>'
                      "<td>Recruiter reply</td><td>acme.example</td><td>Your application</td>", page)
        self.assertNotIn("Latest replies", applications.render([row], LATER))


if __name__ == "__main__":
    unittest.main()
