"""The model provider setting and the Claude CLI result handling."""
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from core import claude, handoff, model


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
