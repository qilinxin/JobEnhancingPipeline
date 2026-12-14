"""Locate and run the Codex CLI without exposing database credentials."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory, TemporaryFile
import threading


def codex_executable():
    codex = shutil.which("codex")
    if not codex:
        raise RuntimeError("Codex CLI is missing from PATH.")
    return codex


def codex_environment():
    return {name: value for name, value in os.environ.items() if not name.startswith("PG")}


def run_keeping_errors(command, prompt, *, show, timeout, **options):
    """Run the command with the prompt as input and return its exit status and error output.

    With show, the error output also reaches the terminal as it arrives.
    """
    lines = []
    # The prompt waits in a file, so a command that is slow to read it cannot hold up the time limit.
    with TemporaryFile("w+", encoding="utf-8") as source:
        source.write(prompt)
        source.seek(0)
        process = subprocess.Popen(command, stdin=source, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                   encoding="utf-8", errors="replace", **options)

    def read_errors():
        with process.stderr:
            for line in process.stderr:
                lines.append(line)
                if show:
                    sys.stderr.write(line)
                    sys.stderr.flush()

    reader = threading.Thread(target=read_errors, daemon=True)
    reader.start()
    try:
        status = process.wait(timeout=timeout)
    except BaseException:
        process.kill()
        process.wait()
        raise
    finally:
        # A program started by the command can keep the pipe open; the text read so far is enough.
        reader.join(timeout=5)
    return status, "".join(lines)


def codex_json(prompt, output_schema, *, web_search=False, images=()):
    codex = codex_executable()
    with TemporaryDirectory(prefix="job-review-") as directory:
        schema = Path(directory) / "review-schema.json"
        output = Path(directory) / "review-result.json"
        schema.write_text(json.dumps(output_schema), encoding="utf-8")
        search_args = ["--search"] if web_search else ["-c", 'web_search="disabled"']
        image_args = [part for path in images for part in ("--image", str(Path(path).resolve()))]
        command = [codex, *search_args, "-a", "never", "exec", "--sandbox", "read-only",
                   "--skip-git-repo-check", "--ephemeral", *image_args, "--output-schema", str(schema),
                   "--output-last-message", str(output), "-"]
        # A web search run shows its progress in the terminal; either way the text stays with the error.
        status, errors = run_keeping_errors(command, prompt, show=web_search, timeout=900,
                                            cwd=directory, env=codex_environment())
        if status:
            raise subprocess.CalledProcessError(status, command, stderr=errors)
        return json.loads(output.read_text(encoding="utf-8"))
