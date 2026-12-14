"""What the recent pipeline runs say is wrong, in plain sentences.

A source that fails, or stores nothing run after run, would otherwise go unnoticed
until someone opens the run pages. The Job Library shows these sentences above the
job list and the pipeline sends them as a notification when a run ends.
"""

from .pipeline_runs import STAGES

STAGE_LABELS = {"company_review": "Company review", "scoring": "Scoring", "documents": "Document preparation"}
# A source that stored nothing in this many runs in a row, after storing jobs before, is reported.
QUIET_RUNS = 6
HISTORY = 40


def recent_runs(conn, limit=HISTORY):
    """Finished runs, newest first."""
    rows = conn.execute(
        """SELECT id, status, stages, source_results, error_message
           FROM public.pipeline_runs WHERE status <> 'running' ORDER BY started_at DESC LIMIT %s""",
        (limit,),
    ).fetchall()
    return [{"id": row[0], "status": row[1], "stages": row[2] or {}, "source_results": row[3] or {}, "error_message": row[4]}
            for row in rows]


def streak(runs, source, wanted):
    """How many of the source's latest runs in a row satisfy `wanted`; runs without the source are passed over."""
    count = 0
    for run in runs:
        result = run["source_results"].get(source)
        if result is None:
            continue
        if not wanted(result):
            break
        count += 1
    return count


def findings(runs, labels=None, quiet_runs=QUIET_RUNS):
    """(key, sentence) for what is wrong now, most serious first. `runs` come newest first.

    The key names the problem without its count, so a problem that continues keeps its key.
    """
    labels = labels or {}
    if not runs:
        return []
    latest, found = runs[0], []
    if latest.get("error_message"):
        found.append(("run:stopped", f"The latest run stopped: {latest['error_message'].splitlines()[0]}"))
    for stage in STAGES:
        if stage != "collection" and latest["stages"].get(stage) == "problem":
            found.append((f"stage:{stage}", f"{STAGE_LABELS[stage]} had a problem in the latest run, so some jobs are waiting for it."))
    sources = list(dict.fromkeys(source for run in runs for source in run["source_results"]))
    for source in sources:
        name = labels.get(source, source)
        # Only a source's own latest run counts: a source read twice a week is judged by those runs.
        failed = streak(runs, source, lambda result: result.get("status") == "failed")
        if failed:
            last = next(run["source_results"][source] for run in runs if source in run["source_results"])
            times = "its latest run" if failed == 1 else f"its last {failed} runs"
            reason = f": {last['error']}" if last.get("error") else "."
            found.append((f"failed:{source}", f"{name} failed in {times}{reason}"))
            continue
        quiet = streak(runs, source, lambda result: result.get("status") != "skipped" and not result.get("saved"))
        stored_before = any(run["source_results"].get(source, {}).get("saved") for run in runs)
        if quiet >= quiet_runs and stored_before:
            found.append((f"quiet:{source}", f"{name} stored no job in its last {quiet} runs."))
    return found


def problems(runs, labels=None, quiet_runs=QUIET_RUNS):
    """Sentences for what is wrong now."""
    return [sentence for _, sentence in findings(runs, labels, quiet_runs)]


def new_problems(runs, labels=None, quiet_runs=QUIET_RUNS):
    """Problems of the latest run that the run before it did not have: what a notification should say."""
    before = {key for key, _ in findings(runs[1:], labels, quiet_runs)}
    return [sentence for key, sentence in findings(runs, labels, quiet_runs) if key not in before]


def current_problems(conn, labels=None):
    return problems(recent_runs(conn), labels)
