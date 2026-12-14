"""Company career pages: each platform's feed, the role filter and the record that is stored."""
import json
import unittest
from datetime import datetime, timedelta, timezone

from collector import careers
from collector.community import collect
from collector.community.fetch import Blocked
from collector.community.screening import Rejected
from core.settings import SETTINGS
from storage.migrate import MIGRATIONS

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

    def post_json(self, url, payload, headers=None):
        self.sent = getattr(self, "sent", []) + [(payload, headers)]
        return self.get(url)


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


def avature_card(job_id, title, offices, posted, category="Technology - Engineering"):
    return f"""<article class="article article--result clearfix ">
      <h3 class="title"><a class="link" href="https://careers.example.com/en_US/careers/JobDetail?jobId={job_id}">
        {title} </a></h3>
      <div class="article__details__data"><p class="icon">ID</p><p> {job_id} </p></div>
      <div class="article__details__data"><img class="icon" src="x.svg" alt="Office Location:" /><p> {offices} </p></div>
      <div class="article__details__data"><img class="icon" src="x.svg" alt="Posted Date:" /><p> {posted} </p></div>
      <div class="article__details__data"><img class="icon" src="x.svg" alt="Job Category:" /><p> {category} </p></div>
    </article>"""


AVATURE_ROLE_PAGE = """<article class="article article__content__fields"><section>
  <article class="article article--details js_collapsible"><div class="article__content__view">
    <div class="article__content__view__field field--location regular-field-label--hidden">
      <div class="article__content__view__field__label"> Additional office locations </div>
      <div class="article__content__view__field__value"> Sydney </div></div>
    <div class="article__content__view__field field--employmentterm regular-field-label--hidden">
      <div class="article__content__view__field__value"> Permanent - Full time, Junior </div></div>
  </div></article></section></article>
<article class="article article--actions"><a>Apply now</a></article>
<article class="article article--details  js_collapsible"><div class="article__content__view">
  <div class="article__content__view__field "><div class="article__content__view__field__value"><p>Our team builds identity services.</p></div></div>
</div></article>
<article class="article article--details js_collapsible--open js_collapsible"><h3>What you offer</h3>
  <p>Press space or enter keys to toggle section visibility</p>
  <div class="article__content__view"><div class="article__content__view__field ">
    <div class="article__content__view__field__value"><ul><li>Java or Go</li><li>React</li></ul></div></div></div>
</article>"""


class AvatureSiteTests(unittest.TestCase):
    BOARD = "careers.example.com/en_US/careers"

    def page(self, offset):
        return f"https://{self.BOARD}/SearchJobs/?jobRecordsPerPage=9&jobOffset={offset}"

    def test_a_card_gives_the_title_offices_date_and_a_stable_address(self):
        job, = careers.avature_cards(self.BOARD, avature_card(24939, "Full Stack Developer &amp; Tester", "Melbourne Office, Sydney Office", "04 Dec 2026"))
        self.assertEqual(job["url"], "https://careers.example.com/en_US/careers/JobDetail?jobId=24939")
        self.assertEqual(job["title"], "Full Stack Developer & Tester")
        self.assertEqual(job["places"], ["Melbourne Office", "Sydney Office"])
        self.assertEqual(job["posted"].date().isoformat(), "2026-12-04")
        self.assertIsNone(job["description"])
        self.assertEqual(careers.australian(*job["places"]), "Melbourne Office")

    def test_the_list_is_read_until_a_page_is_all_older_than_the_cutoff(self):
        reader = Feeds({
            self.page(0): avature_card(1, "Engineer", "Sydney Office", "13 Dec 2026") + avature_card(2, "Analyst", "New York Office", "01 Nov 2026"),
            self.page(9): avature_card(3, "Developer", "Sydney Office", "01 Nov 2026") + avature_card(4, "Analyst", "Manila Office", "30 Oct 2026"),
            self.page(18): avature_card(5, "Engineer", "Sydney Office", "01 Oct 2026"),
        })
        jobs = list(careers.avature(reader, self.BOARD, NOW - timedelta(days=30)))
        self.assertEqual([job["url"][-1] for job in jobs], ["1", "2", "3", "4"])
        self.assertEqual(reader.asked, [self.page(0), self.page(9)])

    def test_the_list_ends_at_an_empty_page_or_one_that_repeats(self):
        first = avature_card(1, "Engineer", "Sydney Office", "13 Dec 2026")
        reader = Feeds({self.page(0): first, self.page(9): first})
        self.assertEqual(len(list(careers.avature(reader, self.BOARD, NOW - timedelta(days=30)))), 1)
        self.assertEqual(len(reader.asked), 2)

    def test_a_role_page_gives_the_description_without_the_field_block_or_the_toggle_note(self):
        description, details = careers.avature_posting(AVATURE_ROLE_PAGE)
        self.assertEqual(description, "Our team builds identity services.\n\nWhat you offer\nJava or Go\nReact")
        self.assertEqual(details, (("Employment type", "Permanent - Full time, Junior"),))

    def test_only_a_new_australian_engineering_role_has_its_page_opened(self):
        role = "https://careers.example.com/en_US/careers/JobDetail?jobId=1"
        reader = Feeds({
            self.page(0): avature_card(1, "Full Stack Developer", "Sydney Office", "13 Dec 2026")
                          + avature_card(2, "Compliance Manager", "Sydney Office", "13 Dec 2026")
                          + avature_card(3, "Software Engineer", "Gurugram Office", "13 Dec 2026"),
            self.page(9): "",
            role: AVATURE_ROLE_PAGE,
        })
        options = {"max_age_days": 3650, "companies": [{"name": "Example Group", "platform": "avature", "board": self.BOARD}]}
        candidates = list(careers.listing(reader, options))
        self.assertEqual([candidate["url"] for candidate in candidates], [role])
        self.assertNotIn(role, reader.asked)
        record = careers.read(reader, candidates[0])
        self.assertEqual(reader.asked[-1], role)
        self.assertEqual((record["title"], record["company"], record["location"]), ("Full Stack Developer", "Example Group", "Sydney Office"))
        self.assertIn("Our team builds identity services.", record["description"])
        self.assertIn("Employment type: Permanent - Full time, Junior", record["description"])
        self.assertEqual(record["posted_label"], "Posted 2026-12-13")

    def test_a_page_that_fails_part_of_the_way_keeps_the_roles_already_read(self):
        reader = Feeds({self.page(0): avature_card(1, "Engineer", "Sydney Office", "13 Dec 2026"), self.page(9): Blocked("HTTP 403")})
        options = {"max_age_days": 3650, "companies": [{"name": "Example Group", "platform": "avature", "board": self.BOARD}]}
        self.assertEqual(len(list(careers.listing(reader, options))), 1)


class TikTokSiteTests(unittest.TestCase):
    ADDRESS = "https://api.lifeattiktok.com/api/v1/public/supplier/search/job/posts?keyword=&limit=100&offset=0"

    @staticmethod
    def answer(*jobs):
        sydney = {"en_name": "Sydney", "parent": {"en_name": "New South Wales", "parent": {"en_name": "Australia", "parent": None}}}
        return json.dumps({"code": 0, "data": {"count": len(jobs), "job_post_list": [
            {"id": job_id, "title": title, "description": "About the team", "requirement": "Java", "city_info": sydney,
             "recruit_type": {"en_name": "Regular"}, "job_category": {"en_name": "Backend"}} for job_id, title in jobs]}})

    def test_the_search_is_asked_for_one_city_and_gives_complete_roles(self):
        reader = Feeds({self.ADDRESS: self.answer(("71", "Backend Software Engineer"), ("72", "Account Manager"))})
        options = {"companies": [{"name": "TikTok", "platform": "tiktok", "board": "CT_244"}]}
        candidates = list(careers.listing(reader, options))
        payload, headers = reader.sent[0]
        self.assertEqual((payload["location_code_list"], payload["limit"], payload["offset"]), (["CT_244"], 100, 0))
        self.assertEqual(headers["website-path"], "tiktok")
        self.assertEqual([candidate["url"] for candidate in candidates], ["https://lifeattiktok.com/position/71/detail"])
        record = careers.read(reader, candidates[0])
        self.assertEqual(len(reader.asked), 1)  # The answer held the description.
        self.assertEqual((record["company"], record["location"]), ("TikTok", "Sydney, New South Wales, Australia"))
        self.assertTrue(record["description"].startswith("About the team\n\nJava"))
        self.assertIn("Employment type: Regular", record["description"])
        self.assertIsNone(record["posted_label"])

    def test_an_answer_that_reports_an_error_skips_the_company(self):
        reader = Feeds({self.ADDRESS: json.dumps({"code": 10001, "message": "bad request", "data": None})})
        options = {"companies": [{"name": "TikTok", "platform": "tiktok", "board": "CT_244"}]}
        self.assertEqual(list(careers.listing(reader, options)), [])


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
        self.assertIn("recruitment.macquarie.com", careers.HOSTS)  # An Avature site's host comes from the settings.
        self.assertIn("add_career_site_hosts.sql", MIGRATIONS)

    def test_every_configured_company_names_a_known_platform_and_a_career_page(self):
        configured = list(careers.companies(SETTINGS["careers"]))
        self.assertGreater(len(configured), 5)
        self.assertEqual(len({name for name, _, _ in configured}), len(configured))
        self.assertEqual(len({(platform, board) for _, platform, board in configured}), len(configured))
        for _, platform, board in configured:
            self.assertTrue(careers.career_page(platform, board).startswith("https://"))


if __name__ == "__main__":
    unittest.main()
