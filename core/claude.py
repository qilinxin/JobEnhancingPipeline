"""Run the Claude Code CLI for one structured request without exposing database credentials."""

import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from .settings import SETTINGS

SYSTEM_PROMPT = ("You complete one structured data task. Follow the request exactly "
                 "and return only the structured result it asks for.")


def claude_executable():
    claude = os.environ.get("JOB_CLAUDE_EXECUTABLE") or shutil.which("claude")
    if not claude:
        # The installer's folder is not on the PATH of a background service.
        installed = Path.home() / ".local/bin/claude"
        claude = str(installed) if installed.is_file() else None
    if not claude:
        raise RuntimeError("Claude Code CLI is missing. Install it or set JOB_CLAUDE_EXECUTABLE.")
    return claude


def claude_environment():
    return {name: value for name, value in os.environ.items() if not name.startswith("PG")}


def first_line(text):
    return (str(text or "").strip().splitlines() or [""])[0]


def parse_result(stdout, returncode=0, stderr=""):
    """Return the structured answer from the CLI's single JSON result."""
    try:
        reply = json.loads(stdout)
    except ValueError:
        reply = None
    if not isinstance(reply, dict):
        raise RuntimeError(f"Claude CLI returned no result: {first_line(stderr) or first_line(stdout) or returncode}")
    if reply.get("is_error") or returncode:
        raise RuntimeError(f"Claude CLI stopped: {first_line(reply.get('result')) or first_line(stderr) or returncode}")
    structured = reply.get("structured_output")
    if structured is None:
        structured = json.loads(reply.get("result") or "")
    return structured


def claude_json(prompt, output_schema, *, web_search=False, images=()):
    claude = claude_executable()
    tools = [*(("WebSearch", "WebFetch") if web_search else ()), *(("Read",) if images else ())]
    with TemporaryDirectory(prefix="job-review-") as directory:
        names = []
        for index, path in enumerate(images, 1):
            source = Path(path).resolve()
            names.append(f"page-{index}{source.suffix}")
            shutil.copyfile(source, Path(directory) / names[-1])
        if names:
            prompt += ("\n\nBefore answering, read every one of these image files in the current directory: "
                       + ", ".join(names))
        command = [claude, "-p", "--output-format", "json", "--no-session-persistence", "--strict-mcp-config",
                   "--setting-sources", "", "--system-prompt", SYSTEM_PROMPT,
                   "--json-schema", json.dumps(output_schema), "--tools", ",".join(tools)]
        if tools:
            command += ["--allowedTools", ",".join(tools)]
        model = SETTINGS.get("model", {}).get("claude_model")
        if model:
            command += ["--model", model]
        result = subprocess.run(command, input=prompt, cwd=directory, env=claude_environment(), text=True,
                                capture_output=True, check=False, timeout=900)
    return parse_result(result.stdout, result.returncode, result.stderr)
