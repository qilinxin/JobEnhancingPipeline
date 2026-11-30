"""Pipeline run records: trigger, status and per-source outcomes."""
import json
import unittest
from unittest.mock import MagicMock

from storage import pipeline_runs
from workflow import daily_pipeline


class PipelineRunTests(unittest.TestCase):
    def test_only_the_scheduler_marks_a_slot(self):
        self.assertEqual(pipeline_runs.trigger_from_environment({}), ("manual", None))
        self.assertEqual(pipeline_runs.trigger_from_environment(
            {"JOB_RUN_TRIGGER": "scheduled", "JOB_RUN_SLOT": "08:30"}), ("scheduled", "08:30"))
        self.assertEqual(pipeline_runs.trigger_from_environment(
            {"JOB_RUN_TRIGGER": "other", "JOB_RUN_SLOT": "08:30"}), ("manual", None))

    def test_status_follows_stages_and_errors(self):
        stages = pipeline_runs.new_stages()
        self.assertEqual(set(stages), set(pipeline_runs.STAGES))
        stages.update(collection="ok", company_review="ok", scoring="ok", documents="skipped")
        self.assertEqual(pipeline_runs.status_for(stages), "succeeded")
        stages["collection"] = "problem"
        self.assertEqual(pipeline_runs.status_for(stages), "partial")
        self.assertEqual(pipeline_runs.status_for(stages, "Database went away"), "failed")

    def test_start_closes_an_interrupted_run_first(self):
        conn = MagicMock()
        conn.execute.return_value.fetchone.return_value = (7,)
        run_id = pipeline_runs.start(conn, "2026-11-30", ("linkedin", "seek"), 75, trigger="scheduled", slot="15:30")
        self.assertEqual(run_id, 7)
        closing, opening = (call.args for call in conn.execute.call_args_list)
        self.assertIn("WHERE status = 'running'", closing[0])
        self.assertEqual(opening[1][:5], ("scheduled", "15:30", "2026-11-30", ["linkedin", "seek"], 75))
        self.assertEqual(set(json.loads(opening[1][5]).values()), {"not_run"})

    def test_source_results_keep_failures_that_saved_no_run(self):
        conn = MagicMock()
        conn.execute.return_value.fetchone.return_value = ("partial", "Failed to read one posting\nmore", 12)
        results = pipeline_runs.source_results(conn, {
            "linkedin": {"run_id": 105},
            "indeed": {"status": "failed", "error": "Expected one search tab, found 0."},
        })
        self.assertEqual(results["linkedin"], {"run_id": 105, "status": "partial", "saved": 12,
                                               "error": "Failed to read one posting"})
        self.assertEqual(results["indeed"]["status"], "failed")

    def test_stage_stays_a_problem_when_it_raises(self):
        stages = pipeline_runs.new_stages()
        self.assertFalse(daily_pipeline.run_stage(stages, "collection", lambda: False))
        self.assertTrue(daily_pipeline.run_stage(stages, "scoring", lambda: 1))
        with self.assertRaises(RuntimeError):
            daily_pipeline.run_stage(stages, "documents", lambda: (_ for _ in ()).throw(RuntimeError("stopped")))
        self.assertEqual(stages, {"collection": "ok", "company_review": "not_run",
                                  "scoring": "problem", "documents": "problem"})

    def test_record_failures_do_not_stop_the_pipeline(self):
        def broken():
            raise daily_pipeline.DatabaseError("relation does not exist")
        self.assertIsNone(daily_pipeline.recorded(broken))


if __name__ == "__main__":
    unittest.main()
