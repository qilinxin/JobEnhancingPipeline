"""Visitor statistics keep addresses out of storage and escape recorded values."""
from datetime import date, datetime
import unittest
from unittest.mock import MagicMock

from web import visits
from web.library_view import render_shell


class VisitTests(unittest.TestCase):
    def test_forwarded_address_is_preferred(self):
        self.assertEqual(visits.client_address({"X-Forwarded-For": "203.0.113.7, 10.0.0.1"}, "10.0.0.9"), "203.0.113.7")
        self.assertEqual(visits.client_address({}, "127.0.0.1"), "127.0.0.1")

    def test_visitor_key_is_a_daily_pseudonym(self):
        first = visits.visitor_key(date(2026, 11, 29), "203.0.113.7", "Browser")
        self.assertEqual(first, visits.visitor_key(date(2026, 11, 29), "203.0.113.7", "Browser"))
        self.assertNotEqual(first, visits.visitor_key(date(2026, 11, 30), "203.0.113.7", "Browser"))
        self.assertNotEqual(first, visits.visitor_key(date(2026, 11, 29), "203.0.113.8", "Browser"))
        self.assertNotIn("203.0.113.7", first)
        self.assertEqual(len(first), 16)

    def test_only_external_referrer_hosts_are_kept(self):
        own = {"jobs.example.test"}
        self.assertEqual(visits.referrer_host("https://www.linkedin.com/feed/?x=1", own), "www.linkedin.com")
        self.assertIsNone(visits.referrer_host("https://jobs.example.test/login", own))
        self.assertIsNone(visits.referrer_host("", own))
        self.assertIsNone(visits.referrer_host("http://[broken", own))

    def test_record_stores_no_address_and_referrer_only_on_landing(self):
        headers = {"X-Forwarded-For": "203.0.113.7", "User-Agent": "Browser", "Referer": "https://www.linkedin.com/feed/"}
        conn = MagicMock()
        visits.record(conn, "landing", "/login", headers, "10.0.0.9", date(2026, 11, 29), {"jobs.example.test"})
        values = conn.execute.call_args.args[1]
        self.assertEqual(values[0:2], ("landing", "/login"))
        self.assertEqual(values[3], "www.linkedin.com")
        self.assertNotIn("203.0.113.7", " ".join(str(value) for value in values))
        conn = MagicMock()
        visits.record(conn, "page", "/sample", headers, "10.0.0.9", date(2026, 11, 29))
        self.assertIsNone(conn.execute.call_args.args[1][3])
        self.assertEqual(conn.execute.call_count, 1)
        with self.assertRaises(ValueError):
            visits.record(MagicMock(), "unknown", "/", headers, "10.0.0.9", date(2026, 11, 29))

    def test_guest_session_prunes_old_records(self):
        conn = MagicMock()
        visits.record(conn, "guest_session", "/guest", {"User-Agent": "Browser"}, "10.0.0.9", date(2026, 11, 29))
        self.assertEqual(conn.execute.call_count, 2)
        self.assertIn("DELETE FROM public.web_visits", conn.execute.call_args.args[0])

    def test_page_escapes_recorded_values(self):
        totals = {"visitors": 2, "landings": 3, "guest_sessions": 1, "pages": 4, "downloads": 1}
        data = {
            "totals": {7: totals, 30: totals},
            "daily": [{"day": date(2026, 11, 29), **totals}],
            "pages": [{"path": "/sample/<script>", "views": 4, "visitors": 2}],
            "referrers": [],
            "recent": [{"seen": datetime(2026, 11, 29, 12, 0), "event": "page", "path": "/sample",
                        "visitor": "0123456789abcdef", "referrer": None,
                        "user_agent": "<img src=x>", "automated": False}],
        }
        html = visits.render(data)
        self.assertNotIn("<script>", html)
        self.assertNotIn("<img", html)
        self.assertIn("/sample/&lt;script&gt;", html)
        self.assertIn("01234567", html)
        self.assertNotIn("0123456789abcdef", html)
        self.assertIn("No external referrer", html)

    def test_visitors_link_is_hidden_from_guests(self):
        self.assertIn('href="/visitors"', render_shell("Captured jobs", ""))
        self.assertNotIn("/visitors", render_shell("Captured jobs", "", guest=True))


if __name__ == "__main__":
    unittest.main()
