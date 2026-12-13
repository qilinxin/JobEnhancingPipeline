"""The pipeline run pages escape recorded text and stay out of the guest view."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import unittest
from unittest.mock import patch

from web import runs
from web.library_view import admin_tabs, render_shell

START = datetime(2026, 12, 1, 21, 30, 2, tzinfo=timezone.utc)  # 08:30 on 2 December in Sydney.


def run(**changes):
    record = {
        "id": 9, "trigger": "scheduled", "slot": "08:30", "started_at": START,
        "finished_at": START + timedelta(minutes=12, seconds=8), "status": "partial",
        "sources": ["linkedin", "seek", "indeed"], "min_score": 75,
        "stages": {"collection": "problem", "company_review": "ok", "scoring": "ok", "documents": "skipped"},
        "source_results": {
            "linkedin": {"run_id": 110, "status": "partial", "saved": 28, "error": "Failed to read <b>one</b> posting."},
            "seek": {"run_id": 111, "status": "succeeded", "saved": 0},
        },
        "collection_run_ids": [110, 111],
        "collections": {110: {"id": 110, "started_at": START, "finished_at": START + timedelta(seconds=95)}},
        "jobs_captured": 28, "new_jobs": 12, "jobs_scored": 19, "matches": 1, "document_sets": 1,
        "error_message": None,
    }
    record.update(changes)
    return record


def job(**changes):
    record = {
        "id": 2595, "title": "Engineer <script>", "company": "A & B", "location": "Sydney", "posted_label": None,
        "capture_kind": "new", "company_blacklisted": False, "display_score": Decimal("82.50"),
        "listing": "Listed", "source": "SEEK",
    }
    record.update(changes)
    return record


class RunPageTests(unittest.TestCase):
    def test_duration_reads_naturally(self):
        self.assertEqual(runs.duration(START, START + timedelta(minutes=12, seconds=8)), "12 min 8 s")
        self.assertEqual(runs.duration(START, START + timedelta(hours=1, minutes=5, seconds=30)), "1 h 5 min")
        self.assertEqual(runs.duration(START, START + timedelta(milliseconds=300)), "Under 1 s")
        self.assertEqual(runs.duration(START, None), "")

    def test_problems_list_the_run_error_then_each_distinct_source_reason(self):
        reason = "Expected one search tab, found 0."
        record = run(error_message="Interrupted before the run finished.",
                     source_results={source: {"status": "failed", "error": reason} for source in ("linkedin", "seek", "indeed")})
        self.assertEqual(runs.problems(record), ["Interrupted before the run finished.", reason])

    def test_list_links_each_run_and_escapes_its_problem(self):
        page = runs.render_list([run(), run(id=6, trigger="manual", slot=None, status="succeeded", source_results={})])
        self.assertIn('<a href="/runs/9"><span class="run-fixed">02 Dec 2026, 08:30</span></a>', page)
        self.assertIn("Scheduled 08:30", page)
        self.assertIn("Started by hand", page)
        self.assertIn('<span class="run-status warn">Had problems</span>', page)
        self.assertIn("Failed to read &lt;b&gt;one&lt;/b&gt; posting.", page)
        self.assertNotIn("<b>one</b>", page)
        self.assertNotIn("style=", page)

    def test_list_shortens_a_long_problem(self):
        page = runs.render_list([run(error_message="x" * 400)])
        self.assertIn("x" * runs.NOTE_LENGTH + "… (+1 more)", page)
        self.assertNotIn("x" * (runs.NOTE_LENGTH + 1), page)

    def test_empty_list_says_nothing_is_recorded(self):
        self.assertIn("No run has been recorded yet", runs.render_list([]))

    @patch("web.runs.document_file", return_value=None)
    def test_detail_shows_stages_sources_and_saved_jobs(self, _):
        page = runs.render_detail(run(), [job(), job(id=7, company_blacklisted=True, display_score=None,
                                                    listing="Hidden: company filter")])
        self.assertIn("Wednesday, 02 December 2026, 08:30", page)
        self.assertIn('<span class="run-status warn">Problem</span>', page)
        self.assertIn('<span class="run-status idle">Skipped</span>', page)
        self.assertIn("1 min 35 s", page)  # The LinkedIn collection run.
        self.assertIn("No result recorded", page)  # Indeed never reported.
        self.assertIn('<a href="/captures/2595">Engineer &lt;script&gt;</a>', page)
        self.assertNotIn('href="/captures/7"', page)  # Filtered companies have no capture page.
        self.assertIn("Hidden: company filter", page)
        self.assertIn("A &amp; B", page)
        self.assertIn('href="/?date=2026-12-02"', page)

    @patch("web.runs.document_file", return_value=None)
    def test_detail_shows_the_run_error_and_empty_sections(self, _):
        page = runs.render_detail(run(status="running", sources=[], source_results={}, collection_run_ids=[],
                                      error_message="Stopped <early>", finished_at=None), [])
        self.assertIn('<p class="run-error">Stopped &lt;early&gt;</p>', page)
        self.assertIn("Still running", page)
        self.assertIn("did not collect from any source", page)
        self.assertIn("did not save any job", page)

    def test_runs_link_is_private(self):
        self.assertIn('href="/runs" aria-current="page">', render_shell("Pipeline runs", "", active="runs"))
        self.assertNotIn('href="/runs"', render_shell("Captured jobs", "", guest=True))

    def test_admin_pages_share_one_sidebar_entry_and_switch_by_tabs(self):
        for active in ("runs", "sources", "visitors"):
            shell = render_shell("Admin", "", active=active)
            self.assertEqual(shell.count('class="navitem active"'), 2)  # the sidebar and the mobile navigation
            self.assertIn('<span>Admin</span>', shell)
            for hidden in ("<span>Pipeline runs</span>", "<span>Sources</span>", "<span>Visitors</span>", "Search SEEK"):
                self.assertNotIn(hidden, shell)
            tabs = admin_tabs(active)
            self.assertEqual(tabs.count('aria-current="page"'), 1)
            self.assertIn(f'href="/{active}" class="filter-tab active" aria-current="page">', tabs)
            for url in ("/runs", "/sources", "/visitors"):
                self.assertIn(f'href="{url}"', tabs)


if __name__ == "__main__":
    unittest.main()
