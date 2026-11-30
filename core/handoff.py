"""Hand model requests to an assistant working in a chat session.

Each request is saved as a folder under the exchange directory. The stage stops
until `answer.json` exists in that folder; running the stage again continues.
"""

import hashlib
import json
import os
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[1]


class PendingAnswer(RuntimeError):
    """The request is saved and waits for its answer."""


def exchange_directory():
    return Path(os.environ.get("JOB_MODEL_EXCHANGE", ROOT / "local/model_requests"))


def handoff_json(prompt, output_schema, *, task, web_search=False, images=()):
    schema = json.dumps(output_schema, sort_keys=True)
    key = hashlib.sha256("\0".join((task, prompt, schema)).encode()).hexdigest()[:16]
    folder = exchange_directory() / f"{task}-{key}"
    answer = folder / "answer.json"
    if answer.is_file():
        return json.loads(answer.read_text(encoding="utf-8"))
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    names = []
    for index, path in enumerate(images, 1):
        source = Path(path)
        names.append(f"page-{index}{source.suffix}")
        shutil.copyfile(source, folder / names[-1])
    (folder / "prompt.md").write_text(prompt, encoding="utf-8")
    (folder / "schema.json").write_text(json.dumps(output_schema, indent=2), encoding="utf-8")
    (folder / "request.json").write_text(
        json.dumps({"task": task, "web_search": web_search, "images": names}, indent=2), encoding="utf-8")
    raise PendingAnswer(f"Waiting for an answer in {folder}")
