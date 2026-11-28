"""Locate and run the Codex CLI without exposing database credentials."""

import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory


def codex_executable():
    codex = shutil.which("codex")
    if not codex:
        raise RuntimeError("Codex CLI is missing from PATH.")
    return codex


def codex_environment():
    return {name: value for name, value in os.environ.items() if not name.startswith("PG")}


def codex_json(prompt, output_schema, *, web_search=False, images=()):
    codex = codex_executable()
    with TemporaryDirectory(prefix="job-review-") as directory:
        schema = Path(directory) / "review-schema.json"
        output = Path(directory) / "review-result.json"
        schema.write_text(json.dumps(output_schema), encoding="utf-8")
        search_args = ["--search"] if web_search else ["-c", 'web_search="disabled"']
        image_args = [part for path in images for part in ("--image", str(Path(path).resolve()))]
        subprocess.run(
            [codex, *search_args, "-a", "never", "exec", "--sandbox", "read-only",
             "--skip-git-repo-check", "--ephemeral", *image_args, "--output-schema", str(schema),
             "--output-last-message", str(output), "-"],
            input=prompt,
            cwd=directory, env=codex_environment(), text=True, stdout=subprocess.DEVNULL,
            stderr=None if web_search else subprocess.PIPE,
            check=True, timeout=900,
        )
        return json.loads(output.read_text(encoding="utf-8"))
