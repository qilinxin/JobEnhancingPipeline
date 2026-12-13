"""Score new and reposted jobs against the local resume master."""

import argparse
from datetime import date
import hashlib
import json
import os
import re
import subprocess
import sys
from functools import lru_cache
from itertools import batched
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from psycopg import Error
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from .requirements import calculate_requirements, normalized

from core.model import model_json
from core.context import private_input, stage_prompt
from core.settings import SETTINGS

from storage.title_blacklist import TITLE_ALLOWED
from storage.metadata import posting_fields
from storage.postgres import connect

RESUME_PATH = private_input("resume_master.md")
JAVA_FACTORS = SETTINGS["scoring"]["java_factors"]
REQUIREMENT_FIELDS = {"name": "string", "category": "string", "jd_quote": "string",
                      "required_level": "integer", "evidence_level": "integer",
                      "resume_quote": "string", "explanation": "string"}
SCHEMA = json.loads((Path(__file__).resolve().parents[1] / "prompts/schemas/resume_matching.json").read_text())

PROMPT = stage_prompt("resume_matching")
# Share of the shorter listing's sentences that the longer listing with the same title contains.
SAME_POSTING = 0.95     # one posting: the listings share an assessment
SIMILAR_POSTING = 0.8   # a reworded posting: assessed on its own text, starting from the other's assessment


def java_alignment(title, role):
    """A title that names Java makes it core, whatever the description suggests."""
    return "core" if re.search(r"(?<![A-Za-z])java(?![A-Za-z])", title or "", re.I) else role


def words(text):
    return re.findall(r"[a-z0-9]+", normalized(text))


@lru_cache(maxsize=4096)
def text_and_sentences(description):
    """A description's normalized text and its distinct sentences and lines."""
    parts = re.split(r"[\n\r]+|(?<=[.!?])\s+", description)
    return normalized(description), frozenset(" ".join(words(part)) for part in parts) - {""}


def overlap(first, second):
    """Share of the shorter listing's sentences that the longer one also has. Listings with different titles share nothing."""
    if normalized(first["title"] or "") != normalized(second["title"] or ""):
        return 0.0
    (text, sentences), (other_text, other_sentences) = sorted(
        (text_and_sentences(first["description"]), text_and_sentences(second["description"])), key=lambda item: len(item[1]))
    if text == other_text:
        return 1.0
    return len(sentences & other_sentences) / len(sentences) if sentences else 0.0


def same_posting(first, second):
    """Listings of one posting share a title, and the longer one holds the shorter one's sentences plus text of its own."""
    return overlap(first, second) >= SAME_POSTING


def recorded(capture):
    """The model's assessment as stored in a capture's ledger."""
    ledger = capture["match_breakdown"]
    return {"capture": capture["id"], "basis": ledger.get("basis"), "details": ledger.get("details", ""),
            "java_role": ledger.get("assessed_java_role", ledger.get("java_role")),
            "requirements": [{field: item[field] for field in REQUIREMENT_FIELDS} for item in ledger["requirements"]]}


def earlier_assessment(row, scored, basis):
    """The assessment to start from, with whether it was made for the same posting.

    Prefer the same posting to a similar one, then the current rules and master, then this capture's own, then the latest.
    """
    matches = [(overlap(row, capture), capture) for capture in scored]
    matches = [match for match in matches if match[0] >= SIMILAR_POSTING]
    if not matches:
        return None
    share, capture = min(matches, key=lambda match: (
        match[0] < SAME_POSTING, match[1]["match_breakdown"].get("basis") != basis, match[1]["id"] != row["id"]))
    return dict(recorded(capture), same=share >= SAME_POSTING, text=capture["description"])


def starting_point(earlier, row):
    """What an earlier assessment says about this text: the entries it can still quote, and the lines that are new."""
    text, title = normalized(row["description"]), normalized(row["title"] or "")
    known = f" {' '.join(words(earlier['text']))} "
    lines = [line.strip() for line in row["description"].splitlines()]
    point = {"java_role": earlier["java_role"],
             "requirements": [item for item in earlier["requirements"] if normalized(item["jd_quote"]) in text or normalized(item["jd_quote"]) in title]}
    if new_lines := [line for line in lines if words(line) and f" {' '.join(words(line))} " not in known]:
        point["new_lines"] = new_lines
    return point


def score_run(run_id, *, rescore=False, capture_id=None, missing_breakdown=False, capture_day=None, fresh=False):
    try:
        with connect() as conn, conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """UPDATE public.linkedin_job_captures c SET match_details = %s
                   FROM public.linkedin_collection_runs r
                   WHERE r.id = c.run_id AND c.run_id = %s AND c.clearance_required
                     AND NOT c.company_blacklisted
                     AND r.status IN ('succeeded', 'partial') AND c.capture_kind <> 'duplicate'
                     AND NULLIF(btrim(c.match_details), '') IS NULL""",
                ("The posting requires security clearance. The match score is 0.", run_id),
            )
            cur.execute(
                f"""SELECT c.id, c.title, c.company, c.location, c.posted_label, c.description, c.captured_at
                   FROM public.linkedin_job_captures c JOIN public.linkedin_collection_runs r ON r.id = c.run_id
                   WHERE c.run_id = %s AND r.status IN ('succeeded', 'partial')
                     AND c.capture_kind <> 'duplicate' AND NOT c.clearance_required AND NOT c.company_blacklisted
                     AND {TITLE_ALLOWED}
                     AND (%s OR c.match_score IS NULL OR NULLIF(btrim(c.match_details), '') IS NULL OR c.match_breakdown IS NULL)
                     AND (%s::bigint IS NULL OR c.id = %s)
                     AND (NOT %s OR c.match_breakdown IS NULL)
                     AND (%s::date IS NULL OR (c.captured_at AT TIME ZONE 'Australia/Sydney')::date = %s)
                   ORDER BY c.id""",
                (run_id, rescore, capture_id, capture_id, missing_breakdown, capture_day, capture_day),
            )
            captures = cur.fetchall()
            if not captures:
                return 0
            resume = RESUME_PATH.read_text(encoding="utf-8").partition("## Summary\n")[2].strip()
            if not resume:
                raise ValueError("The resume master is missing its Summary section or resume content.")
            # An assessment stands for as long as the rules and the master it was made from.
            basis = hashlib.sha256("\0".join((PROMPT, json.dumps(SCHEMA, sort_keys=True), resume)).encode()).hexdigest()[:16]
            scored = []
            if not fresh:
                cur.execute(
                    """SELECT id, title, description, match_breakdown FROM public.linkedin_job_captures
                       WHERE match_breakdown ? 'requirements' AND lower(btrim(title)) = ANY(%s)
                       ORDER BY captured_at DESC, id DESC""",
                    (list({row["title"].strip().lower() for row in captures}),),
                )
                scored = cur.fetchall()
            print(f"Resume matching for run {run_id}: {len(captures)} jobs pending.", flush=True)
            review_folder = Path(os.environ.get("JOB_RUN_DIR", Path(__file__).resolve().parents[1] / "local")) / "scoring_review"
            saved = 0

            def save(row, result, *, shared_with=None, review=True):
                """Store the score this assessment gives the capture. False when its quotes do not hold for this text."""
                nonlocal saved
                details = result["details"].strip()
                try:
                    score, ledger, breakdown = calculate_requirements(result["requirements"], row["description"], resume, row["title"])
                except ValueError as error:
                    if review:
                        review_folder.mkdir(parents=True, exist_ok=True)
                        (review_folder / f"{row['id']}.json").write_text(
                            json.dumps({"error": str(error), "result": result}, ensure_ascii=False, indent=2),
                            encoding="utf-8",
                        )
                        print(f"Capture {row['id']} requires review: {error}", file=sys.stderr)
                    return False
                java_role = java_alignment(row["title"], result["java_role"])
                factor = JAVA_FACTORS[java_role]
                ledger.update(java_role=java_role, java_factor=factor, assessed_java_role=result["java_role"],
                              details=details, basis=basis)
                details = (f"Score breakdown: {breakdown}.\n\n{details}"
                           f"\n\nJava alignment: {java_role.capitalize()} (×{factor:g}). Base score: {score:.2f}.")
                if shared_with:
                    ledger["shared_with"] = shared_with
                    details += f"\n\nCapture {shared_with} carries the same posting text. This score uses its assessment."
                cur.execute(
                    """UPDATE public.linkedin_job_captures SET match_score = %s, match_details = %s, match_breakdown = %s
                       WHERE id = %s AND captured_at = %s AND description = %s
                         AND capture_kind <> 'duplicate' AND NOT clearance_required AND NOT company_blacklisted
                         AND (%s OR match_score IS NULL OR NULLIF(btrim(match_details), '') IS NULL OR match_breakdown IS NULL)""",
                    (round(score * factor, 2), details, Jsonb(ledger), row["id"], row["captured_at"], row["description"], rescore),
                )
                saved += cur.rowcount
                if cur.rowcount:
                    (review_folder / f"{row['id']}.json").unlink(missing_ok=True)
                return True

            # The same posting text keeps its assessment. Only new text, or text assessed under
            # other rules or another master, goes to the model, and one request covers every listing of it.
            # A reworded listing is assessed on its own text, starting from the similar listing's assessment.
            postings, waiting = [], []
            for row in captures:
                earlier = earlier_assessment(row, scored, basis)
                if earlier and earlier["same"] and earlier["basis"] == basis and save(
                        row, earlier, shared_with=earlier["capture"] if earlier["capture"] != row["id"] else None, review=False):
                    continue
                listings = next((listings for listings in postings if same_posting(listings[0][0], row)), None)
                similar = None if earlier or listings else next(
                    (listings[0][0]["id"] for listings in postings if overlap(listings[0][0], row) >= SIMILAR_POSTING), None)
                if listings:
                    listings.append((row, earlier))
                elif similar:
                    waiting.append((row, similar))
                else:
                    postings.append([(row, earlier)])
            # The fullest listing of a posting is the one assessed, so the others can quote from its assessment.
            for listings in postings:
                listings.sort(key=lambda listing: -len(text_and_sentences(listing[0]["description"])[1]))
            conn.commit()
            if saved:
                print(f"Resume matching for run {run_id}: {saved}/{len(captures)} use an assessment recorded earlier.", flush=True)

            def evaluate(group):
                jobs = []
                for listings in group:
                    row, earlier = listings[0]
                    jobs.append({"id": row["id"], "title": row["title"], "company": posting_fields(row)[0],
                                 "description": row["description"]})
                    if earlier:
                        jobs[-1]["previous_assessment"] = starting_point(earlier, row)
                payload = json.dumps({"resume": resume, "jobs": jobs}, ensure_ascii=False)
                return model_json(PROMPT + "\n" + payload, SCHEMA, task="scoring")["matches"]

            assessed = {}
            while postings:
                apart = []
                groups = list(batched(postings, 4))
                with ThreadPoolExecutor(max_workers=3) as pool:
                    for group, matches in zip(groups, pool.map(evaluate, groups)):
                        results = {result["id"]: result for result in matches}
                        for listings in group:
                            first = listings[0][0]
                            result = results.get(first["id"])
                            if result is None or not save(first, result):
                                continue
                            assessed[first["id"]] = dict(result, capture=first["id"], basis=basis, text=first["description"])
                            for row, _ in listings[1:]:
                                if not save(row, result, shared_with=first["id"], review=False):
                                    # Its text lacks one of the quotes: assess it alone, starting from this result.
                                    apart.append([(row, assessed[first["id"]])])
                        conn.commit()
                        print(f"Resume matching for run {run_id}: {saved}/{len(captures)} saved.", flush=True)
                # Reworded listings wait for the posting they resemble, then start from its result.
                postings, waiting = apart + [[(row, assessed.get(similar))] for row, similar in waiting], []
            return int(saved != len(captures))
    except (Error, OSError, RuntimeError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        print(f"Resume matching stopped for run {run_id}: {exc}", file=sys.stderr)
        return 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument("--run-id", type=int)
    selection.add_argument("--date", type=date.fromisoformat, help="Rescore captures from this Sydney calendar date.")
    parser.add_argument("--missing-breakdown", action="store_true", help="Only enrich jobs without a structured requirement ledger.")
    parser.add_argument("--rescore", action="store_true", help="Replace existing match scores.")
    parser.add_argument("--capture-id", type=int, help="Score only this capture within the run.")
    parser.add_argument("--fresh", action="store_true", help="Assess every posting anew, ignoring assessments recorded for the same text.")
    args = parser.parse_args()
    if args.date:
        with connect() as conn:
            runs = conn.execute("SELECT DISTINCT run_id FROM linkedin_job_captures WHERE (captured_at AT TIME ZONE 'Australia/Sydney')::date = %s ORDER BY run_id", (args.date,)).fetchall()
        return int(any([score_run(run[0], rescore=True, missing_breakdown=args.missing_breakdown, capture_day=args.date, fresh=args.fresh) for run in runs]))
    return score_run(args.run_id, rescore=args.rescore, capture_id=args.capture_id, missing_breakdown=args.missing_breakdown, fresh=args.fresh)


if __name__ == "__main__":
    raise SystemExit(main())
