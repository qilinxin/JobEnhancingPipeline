"""Record each pipeline run: the scheduled slots and the runs started by hand."""
import json
import os

from .visibility import DISPLAY_SCORE

STAGES = ("collection", "company_review", "scoring", "documents")
TRIGGERS = ("scheduled", "manual")


def trigger_from_environment(environ=None):
    """The scheduler marks its runs; everything else counts as started by hand."""
    environ = os.environ if environ is None else environ
    trigger = environ.get("JOB_RUN_TRIGGER", "manual")
    if trigger not in TRIGGERS:
        trigger = "manual"
    return trigger, (environ.get("JOB_RUN_SLOT") or None) if trigger == "scheduled" else None


def new_stages():
    return dict.fromkeys(STAGES, "not_run")


def status_for(stages, error=None):
    if error:
        return "failed"
    return "partial" if "problem" in stages.values() else "succeeded"


def start(conn, day, sources, min_score, *, trigger="manual", slot=None):
    """Open a row for this run. The caller holds the pipeline lock, so a row
    that is still running belongs to a run that was interrupted."""
    conn.execute(
        """UPDATE public.pipeline_runs
           SET status = 'failed', finished_at = GREATEST(now(), started_at),
               error_message = COALESCE(error_message, 'Interrupted before the run finished.')
           WHERE status = 'running'"""
    )
    return conn.execute(
        """INSERT INTO public.pipeline_runs (trigger, slot, run_date, sources, min_score, stages)
           VALUES (%s, %s, %s, %s, %s, %s) RETURNING id""",
        (trigger, slot, day, list(sources), min_score, json.dumps(new_stages())),
    ).fetchone()[0]


def source_results(conn, outcomes):
    """Fill in each source's saved collection run; keep outcomes that never reached one."""
    results = {}
    for source, outcome in outcomes.items():
        run_id = outcome.get("run_id")
        if run_id is None:
            results[source] = outcome
            continue
        status, error, saved = conn.execute(
            """SELECT r.status, r.error_message,
                      (SELECT count(*) FROM public.linkedin_job_captures c WHERE c.run_id = r.id)
               FROM public.linkedin_collection_runs r WHERE r.id = %s""",
            (run_id,),
        ).fetchone()
        results[source] = {"run_id": run_id, "status": status, "saved": saved}
        if error:
            results[source]["error"] = error.splitlines()[0]
    return results


def finish(conn, run_id, *, stages, collection_run_ids=(), outcomes=None, document_sets=0, error=None):
    run_ids = list(collection_run_ids)
    min_score = conn.execute("SELECT min_score FROM public.pipeline_runs WHERE id = %s", (run_id,)).fetchone()[0]
    captured, new, scored, matches = conn.execute(
        f"""SELECT count(*), count(*) FILTER (WHERE c.capture_kind = 'new'),
                   count(*) FILTER (WHERE c.match_score IS NOT NULL),
                   count(*) FILTER (WHERE ({DISPLAY_SCORE}) >= %s)
            FROM public.linkedin_job_captures c WHERE c.run_id = ANY(%s)""",
        (min_score, run_ids),
    ).fetchone()
    conn.execute(
        """UPDATE public.pipeline_runs
           SET status = %s, finished_at = GREATEST(now(), started_at), stages = %s, source_results = %s,
               collection_run_ids = %s, jobs_captured = %s, new_jobs = %s, jobs_scored = %s,
               matches = %s, document_sets = %s, error_message = %s
           WHERE id = %s""",
        (status_for(stages, error), json.dumps(stages), json.dumps(source_results(conn, outcomes or {})),
         run_ids, captured, new, scored, matches, document_sets, error, run_id),
    )
