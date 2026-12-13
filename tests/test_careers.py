"""Company career pages: each platform's feed, the role filter and the record that is stored."""
import unittest
from datetime import datetime, timedelta, timezone

from collector import careers
from collector.community import collect
from collector.community.fetch import Blocked
from collector.community.screening import Rejected
from core.settings import SETTINGS

NOW = datetime(2026, 12, 14, tzinfo=timezone.utc)


class Feeds:
    """Stands in for the HTTP reader: answers each feed address with a prepared text."""

    def __init__(self, pages):
        self.pages = pages
        self.asked = []

    def get(self, url):
        self.asked.append(url)
        page = self.pages[url]
        if isinstance(page, Exception):
            raise page
        return page


class PlatformFeedTests(unittest.TestCase):
    def test_greenhouse_unescapes_the_description_and_links_the_hosted_posting(self):
        job, = careers.greenhouse("acme", {"jobs": [{
            "id": 81, "title": "Software Engineer", "location": {"name": "Melbourne"},
            "offices": [{"name": "Melbourne", "location": "31 Queen St, Melbourne"}],
            "first_published": "2026-12-01T02:31:29-05:00",
            "content": "&lt;p&gt;Build &amp;amp; run services.&lt;/p&gt;&lt;ul&gt;&lt;li&gt;Java&lt;/li&gt;&lt;/ul&gt;",
        }]})
        self.assertEqual(job["url"], "https://job-boards.greenhouse.io/acme/jobs/81")
        self.assertEqual(job["description"], "Build & run services.\nJava")
        self.assertEqual(job["posted"].date().isoformat(), "2026-12-01")
        self.assertEqual(careers.australian(*job["places"]), "Melbourne")

    def test_lever_joins_its_sections_and_reads_the_country_code(self):
        job, = careers.lever("acme", [{
            "id": "a3", "text": "Backend Engineer", "country": "AU", "createdAt": 1797206400000,
            "categories": {"location": "Remote", "commitment": "Full Time", "allLocations": ["Remote"]},
            "descriptionPlain": "About us", "lists": [{"text": "You bring", "content": "<li>Java</li><li>SQL</li>"}],
            "additionalPlain": "Benefits", "workplaceType": "hybrid", "hostedUrl": "https://jobs.lever.co/acme/a3",
        }])
        self.assertEqual(job["description"], "About us\n\nYou bring\nJava\nSQL\n\nBenefits")
        self.assertEqual(careers.australian(*job["places"]), "Remote, Australia")
        self.assertIn(("Workplace", "Hybrid"), job["details"])

    def test_ashby_prefers_the_postal_address_and_finds_a_secondary_australian_office(self):
        jobs = list(careers.ashby("acme", {"jobs": [
            {"id": "u1", "title": "Staff Engineer", "location": "SG - Singapore", "publishedAt": "2026-12-10T04:01:58.847+00:00",
             "address": {"postalAddress": {"addressLocality": "Singapore", "addressCountry": "Singapore"}},
             "secondaryLocations": [{"location": "AU - Sydney", "address": {"postalAddress": {
                 "addressLocality": "Sydney", "addressRegion": "New South Wales", "addressCountry": "Australia"}}}],
             "jobUrl": "https://jobs.ashbyhq.com/acme/u1", "descriptionPlain": "ABOUT\n\n\nThe role", "employmentType": "FullTime"},
            {"id": "u2", "title": "Hidden Engineer", "isListed": False, "location": "AU - Sydney"},
        ]}))
        self.assertEqual(len(jobs), 1)
        self.assertEqual(careers.australian(*jobs[0]["places"]), "Sydney, New South Wales, Australia")
        self.assertEqual(jobs[0]["description"], "ABOUT\n\nThe role")
        self.assertIn(("Employment type", "Full Time"), jobs[0]["details"])

    def test_workable_reads_each_listed_location(self):
        job, = careers.workable("acme", {"jobs": [{
            "title": "DevOps Engineer", "shortcode": "AB12", "published_on": "2026-12-03", "telecommuting": True,
            "locations": [{"country": "Japan", "city": "Tokyo"}, {"country": "Australia", "city": "Sydney", "region": "New South Wales"}],
            "description": "<p>Run the platform.</p>", "employment_type": "Full-time",
        }]})
        self.assertEqual(job["url"], "https://apply.workable.com/j/AB12")
        self.assertEqual(careers.australian(*job["places"]), "Sydney, New South Wales, Australia")


class RoleFilterTests(unittest.TestCase):
    def test_only_software_engineering_titles_count(self):
        for title in ("Senior Software Engineer", "Java Developer", "Staff Engineer, Payments", "Solutions Architect (Cloud)",
                      "Engineering Manager", "Full-Stack Developer", "SRE"):
            self.assertEqual(careers.is_engineering_role(title), title != "Solutions Architect (Cloud)", title)
        for title in ("Sales Engineer", "Account Executive", "Support Engineer", "Technical Recruiter, Engineering",
                      "Hardware Engineer", "Product Designer"):
            self.assertFalse(careers.is_engineering_role(title), title)

    def test_a_place_must_name_australia_or_one_of_its_cities(self):
        self.assertEqual(careers.australian("San Francisco", "Sydney, Australia"), "Sydney, Australia")
        self.assertEqual(careers.australian("AU - Melbourne"), "AU - Melbourne")
        self.assertEqual(careers.australian("Remote (ANZ)"), "Remote (ANZ)")
        for place in ("Victoria, BC", "Act Now Office", "Austin, TX", None, ""):
            self.assertIsNone(careers.australian(place), place)

    def test_roles_keeps_recent_australian_engineering_roles(self):
        jobs = [
            {"url": "u1", "title": " Software Engineer ", "places": ["Sydney"], "posted": NOW - timedelta(days=3)},
            {"url": "u2", "title": "Software Engineer", "places": ["London"], "posted": NOW},
            {"url": "u3", "title": "Account Executive", "places": ["Sydney"], "posted": NOW},
            {"url": "u4", "title": "Data Engineer", "places": ["Melbourne"], "posted": NOW - timedelta(days=45)},
            {"url": "u5", "title": "Platform Engineer", "places": ["Brisbane"], "posted": None},
        ]
        kept, counts = careers.roles("Acme", jobs, now=NOW, max_age_days=30)
        self.assertEqual([job["url"] for job in kept], ["u1", "u5"])
        self.assertEqual(counts, {"open": 5, "australia": 4, "engineering": 3})
        self.assertEqual((kept[0]["title"], kept[0]["company"], kept[0]["location"]), ("Software Engineer", "Acme", "Sydney"))


class CareersBoardTests(unittest.TestCase):
    OPTIONS = {"max_age_days": 3650, "companies": [
        {"name": "Acme", "platform": "lever", "board": "acme"},
        {"name": "Blocked Co", "platform": "greenhouse", "board": "blocked"},
    ]}

    def test_listing_reads_each_company_and_a_refused_feed_does_not_stop_the_rest(self):
        reader = Feeds({
            "https://api.lever.co/v0/postings/acme?mode=json":
                '[{"id": "a3", "text": "Backend Engineer", "country": "AU", "createdAt": 1797206400000,'
                ' "categories": {"location": "Sydney"}, "descriptionPlain": "Build services.",'
                ' "hostedUrl": "https://jobs.lever.co/acme/a3"}]',
            "https://boards-api.greenhouse.io/v1/boards/blocked/jobs?content=true": Blocked("HTTP 403"),
        })
        candidates = list(careers.listing(reader, self.OPTIONS))
        self.assertEqual(len(reader.asked), 2)
        self.assertEqual([candidate["url"] for candidate in candidates], ["https://jobs.lever.co/acme/a3"])
        record = careers.read(reader, candidates[0])
        self.assertEqual(len(reader.asked), 2)  # The feed held the description.
        self.assertEqual(record["canonical_url"], "https://jobs.lever.co/acme/a3")
        self.assertEqual((record["title"], record["company"], record["location"]),
                         ("Backend Engineer", "Acme", "Sydney, Australia"))
        self.assertEqual(record["description"], "Build services.")
        self.assertTrue(record["posted_label"].startswith("Posted 20"))
        self.assertTrue(datetime.fromisoformat(record["captured_at"]).utcoffset() is not None)

    def test_a_role_without_a_description_is_left_out(self):
        with self.assertRaises(Rejected):
            careers.record_from({"url": "u", "title": "Engineer", "company": "Acme", "location": "Sydney"}, "  ")

    def test_an_unknown_platform_in_the_settings_is_an_error(self):
        with self.assertRaisesRegex(ValueError, "Unusable"):
            list(careers.companies({"companies": [{"name": "Acme", "platform": "smartrecruiters", "board": "Acme"}]}))

    def test_the_board_is_registered_with_its_own_settings_table(self):
        self.assertIs(collect.BOARDS["careers"], careers)
        self.assertEqual(collect.LABELS["careers"], "Company careers")
        options = collect.board_options("careers", {"community": {"delay_seconds": 3}, "careers": {"max_age_days": 9}})
        self.assertEqual(options, {"delay_seconds": 3, "max_age_days": 9})
        for host in careers.HOSTS:
            self.assertEqual(collect.HOSTS[host], "Company careers")

    def test_every_configured_company_names_a_known_platform_and_a_career_page(self):
        configured = list(careers.companies(SETTINGS["careers"]))
        self.assertGreater(len(configured), 5)
        self.assertEqual(len({name for name, _, _ in configured}), len(configured))
        self.assertEqual(len({(platform, board) for _, platform, board in configured}), len(configured))
        for _, platform, board in configured:
            self.assertTrue(careers.career_page(platform, board).startswith("https://"))


if __name__ == "__main__":
    unittest.main()
