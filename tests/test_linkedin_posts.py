"""LinkedIn hiring posts: which posts are captured, the role they name and the stored record."""
import unittest

from collector import linkedin, linkedin_posts as posts
from collector.community import collect

MANAGER = {
    "author": "Dana Reid", "author_url": "https://www.linkedin.com/in/dana-reid-1a2b/",
    "card": "Feed post\n\nDana Reid\n\n \n • 3rd+\n\nSenior Engineering Manager at Acme Cloud\n\n5h • \n\nFollow\n\nWe’re hiring",
    "text": "🎉 We’re hiring two Sydney-based roles into our Platform team:\n\n1. Senior Software Engineer https://lnkd.in/gAAA\n\n"
            "2. Software Engineer: https://lnkd.in/gBBB\n\nMessage me if you would like to know more about the team.\n… more",
}
REPOST = ("#hiring Senior Java Developer\n\nApply here: https://lnkd.in/{link}\n\nBusiness Co in Newcastle, Australia is seeking "
          "a developer to design, develop and maintain software applications for its clients.")


class PostScreeningTests(unittest.TestCase):
    def reason(self, text, **post):
        return posts.candidate_from({"text": text, **post})[1]

    def test_a_managers_hiring_post_becomes_a_candidate(self):
        candidate, reason = posts.candidate_from(MANAGER)
        self.assertIsNone(reason)
        self.assertEqual(candidate["title"], "Senior Software Engineer")
        self.assertTrue(candidate["url"].startswith("urn:post:linkedin-posts:"))
        self.assertFalse(candidate["text"].endswith("more"))

    def test_posts_that_are_not_australian_engineering_job_ads_are_left_out(self):
        filler = " We build payments software for banks across the region and care about quality."
        self.assertEqual(self.reason("#hiring Java Developer in London." + filler), "no Australian location")
        self.assertEqual(self.reason("I am actively looking for a new role as a Java Developer in Sydney." + filler), "job seeker's post")
        self.assertEqual(self.reason("Great meetup in Sydney last night about Java virtual threads." + filler), "not a hiring post")
        self.assertEqual(self.reason("We're hiring an Account Executive in Sydney, Australia." + filler), "no engineering role named")
        self.assertEqual(self.reason("#hiring Java Developer, Sydney"), "too short to describe a role")
        self.assertEqual(self.reason("#hiring Java Developer in Sydney." + filler, author="Freelanly"), None)
        self.assertEqual(posts.candidate_from({"text": "#hiring Java Developer in Sydney." + filler, "author": "Freelanly"},
                                              blocked_authors=["freelanly"])[1], "author on the blocked list")

    def test_a_digest_of_many_roles_is_left_out(self):
        digest = "Jobs this week, apply now 👇\n" + "\n".join(
            f"{number:02d}. Company {number}\n💼 Software Engineer\n📍 Sydney, Australia" for number in range(1, 8))
        self.assertEqual(self.reason(digest), "digest of many roles")
        links = "We are hiring!\n" + "\n".join(
            f"DevOps Engineer @Acme @Sydney – Apply: https://lnkd.in/x{number}" for number in range(5))
        self.assertEqual(self.reason(links + "\nAll roles are in Australia and Poland this week."), "digest of many roles")

    def test_the_same_advertisement_reposted_with_another_link_is_one_post(self):
        first = posts.candidate_from({"text": REPOST.format(link="gAAA"), "author": "Sydney jobs"})[0]
        second = posts.candidate_from({"text": REPOST.format(link="gZZZ") + "\n… more", "author": "Newcastle jobs"})[0]
        self.assertEqual(first["url"], second["url"])
        self.assertNotEqual(first["url"], posts.post_address(REPOST.format(link="gAAA").replace("Java", "Python")))

    def test_role_named_reads_the_lead_or_the_first_engineering_line(self):
        for text, title in (
            ("#hiring Senior Software Engineer - Java/Python/C++\nApply here: https://lnkd.in/x", "Senior Software Engineer"),
            ("🚀 WE’RE HIRING | Senior Reliability / SRE Engineer\n📍 Location: Sydney", "Senior Reliability / SRE Engineer"),
            ("We're hiring: Senior Data Engineer\nLocation: Sydney, NSW", "Senior Data Engineer"),
            ("Greetings from Resource Corner\nRole: Mobile Automation Senior Software Engineer (SSE)\nLocation: Sydney", "Mobile Automation Senior Software Engineer"),
            ("Our team is growing.\nBackend Engineer (Java) | Melbourne | Hybrid", "Backend Engineer (Java)"),
        ):
            self.assertEqual(posts.role_named(text), title, text)
        self.assertIsNone(posts.role_named("We're hiring a Head of Sales in Sydney"))


class PostRecordTests(unittest.TestCase):
    def test_record_names_the_author_and_how_to_find_the_post(self):
        record = posts.record_from(posts.candidate_from(MANAGER)[0])
        self.assertEqual((record["title"], record["company"], record["location"]), ("Senior Software Engineer", "Acme Cloud", "Sydney, NSW"))
        self.assertEqual(record["posted_label"], "5 hours ago")
        self.assertIn("Posted by: Dana Reid (Senior Engineering Manager at Acme Cloud)", record["description"])
        self.assertIn("Author's page: https://www.linkedin.com/in/dana-reid-1a2b/", record["description"])
        self.assertIn("Find the post: https://www.linkedin.com/search/results/content/?keywords=%22We", record["description"])
        self.assertEqual(record["canonical_url"], posts.post_address(MANAGER["text"].replace("\n… more", "")))
        self.assertTrue(posts.find_link(record["description"]).startswith(posts.SEARCH + "?keywords=%22We"))
        self.assertIsNone(posts.find_link("Find the post: https://example.org/elsewhere"))
        self.assertIsNone(posts.find_link(None))

    def test_the_search_for_a_post_quotes_words_that_stand_together_in_it(self):
        text = REPOST.format(link="gAAA")
        # A hashtag, a hyphen, a slash, a link, a comma and a line break each end a run of words.
        self.assertEqual(list(posts.phrases("#hiring Senior Engineer - Java/Python\nApply here: https://lnkd.in/x now, please")),
                         [["Senior", "Engineer"], ["Apply", "here"], ["now"], ["please"]])
        self.assertEqual(posts.find_address(text), posts.SEARCH + "?keywords=%22Australia+is+seeking+a+developer+to+design%22")
        # With no run of five words the longest one is searched; a post without a plain word has no search.
        self.assertEqual(posts.find_address("🚀 WE’RE HIRING | Senior QA Engineer (SSE)\n📍 Sydney"), posts.SEARCH + "?keywords=%22Senior+QA+Engineer%22")
        self.assertIsNone(posts.find_address("🚀 | 📍"))

    def test_a_stored_post_gets_the_current_search_its_own_links_and_its_author(self):
        stored = (REPOST.format(link="gAAA") + " More at https://example.org/jobs/1. (http://plain.example/x)\n\nListing details\n"
                  "Posted by: Newcastle jobs\nAuthor's page: https://www.linkedin.com/showcase/newcastle-jobs/\n"
                  "Find the post: " + posts.SEARCH + "?keywords=%22%23hiring+Senior+Java+Developer+Apply+here%3A+Business%22\n"
                  "How to apply: Follow the link in the post.")
        self.assertEqual(posts.find_link(stored), posts.SEARCH + "?keywords=%22Australia+is+seeking+a+developer+to+design%22")
        # Links in the listing details are not the post's own; a link that is not https is left out.
        self.assertEqual(posts.post_links(stored), ["https://lnkd.in/gAAA", "https://example.org/jobs/1"])
        self.assertEqual(posts.author_page(stored), "https://www.linkedin.com/showcase/newcastle-jobs/")
        self.assertIsNone(posts.author_page("Author's page: https://example.org/someone"))
        self.assertEqual(posts.post_links(None), [])

    def test_a_reposting_page_is_not_the_employer(self):
        self.assertIsNone(posts.employer("Sydney jobs, New South Wales", "https://www.linkedin.com/showcase/sydney-jobs/", None))
        self.assertIsNone(posts.employer("Tech Careers AU", "https://www.linkedin.com/company/tech-careers/", None))
        self.assertEqual(posts.employer("Acme Cloud", "https://www.linkedin.com/company/acme-cloud/", None), "Acme Cloud")
        self.assertEqual(posts.employer("Lee", "https://www.linkedin.com/in/lee/", "Principal Architect @ Cognizant | Multi-Cloud"), "Cognizant")
        self.assertIsNone(posts.employer("Lee", "https://www.linkedin.com/in/lee/", "Technical Recruiter | Global Hiring"))

    def test_headline_and_age_come_from_the_top_of_the_card(self):
        self.assertEqual(posts.headline_and_age("Feed post\nSydney jobs\n22h • \nFollow\n#hiring", "Sydney jobs"), (None, "22 hours ago"))
        self.assertEqual(posts.headline_and_age("Feed post\nLee\n • 3rd+\nDelivery Manager\n1d • Edited • \nFollow", "Lee"),
                         ("Delivery Manager", "1 day ago"))
        self.assertEqual(posts.location_in("Based in Parramatta or remote"), "Sydney, NSW")
        self.assertEqual(posts.location_in("Anywhere in Australia"), "Australia")

    def test_the_board_reads_through_the_browser_and_has_its_own_settings(self):
        self.assertIs(collect.BOARDS["linkedinposts"], posts)
        self.assertTrue(posts.USES_BROWSER)
        self.assertTrue(callable(posts.Reader))
        options = collect.board_options("linkedinposts")
        self.assertTrue(options["queries"])
        self.assertEqual(options["max_age_days"], 7)
        self.assertEqual([posts.window(days) for days in (1, 2, 7, 8, 30)],
                         ["past-24h", "past-week", "past-week", "past-month", "past-month"])

    def test_the_board_is_read_in_full_collections_only_and_knows_the_pause_notice(self):
        from workflow import daily_pipeline
        self.assertIn("linkedinposts", daily_pipeline.FULL_SOURCES)
        self.assertNotIn("linkedinposts", daily_pipeline.DEFAULT_SOURCES)
        self.assertGreaterEqual(posts.Reader(page=None, delay=4.0).delay, 20.0)
        self.assertTrue(linkedin.SEARCH_PAUSED.search("Our systems have detected unusual search traffic coming from your account"))
        self.assertTrue(linkedin.SEARCH_PAUSED.search("search activity on your account has been paused. Try again later."))

    def test_listing_keeps_one_candidate_per_post_across_queries(self):
        asked = []

        class Searches:
            def search(self, query, **how):
                asked.append((query, how))
                return [MANAGER, {"text": "Lovely day in Sydney for a walk by the harbour with the whole engineering team, thanks all!"}]

        found = list(posts.listing(Searches(), {"queries": ["a", "b"], "max_age_days": 7, "scrolls": 2}))
        self.assertEqual(asked, [("a", {"posted": "past-week", "scrolls": 2}), ("b", {"posted": "past-week", "scrolls": 2})])
        self.assertEqual(len(found), 2)
        self.assertEqual(len({candidate["url"] for candidate in found}), 1)


if __name__ == "__main__":
    unittest.main()
