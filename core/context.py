"""Portable prompt loading and credential-free private context export."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PRIVATE_FILES = ("resume_master.md", "applicant_profile.md", "resume_template.docx", "cover_letter_style.docx")
PROMPTS = ("document_plan", "document_runtime", "shared_rules", "daily_job_pipeline", "collection", "company_review", "resume_matching", "document_generation", "eligibility", "resume", "cover_letter", "document_delivery", "document_qa", "resume_master_maintenance", "short_application_answer")


def private_input(name):
    directory = Path(os.environ.get("JOB_PRIVATE_DIR", ROOT / "local/resume"))
    if not directory.is_absolute():
        directory = ROOT / directory
    return directory / name


def read_prompt(name):
    if name not in PROMPTS:
        raise ValueError(f"Unknown prompt: {name}")
    return (ROOT / "prompts" / f"{name}.md").read_text(encoding="utf-8").strip()


def stage_prompt(name):
    return read_prompt("shared_rules") + "\n\n" + read_prompt(name)


def check(public_only=False):
    missing = [str(ROOT / "prompts" / f"{name}.md") for name in PROMPTS
               if not (ROOT / "prompts" / f"{name}.md").is_file()]
    for stage in ("company_review", "resume_matching", "document_plan"):
        schema = ROOT / "prompts/schemas" / f"{stage}.json"
        json.loads(schema.read_text(encoding="utf-8"))
    if not public_only:
        missing += [str(private_input(name)) for name in PRIVATE_FILES if not private_input(name).is_file()]
    if missing:
        raise RuntimeError("Missing context files: " + ", ".join(missing))
    return {"version": 1, "prompts": list(PROMPTS), "private_inputs_checked": not public_only,
            "runtime_checks": "Not checked: database, browser authentication, model credentials, DOCX rendering/visual inspection"}


def export_private(destination):
    check()
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive creation: never replace an existing private archive.
    with destination.open("xb") as output:
        os.chmod(destination, 0o600)
        with tempfile.TemporaryDirectory() as directory:
            stage = Path(directory)
            hashes = {}
            for name in PRIVATE_FILES:
                data = private_input(name).read_bytes()
                (stage / name).write_bytes(data)
                hashes[name] = hashlib.sha256(data).hexdigest()
            (stage / "manifest.json").write_text(json.dumps({"version": 1, "sha256": hashes}, indent=2))
            with tarfile.open(fileobj=output, mode="w:gz") as archive:
                for name in (*PRIVATE_FILES, "manifest.json"):
                    archive.add(stage / name, arcname=name)
    return str(destination)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("check", "export", "show"))
    parser.add_argument("--public-only", action="store_true")
    parser.add_argument("--output")
    parser.add_argument("--stage", choices=PROMPTS)
    args = parser.parse_args()
    if args.action == "show":
        if not args.stage:
            parser.error("show requires --stage")
        print(stage_prompt(args.stage))
    elif args.action == "export":
        if not args.output:
            parser.error("export requires --output (keep this private archive outside Git)")
        print(export_private(args.output))
    else:
        print(json.dumps(check(args.public_only), indent=2))


if __name__ == "__main__":
    main()
