"""Run health: which sentences the recent runs produce."""
import unittest

from storage.run_health import problems


def run(results, stages=None, error=None):
    return {"id": 1, "status": "partial", "stages": stages or {}, "source_results": results, "error_message": error}


OK = {"status": "succeeded", "saved": 3}
EMPTY = {"status": "succeeded", "saved": 0}
FAILED = {"status": "failed", "error": "Expected one search tab, found 0."}


class RunHealthTests(unittest.TestCase):
    def test_a_healthy_history_reports_nothing(self):
        self.assertEqual(problems([run({"seek": OK, "linkedin": EMPTY}), run({"seek": EMPTY, "linkedin": OK})]), [])
        self.assertEqual(problems([]), [])

    def test_a_failing_source_is_reported_with_how_long_and_why(self):
        runs = [run({"linkedin": FAILED, "seek": OK}), run({"seek": OK}), run({"linkedin": FAILED}), run({"linkedin": OK})]
        self.assertEqual(problems(runs, {"linkedin": "LinkedIn"}),
                         ["LinkedIn failed in its last 2 runs: Expected one search tab, found 0."])
        self.assertEqual(problems([run({"indeed": {"status": "failed"}})]), ["indeed failed in its latest run."])

    def test_a_source_that_recovered_is_no_longer_reported(self):
        self.assertEqual(problems([run({"linkedin": OK}), run({"linkedin": FAILED}), run({"linkedin": FAILED})]), [])

    def test_a_source_that_went_quiet_is_reported_only_if_it_stored_jobs_before(self):
        quiet = [run({"seek": EMPTY, "oursteps": EMPTY})] * 6 + [run({"seek": OK, "oursteps": EMPTY})]
        self.assertEqual(problems(quiet, {"seek": "SEEK"}), ["SEEK stored no job in its last 6 runs."])
        self.assertEqual(problems(quiet[1:], {"seek": "SEEK"}), [])  # Five quiet runs are still normal.
        skipped = [run({"oursteps": {"status": "skipped"}})] * 8 + [run({"oursteps": OK})]
        self.assertEqual(problems(skipped), [])

    def test_stage_problems_and_a_stopped_run_come_first(self):
        latest = run({"seek": OK}, {"collection": "problem", "scoring": "problem", "documents": "problem"}, "Database unavailable\ntrace")
        self.assertEqual(problems([latest]), [
            "The latest run stopped: Database unavailable",
            "Scoring had a problem in the latest run, so some jobs are waiting for it.",
            "Document preparation had a problem in the latest run, so some jobs are waiting for it.",
        ])


    def test_a_notification_names_only_what_the_run_before_did_not_have(self):
        from storage.run_health import new_problems
        indeed = {"status": "failed", "error": "HTTP 403"}
        runs = [run({"indeed": indeed, "linkedin": FAILED}), run({"indeed": indeed, "linkedin": OK}), run({"indeed": indeed})]
        self.assertEqual(new_problems(runs), ["linkedin failed in its latest run: Expected one search tab, found 0."])
        self.assertEqual(new_problems(runs[1:]), [])
        self.assertEqual(len(problems(runs)), 2)


class RunHealthWiringTests(unittest.TestCase):
    def test_the_library_shows_notices_to_the_owner(self):
        from datetime import date
        from web.library_view import render_library
        page = render_library([], [], date(2026, 12, 14), notices=["Indeed failed in its last 3 runs: HTTP <403>"])
        self.assertIn('<div class="health-notice" role="status"><strong>Needs attention</strong>', page)
        self.assertIn("<li>Indeed failed in its last 3 runs: HTTP &lt;403&gt;</li>", page)
        self.assertNotIn("health-notice", render_library([], [], date(2026, 12, 14)))

    def test_a_tab_on_a_browser_error_page_is_reloaded(self):
        from workflow import daily_pipeline

        class Page:
            def __init__(self, url):
                self.url, self.reloads = url, 0

            def reload(self, **_):
                self.reloads += 1

        class Context:
            pages = [Page("chrome-error://chromewebdata/"), Page("https://www.seek.com.au/java-jobs")]

        class Browser:
            contexts = [Context()]

        self.assertEqual(daily_pipeline.reload_error_tabs(Browser()), 1)
        self.assertEqual([page.reloads for page in Context.pages], [1, 0])

    def test_notifications_can_be_switched_off_and_need_something_to_say(self):
        from workflow import daily_pipeline
        self.assertFalse(daily_pipeline.notify([]))
        self.assertFalse(daily_pipeline.notify(["Indeed failed."], {"workflow": {"notify_problems": False}}))


if __name__ == "__main__":
    unittest.main()
