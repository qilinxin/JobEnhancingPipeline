"""The source table lists every board the collectors read, with its language and hosts."""
import re
import unittest
from pathlib import Path

from collector.community.collect import HOSTS as COMMUNITY_HOSTS
from collector.job_boards import HOSTS as BOARD_HOSTS
from storage.metadata import posting_fields
from storage.migrate import MIGRATIONS
from web.library_view import SOURCE_GROUPS

SQL = Path(__file__).resolve().parents[1] / "storage" / "sql"


class JobSourceTests(unittest.TestCase):
    def seed(self):
        body = (SQL / "add_job_sources.sql").read_text(encoding="utf-8")
        rows = re.findall(r"\('([^']+)', '(\w+)', '\{([^}]*)\}', (\d+)\)", body)
        return {name: (language, set(hosts.split(","))) for name, language, hosts, _ in rows}

    def test_every_collector_host_belongs_to_a_source_in_its_language(self):
        seed = self.seed()
        self.assertEqual(set(seed), {"SEEK", "LinkedIn", "Indeed", *COMMUNITY_HOSTS.values()})
        self.assertEqual({language for language, _ in seed.values()}, set(SOURCE_GROUPS))
        for host, name in BOARD_HOSTS.items():
            self.assertEqual(seed[name][0], "english")
            self.assertIn(host, seed[name][1])
        for host, name in COMMUNITY_HOSTS.items():
            self.assertEqual(seed[name][0], "chinese")
            self.assertIn(host, seed[name][1])
        self.assertIn("www.linkedin.com", seed["LinkedIn"][1])
        hosts = [host for _, listed in seed.values() for host in listed]
        self.assertEqual(len(hosts), len(set(hosts)))

    def test_the_migrations_are_registered_in_order(self):
        self.assertEqual(MIGRATIONS[-2:], ("add_job_sources.sql", "split_posting_headers.sql"))

    def test_a_posting_header_splits_into_company_and_location(self):
        short = {"title": "Engineer", "company": "Engineer \n\nAcme • Sydney, New South Wales, Australia (Hybrid)", "location": ""}
        self.assertEqual(posting_fields(short)[:2], ("Acme", "Sydney, New South Wales, Australia (Hybrid)"))
        long = {"title": "Engineer", "company": "Acme\nEngineer\nSydney, NSW · 2 hours ago · 5 applicants", "location": None}
        self.assertEqual(posting_fields(long), ("Acme", "Sydney, NSW", "2 hours ago"))
        clean = {"title": "Engineer", "company": "Acme", "location": "Sydney", "posted_label": "1 day ago"}
        self.assertEqual(posting_fields(clean), ("Acme", "Sydney", "1 day ago"))


if __name__ == "__main__":
    unittest.main()
