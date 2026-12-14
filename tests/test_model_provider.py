"""The model provider setting, the fallback assistant and the CLI result handling."""
from contextlib import redirect_stderr
import io
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from core import claude, codex, handoff, model


class ProviderChoiceTests(unittest.TestCase):
    def test_default_task_and_environment_precedence(self):
        settings = {"model": {"provider": "codex", "tasks": {"scoring": "claude"}}}
        self.assertEqual(model.provider_for("company_review", {}, settings), "codex")
        self.assertEqual(model.provider_for("scoring", {}, settings), "claude")
        self.assertEqual(model.provider_for("scoring", {"JOB_MODEL_PROVIDER": "codex"}, settings), "codex")
        self.assertEqual(model.provider_for("document_plan", {}, {}), "codex")

    def test_unknown_names_are_rejected(self):
        with self.assertRaises(ValueError):
            model.provider_for("scoring", {}, {"model": {"provider": "gpt"}})
        with self.assertRaises(ValueError):
            model.provider_for("translation", {}, {})

    def test_request_goes_to_the_chosen_assistant(self):
        with patch("core.claude.claude_json", return_value={"from": "claude"}) as claude_call, \
             patch("core.codex.codex_json", return_value={"from": "codex"}) as codex_call:
            with patch.dict("os.environ", {"JOB_MODEL_PROVIDER": "claude"}):
                self.assertEqual(model.model_json("p", {}, task="scoring", web_search=True), {"from": "claude"})
            with patch.dict("os.environ", {"JOB_MODEL_PROVIDER": "codex"}):
                self.assertEqual(model.model_json("p", {}, task="scoring"), {"from": "codex"})
        claude_call.assert_called_once_with("p", {}, web_search=True, images=())
        codex_call.assert_called_once_with("p", {}, web_search=False, images=())


def codex_failure(text):
    return subprocess.CalledProcessError(1, ["codex", "exec"], stderr=text)


USAGE_LIMIT = "Reading prompt from stdin...\nERROR: You've hit your usage limit. Try again at 1:28 PM.\n"


class FallbackTests(unittest.TestCase):
    def setUp(self):
        model.reset_fallback_memory()
        self.addCleanup(model.reset_fallback_memory)
        environment = patch.dict("os.environ")
        environment.start()
        self.addCleanup(environment.stop)
        model.os.environ.pop("JOB_MODEL_PROVIDER", None)
        self.notices = io.StringIO()
        capture = redirect_stderr(self.notices)
        capture.__enter__()
        self.addCleanup(capture.__exit__, None, None, None)

    def assistants(self, codex_result, claude_result, **settings):
        """Stand-ins for both commands; an exception as the result is raised by the call."""
        chosen = patch("core.model.SETTINGS", {"model": {"provider": "codex", "fallback": "claude", **settings}})
        codex_call = patch("core.codex.codex_json", side_effect=codex_result)
        claude_call = patch("core.claude.claude_json", side_effect=claude_result)
        for started in (chosen, codex_call, claude_call):
            self.addCleanup(started.stop)
        chosen.start()
        return codex_call.start(), claude_call.start()

    def test_setting_names_the_other_command_line_assistant(self):
        chosen = {"model": {"fallback": "claude"}}
        self.assertEqual(model.fallback_for("codex", {}, chosen), "claude")
        self.assertIsNone(model.fallback_for("claude", {}, chosen))
        self.assertIsNone(model.fallback_for("session", {}, chosen))
        self.assertIsNone(model.fallback_for("codex", {"JOB_MODEL_PROVIDER": "codex"}, chosen))
        self.assertIsNone(model.fallback_for("codex", {}, {"model": {"fallback": ""}}))
        self.assertIsNone(model.fallback_for("codex", {}, {}))
        with self.assertRaises(ValueError):
            model.fallback_for("codex", {}, {"model": {"fallback": "session"}})

    def test_failed_request_is_answered_by_the_fallback(self):
        codex_call, claude_call = self.assistants(
            [codex_failure("ERROR: stream disconnected\n"), {"from": "codex"}], [{"from": "claude"}])
        self.assertEqual(model.model_json("p", {}, task="scoring", web_search=True), {"from": "claude"})
        claude_call.assert_called_once_with("p", {}, web_search=True, images=())
        self.assertEqual(self.notices.getvalue(),
                         "codex failed (ERROR: stream disconnected); using claude for this request.\n")
        # A failure without a usage limit is not remembered.
        self.assertEqual(model.model_json("p", {}, task="scoring"), {"from": "codex"})

    def test_timeout_and_missing_command_fall_back_in_either_direction(self):
        codex_call, claude_call = self.assistants(
            [{"from": "codex"}, subprocess.TimeoutExpired(["codex"], 900)],
            [RuntimeError("Claude Code CLI is missing."), {"from": "claude"}], tasks={"scoring": "claude"},
            fallback="codex")
        self.assertEqual(model.model_json("p", {}, task="scoring"), {"from": "codex"})
        self.assertIn("claude failed (Claude Code CLI is missing.); using codex", self.notices.getvalue())
        with patch.dict(model.SETTINGS["model"], {"fallback": "claude"}):
            self.assertEqual(model.model_json("p", {}, task="company_review"), {"from": "claude"})
        self.assertIn("codex failed (no answer after 900 seconds); using claude", self.notices.getvalue())

    def test_first_failure_is_reported_when_both_fail(self):
        first = codex_failure("ERROR: stream disconnected\n")
        self.assistants([first], [RuntimeError("Claude CLI stopped: Not logged in")])
        with self.assertRaises(subprocess.CalledProcessError) as raised:
            model.model_json("p", {}, task="scoring")
        self.assertIs(raised.exception, first)
        self.assertIn("claude failed as well (Claude CLI stopped: Not logged in); reporting the codex failure.",
                      self.notices.getvalue())

    def test_provider_forced_for_one_run_has_no_fallback(self):
        codex_call, claude_call = self.assistants([codex_failure(USAGE_LIMIT)] * 2, [{"from": "claude"}])
        with patch.dict("os.environ", {"JOB_MODEL_PROVIDER": "codex"}):
            for _ in range(2):
                with self.assertRaises(subprocess.CalledProcessError):
                    model.model_json("p", {}, task="scoring")
        self.assertEqual(codex_call.call_count, 2)
        claude_call.assert_not_called()
        self.assertEqual(self.notices.getvalue(), "")

    def test_session_request_keeps_waiting(self):
        codex_call, claude_call = self.assistants([{"from": "codex"}], [{"from": "claude"}], provider="session")
        with TemporaryDirectory() as folder, patch.dict("os.environ", {"JOB_MODEL_EXCHANGE": folder}):
            with self.assertRaises(handoff.PendingAnswer):
                model.model_json("p", {}, task="scoring")
        codex_call.assert_not_called()
        claude_call.assert_not_called()

    def test_usage_limit_moves_later_requests_to_the_fallback(self):
        codex_call, claude_call = self.assistants(
            [codex_failure(USAGE_LIMIT), {"from": "codex"}], [{"from": "claude"}] * 3)
        for _ in range(3):
            self.assertEqual(model.model_json("p", {}, task="scoring"), {"from": "claude"})
        self.assertEqual(codex_call.call_count, 1)
        self.assertEqual(self.notices.getvalue(),
                         "codex stopped (usage limit); using claude for the rest of this run.\n")
        model.reset_fallback_memory()
        self.assertEqual(model.model_json("p", {}, task="scoring"), {"from": "codex"})

    def test_usage_limit_is_read_from_the_message_and_the_captured_output(self):
        self.assertTrue(model.reached_usage_limit(codex_failure(USAGE_LIMIT)))
        self.assertTrue(model.reached_usage_limit(codex_failure(b"error: Rate limit reached")))
        self.assertTrue(model.reached_usage_limit(RuntimeError("Claude CLI stopped: You exceeded your quota")))
        self.assertFalse(model.reached_usage_limit(codex_failure("ERROR: stream disconnected")))
        self.assertFalse(model.reached_usage_limit(subprocess.TimeoutExpired(["codex"], 900)))

    def test_empty_or_identical_setting_turns_the_fallback_off(self):
        for setting in ("", "codex"):
            with self.subTest(fallback=setting):
                first = codex_failure(USAGE_LIMIT)
                codex_call, claude_call = self.assistants([first], [{"from": "claude"}], fallback=setting)
                with self.assertRaises(subprocess.CalledProcessError) as raised:
                    model.model_json("p", {}, task="scoring")
                self.assertIs(raised.exception, first)
                claude_call.assert_not_called()
        self.assertEqual(self.notices.getvalue(), "")


class CodexCommandTests(unittest.TestCase):
    """A shell script stands in for the Codex CLI."""

    def run_stand_in(self, body, prompt="Score.", **options):
        with TemporaryDirectory() as folder:
            script = Path(folder) / "codex"
            script.write_text("#!/bin/sh\n" + body, encoding="utf-8")
            script.chmod(0o755)
            shown = io.StringIO()
            with patch("core.codex.codex_executable", return_value=str(script)), redirect_stderr(shown):
                try:
                    return codex.codex_json(prompt, {"type": "object"}, **options), shown.getvalue()
                except subprocess.CalledProcessError as error:
                    return error, shown.getvalue()

    def test_failure_keeps_the_error_output(self):
        body = "cat >/dev/null\necho \"ERROR: You've hit your usage limit.\" >&2\nexit 1\n"
        for web_search in (False, True):
            with self.subTest(web_search=web_search):
                error, shown = self.run_stand_in(body, web_search=web_search)
                self.assertEqual(error.returncode, 1)
                self.assertIn("usage limit", error.stderr)
                self.assertTrue(model.reached_usage_limit(error))
                self.assertEqual("usage limit" in shown, web_search)

    def test_command_that_stops_before_reading_the_prompt_still_reports_its_status(self):
        with patch("core.codex.run_keeping_errors", wraps=codex.run_keeping_errors) as run, \
             patch.dict("os.environ", {"PGPASSWORD": "secret"}):
            # The prompt is larger than a pipe holds and is never read.
            error, _ = self.run_stand_in("echo 'ERROR: not signed in' >&2\nexit 3\n", prompt="Score. " * 100_000)
        self.assertEqual((error.returncode, error.stderr), (3, "ERROR: not signed in\n"))
        self.assertNotIn("PGPASSWORD", run.call_args.kwargs["env"])

    def test_answer_is_read_and_progress_shows_only_with_web_search(self):
        body = ("cat >/dev/null\necho searching >&2\nwhile [ $# -gt 1 ]; do\n"
                "  [ \"$1\" = --output-last-message ] && printf '{\"ready\": true}' > \"$2\"\n  shift\ndone\n")
        self.assertEqual(self.run_stand_in(body), ({"ready": True}, ""))
        self.assertEqual(self.run_stand_in(body, web_search=True), ({"ready": True}, "searching\n"))


class SessionHandoffTests(unittest.TestCase):
    def test_request_waits_until_its_answer_exists(self):
        with TemporaryDirectory() as folder, patch.dict("os.environ", {"JOB_MODEL_EXCHANGE": folder, "JOB_MODEL_PROVIDER": "session"}):
            image = Path(folder) / "render.png"
            image.write_bytes(b"png")
            with self.assertRaises(handoff.PendingAnswer):
                model.model_json("Check.", {"type": "object"}, task="document_check", images=[image])
            (request,) = [path for path in Path(folder).iterdir() if path.is_dir()]
            self.assertTrue(request.name.startswith("document_check-"))
            self.assertEqual((request / "prompt.md").read_text(), "Check.")
            self.assertEqual(json.loads((request / "request.json").read_text())["images"], ["page-1.png"])
            self.assertTrue((request / "page-1.png").is_file())
            (request / "answer.json").write_text('{"passed": true, "issues": []}')
            self.assertEqual(model.model_json("Check.", {"type": "object"}, task="document_check", images=[image]),
                             {"passed": True, "issues": []})
            with self.assertRaises(handoff.PendingAnswer):
                model.model_json("Check again.", {"type": "object"}, task="document_check")


class ClaudeResultTests(unittest.TestCase):
    def test_structured_output_is_preferred_over_text(self):
        reply = {"is_error": False, "result": "done", "structured_output": {"ready": True}}
        self.assertEqual(claude.parse_result(json.dumps(reply)), {"ready": True})
        self.assertEqual(claude.parse_result(json.dumps({"is_error": False, "result": '{"ready": false}'})), {"ready": False})

    def test_errors_carry_the_cli_message(self):
        reply = {"is_error": True, "result": "Not logged in · Please run /login"}
        with self.assertRaisesRegex(RuntimeError, "Not logged in"):
            claude.parse_result(json.dumps(reply))
        with self.assertRaisesRegex(RuntimeError, "unknown option"):
            claude.parse_result("", 1, "error: unknown option\nmore")

    def test_command_limits_tools_and_hides_database_settings(self):
        done = subprocess.CompletedProcess([], 0, json.dumps({"is_error": False, "structured_output": {"passed": True}}), "")
        with TemporaryDirectory() as folder:
            image = Path(folder) / "resume.png"
            image.write_bytes(b"png")
            with patch("core.claude.claude_executable", return_value="/bin/claude"), \
                 patch("core.claude.subprocess.run", return_value=done) as run, \
                 patch.dict("os.environ", {"PGPASSWORD": "secret", "KEEP": "1"}):
                self.assertEqual(claude.claude_json("Check the page.", {"type": "object"}, images=[image]), {"passed": True})
        command, options = run.call_args.args[0], run.call_args.kwargs
        self.assertEqual(command[command.index("--tools") + 1], "Read")
        self.assertEqual(command[command.index("--allowedTools") + 1], "Read")
        self.assertIn("page-1.png", options["input"])
        self.assertNotIn("PGPASSWORD", options["env"])
        self.assertEqual(options["env"]["KEEP"], "1")
        with patch("core.claude.claude_executable", return_value="/bin/claude"), \
             patch("core.claude.subprocess.run", return_value=done) as run:
            claude.claude_json("Score.", {"type": "object"})
        command = run.call_args.args[0]
        self.assertEqual(command[command.index("--tools") + 1], "")
        self.assertNotIn("--allowedTools", command)


if __name__ == "__main__":
    unittest.main()
