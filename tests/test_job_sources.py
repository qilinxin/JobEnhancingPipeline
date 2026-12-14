"""The source table lists every board the collectors read, with its language and hosts."""
import re
import unittest
from pathlib import Path

from collector import careers, linkedin_posts
from collector.community.collect import BOARDS as COMMUNITY_BOARDS, HOSTS as COMMUNITY_HOSTS
from collector.job_boards import HOSTS as BOARD_HOSTS
from storage.metadata import posting_fields
from datetime import datetime, timezone

from storage.migrate import MIGRATIONS
from web import sources
from web.library_view import SOURCE_GROUPS, admin_tabs, render_shell

SQL = Path(__file__).resolve().parents[1] / "storage" / "sql"


class JobSourceTests(unittest.TestCase):
    def seed(self):
        body = "".join((SQL / name).read_text(encoding="utf-8") for name in ("add_job_sources.sql", "add_company_careers_source.sql", "add_linkedin_posts_source.sql"))
        rows = re.findall(r"\('([^']+)', '(\w+)',\s*'\{([^}]*)\}', (\d+)[,)]", body)
        self.assertEqual(len({position for *_, position in rows}), len(rows))
        seed = {name: (language, set(filter(None, hosts.split(",")))) for name, language, hosts, _ in rows}
        # Hosts added to a source after it was first stored.
        later = (SQL / "add_career_site_hosts.sql").read_text(encoding="utf-8")
        name, = re.findall(r"WHERE name = '([^']+)';", later)
        seed[name][1].update(re.search(r"unnest\('\{([^}]*)\}'::text\[\]\)", later)[1].split(","))
        return seed

    def test_every_collector_host_belongs_to_a_source_in_its_language(self):
        seed = self.seed()
        self.assertEqual(set(seed), {"SEEK", "LinkedIn", "Indeed", *(board.LABEL for board in COMMUNITY_BOARDS.values())})
        self.assertEqual({language for language, _ in seed.values()}, set(SOURCE_GROUPS))
        for host, name in BOARD_HOSTS.items():
            self.assertEqual(seed[name][0], "english")
            self.assertIn(host, seed[name][1])
        languages = {board.LABEL: getattr(board, "LANGUAGE", "chinese") for board in COMMUNITY_BOARDS.values()}
        self.assertEqual(languages["Company careers"], "english")
        for host, name in COMMUNITY_HOSTS.items():
            self.assertEqual(seed[name][0], languages[name])
            self.assertIn(host, seed[name][1])
        self.assertIn("www.linkedin.com", seed["LinkedIn"][1])
        hosts = [host for _, listed in seed.values() for host in listed]
        self.assertEqual(len(hosts), len(set(hosts)))

    def test_the_migrations_are_registered_in_order(self):
        start = MIGRATIONS.index("add_job_sources.sql")
        self.assertEqual(MIGRATIONS[start:start + 6], (
            "add_job_sources.sql", "split_posting_headers.sql", "add_job_source_links.sql",
            "fix_job_source_lookup.sql", "add_company_careers_source.sql", "add_linkedin_posts_source.sql"))

    def test_every_source_links_to_a_page_on_its_own_board(self):
        links = dict(re.findall(r"WHEN '([^']+)' THEN '([^']+)'", (SQL / "add_job_source_links.sql").read_text(encoding="utf-8")))
        seed = self.seed()
        # Company careers spans several platforms; the Sources page links each company instead.
        # LinkedIn posts links a post search from its own migration.
        self.assertEqual(set(seed) - set(links), {careers.LABEL, linkedin_posts.LABEL})
        posts = (SQL / "add_linkedin_posts_source.sql").read_text(encoding="utf-8")
        self.assertIn("'https://www.linkedin.com/search/results/content/?", posts)
        # A post's stored address names its source the way the database function reads it.
        self.assertTrue(linkedin_posts.ADDRESS.startswith("urn:post:" + linkedin_posts.LABEL.lower().replace(" ", "-") + ":"))
        self.assertIn("lower(replace(name, ' ', '-'))", posts)
        for name, url in links.items():
            self.assertTrue(url.startswith("https://"))
            self.assertIn(url.split("/")[2], seed[name][1])

    def test_sources_page_links_each_board_and_is_kept_from_guests(self):
        page = sources.render([
            ("SEEK", "english", "https://www.seek.com.au/", 1056, datetime(2026, 12, 12, 3, tzinfo=timezone.utc)),
            ("Oursteps", "chinese", "https://www.oursteps.com.au/bbs/forum.php?mod=forumdisplay&fid=140", 0, None),
        ])
        self.assertIn('<a class="source-link" href="https://www.seek.com.au/" target="_blank" rel="noopener">SEEK ↗</a>', page)
        self.assertIn('href="https://www.oursteps.com.au/bbs/forum.php?mod=forumdisplay&amp;fid=140"', page)
        self.assertIn('<td class="number">1056</td><td>12 Dec 2026</td>', page)
        self.assertIn("<td>Chinese</td>", page)
        self.assertIn("Nothing stored yet", page)
        self.assertIn('href="/sources" class="filter-tab active"', admin_tabs("sources"))
        self.assertNotIn('href="/sources"', render_shell("Captured jobs", "", guest=True))

    def test_the_source_lookup_reads_the_address_it_is_given(self):
        # job_sources has a url column, so a bare "url" in the function body would mean that column.
        for name in ("fix_job_source_lookup.sql", "add_linkedin_posts_source.sql"):
            body = (SQL / name).read_text(encoding="utf-8").split("$$")[1]
            self.assertIn("substring($1 from '^https://", body)
            self.assertNotRegex(body, r"\burl\b")
        self.assertIn("UPDATE public.linkedin_jobs", (SQL / "fix_job_source_lookup.sql").read_text(encoding="utf-8"))

    def test_sources_page_lists_the_company_career_pages(self):
        companies = sources.company_pages({"companies": [{"name": "Acme & Co", "platform": "lever", "board": "acme"}]})
        self.assertEqual(companies, [("Acme & Co", "https://jobs.lever.co/acme")])
        page = sources.render([("Company careers", "english", None, 12, None)], companies)
        self.assertIn('<a class="source-link" href="#companies">Company careers</a>', page)
        self.assertIn('<td class="source-address">1 company page</td><td class="number">12</td>', page)
        self.assertIn('<h2 id="companies" class="section-title">Company career pages</h2>', page)
        self.assertIn('href="https://jobs.lever.co/acme" target="_blank" rel="noopener">Acme &amp; Co ↗</a>', page)
        self.assertNotIn('id="companies"', sources.render([("SEEK", "english", "https://www.seek.com.au/", 1, None)]))

    def test_a_posting_header_splits_into_company_and_location(self):
        short = {"title": "Engineer", "company": "Engineer \n\nAcme • Sydney, New South Wales, Australia (Hybrid)", "location": ""}
        self.assertEqual(posting_fields(short)[:2], ("Acme", "Sydney, New South Wales, Australia (Hybrid)"))
        long = {"title": "Engineer", "company": "Acme\nEngineer\nSydney, NSW · 2 hours ago · 5 applicants", "location": None}
        self.assertEqual(posting_fields(long), ("Acme", "Sydney, NSW", "2 hours ago"))
        clean = {"title": "Engineer", "company": "Acme", "location": "Sydney", "posted_label": "1 day ago"}
        self.assertEqual(posting_fields(clean), ("Acme", "Sydney", "1 day ago"))


if __name__ == "__main__":
    unittest.main()
