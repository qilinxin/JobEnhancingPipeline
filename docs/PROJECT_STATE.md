# Project state and recovery

## Sources of truth

- `config/workflow.toml`: workflow sources, CDP address, document threshold,
  Java factors, outsourcing penalty and visibility threshold. Python stages read
  it at startup; restart processes after editing it. Explicit CLI options override
  workflow defaults. Fixed 75+/85+ UI shortcuts are convenience filters.
- `prompts/README.md`: index of model instructions and deterministic rules.
- `config/workflow.toml` `[community]`: cities, categories and look-back range for the community boards
  (Yeeyi, FreeOZ, Oursteps, Sydney Today). Their screening rules live in `collector/community/screening.py`.
- `collector/search_tabs.py`: default job-board search URLs. Existing browser
  tabs may contain newer user-selected filters; daily collection preserves them.
- `local/resume/`: private applicant facts, master bullets and document templates.
- PostgreSQL: jobs, captures, scores, review evidence, duplicate links, applied and
  excluded statuses, and current title/company filters. These are persistent
  application data, not chat memory.
- `local/generated_documents/`: generated editable application documents.
- `web/library_view.py` and `web/library.css`: shared visual shell and styling for
  list, detail, filters and error pages. Use the same components for new pages.

## Versions

`core/releases.py` holds the version history; its first entry is the running version. The Job Library
shows that version in its header and links it to the release notes at `/releases`. `CHANGELOG.md` is
generated from the same file with `python -m core.releases > CHANGELOG.md`, and each release has a Git
tag such as `v2.0`. Numbering: 0.x is the beta before the AWS release, 1.x the changes after it, and
2.0 adds the community job boards. Give a large change a new major version and a smaller one the next
minor version.

## Local backups

Run `venv/bin/python -m storage.export_policy` after changing database filters to
refresh `local/policy/database_filters.json`. This snapshot is ignored by Git and
contains the actual current rules, rather than only migration defaults. Restore
filters through the existing title/company management commands or UI; the snapshot
is a backup, not a second live configuration source.

Back up PostgreSQL with `pg_dump -Fc -f /path/to/private-backup.dump resume_db`
and back up `local/` separately. Keep backups outside the public repository.
Restore the dump with PostgreSQL tools and restore private applicant files before generating documents. Use `./start_container.sh worker up`, provision dedicated worker authentication and browser state, then run the container self-tests described in `CODEX_WORKERS.md`.

## Working agreement

Generate documents for eligible, unapplied, non-excluded, distinct jobs meeting
the requested displayed score (normally 75). Postings that require clearance score zero, and postings flagged as requiring
citizenship or PR are scored but left out of document generation. Select only verified master
bullets. Cover letters and short application statements explain what employer
problems the applicant can solve, supported by evidence. Do not submit applications
or change applied/excluded statuses as part of document generation.

Scheduling runs in Compose at 07:00 and 13:30 Australia/Sydney, with the sources listed in
`workflow/scheduler.py`; restart the scheduler after changing that list. The
repository supplies the daily prompt and executable stages, not schedule state,
browser authentication, Codex credentials or database passwords. Renaming the
local directory requires external launchers to use its new absolute path.

## Requirement analysis

Per-requirement source quotes, depth weights, evidence and points are persisted in
PostgreSQL `linkedin_job_captures.match_breakdown`. Scoring rules and validation
live in `prompts/resume_matching.md` and `scoring/requirements.py`. Rejected results
are saved under ignored `local/scoring_review/` for correction; valid existing
scores remain unchanged when a replacement fails validation. Successful rescoring
removes the corresponding rejection file.

The match detail UI uses a compact three-column table (dimension, score, evidence
and gaps). Group technical/preferred requirements by required depth; aggregate
experience/domain rows. Keep quotes and individual item calculations in the
database, rather than expanding them into long UI cards.

## Personal post drafts

Save LinkedIn and other personal post drafts outside this repository in the
existing desktop `summer` directory (`~/Desktop/summer`). Do not commit or push draft content.
This location applies to future posts unless the user specifies another destination.

## Local container deployment

`Dockerfile`, `compose.yaml` and `deployment/local/` provide an isolated web and
PostgreSQL stack. Use `./start_container.sh services up`; the container web/database
ports default to 8768/55432. Source migrations run through `storage/migrate.py`.
The container database is separate from the current host database. Browser,
Codex workers, document rendering and schedules remain on the host. See
`docs/CONTAINERS_AND_CLOUD.md` for private inputs, backups, restore and AWS work.

## Job sources in the database

Postings from every board share `linkedin_jobs` and `linkedin_job_captures`. Each job has a
`source` (`linkedin_jobs.source`), set by a trigger when the job is first stored. `job_sources`
lists the sources with their `language` (`english` or `chinese`), the hosts of each board and the
`url` of its job listings; the Job Library joins it to show the English or the Chinese boards, and
the administrator's Sources page at `/sources` links each board from it. A new board needs a row there
before its postings can be stored. Each capture keeps the company and the location in their own
columns: `company`, `location` and the derived `city`.

```sql
SELECT j.source, s.language, c.title, c.company, c.location, c.city
FROM public.linkedin_job_captures c
JOIN public.linkedin_jobs j ON j.id = c.job_id
JOIN public.job_sources s ON s.name = j.source
WHERE s.language = 'chinese'
ORDER BY c.captured_at DESC;
```

## Host database is the primary

The host PostgreSQL database `resume_db` on 127.0.0.1:5432 is the primary. Ignored
`local/database.json` selects it for host services, workers and the scheduler, and
it matches the built-in defaults. Explicit environment settings override the profile.
The Compose database on 127.0.0.1:55432 is a separate, optional stack and is not the
default; Docker does not need to run for the pipeline.

The data was moved into Compose on 23 November 2026 and returned to the host on
26 November 2026 as `resume_return_20261126090217`. On 8 December 2026 that database
was renamed to `resume_db`, replacing the stale pre-migration copy of the same name.
Dumps taken before each step are in ignored `local/backups/`. Full applicant files
remain on disk.
CLI/API worker options are documented in `docs/CODEX_WORKERS.md`; the worker
container itself has not been implemented or authenticated.

## Container worker

`./start_container.sh` executes the Compose worker. Runtime state lives in ignored `local/container_codex/`, `local/container_browser/` and `local/worker_runs/`. Word generation uses structured plans and application-controlled rendering/visual QA. No host agent runtime or chat history is required. External schedules remain unchanged. `./start_job.sh` runs the pipeline on the host.
