# Container pipeline worker

## Run the pipeline

`./start_container.sh` dispatches to a one-shot Compose worker. The worker executes collection, company review, matching and document generation against the container database. The independent `browser` service runs Chromium with a persistent profile. The web service reads generated documents read-only. No host Python virtual environment, host Chrome process, desktop agent skills or chat history is needed for routine execution.

```sh
# One-time setup on the existing development machine; copies only dedicated runtime inputs.
./start_container.sh worker setup --from-host
./start_container.sh worker up
./start_container.sh worker selftest --model --documents

# Normal complete run; no limit flag in scheduled runs.
./start_container.sh --source linkedin --source seek --source indeed --min-score 75

# Small diagnostic run, not a replacement for a complete daily scan.
./start_container.sh worker run --source linkedin --source seek --limit-per-source 1

# Continue only review/scoring/document stages for completed or partial collections.
./start_container.sh worker resume --run-id 70 --run-id 71 --date 2026-11-24
```

The same PostgreSQL advisory lock covers host and container pipeline runs. `resume` refuses failed, active or cancelled collection batches. Successful previous model results and valid document pairs are reused. Raw logs can contain applicant inputs: inspect them privately under `local/worker_runs/<run>/pipeline.log`; the adjacent atomic `status.json` records start, finish, exit code and outcome. A failed source yields a partial/failure result while other sources proceed. Interrupted containers can leave an unfinished status file; inspect their saved database run IDs before manually resuming. The scheduler invokes this same batch worker entry point.

## Browser state and access

Open http://localhost:7900/vnc.html and click Connect to use the container browser. This endpoint is published only on host loopback. CDP is internal to the Compose network at `http://browser:9223`, not published to the host. Browser profile, cookies and search URLs live in ignored `local/container_browser/`. Saved search filters seed the first browser start; existing tabs are preserved during a running session. Valid active search URLs are automatically saved to `searches.json`; login redirects never replace them. You can also explicitly save changed filters with `./start_container.sh worker save-searches`.

The explicit `setup --from-host` migration reads the existing host CDP session and exports only supported job-board cookies/local storage plus active search URLs; it never copies a full Chrome profile. Existing container profiles and worker auth are not overwritten. Login may need to be completed again inside the container. Guest/public LinkedIn search pages are supported where full descriptions are normally visible; unavailable details, sign-in walls, CAPTCHA, HTTP 403/999 and pagination limits are reported, never bypassed. Public search and logged-in semantic search can return different results. Indeed access restrictions are not fixed by Docker.

## Model calls and document generation

The worker installs pinned Linux Codex CLI `0.171.0`, Node, Python, Chromium, python-docx, Pillow, LibreOffice, Poppler and compatible fonts. Its dedicated `config/worker_codex.toml` is copied once into private runtime storage. Only `auth.json` may be seeded from the host; host agent settings, plugins, skills and chat sessions are not inherited. Auth refreshes stay in `local/container_codex/`. For fresh sign-in use `./start_container.sh worker login` (device-code flow). Treat this directory like a password. It is excluded from Git and image build contexts. An API key is not created or required by this implementation.

Company review and scoring retain their existing JSON contracts and application-side point calculation. Document generation uses `JOB_DOCUMENT_MODE=structured`: the model returns a strict content plan; code validates exact source quotes and employer attribution, then edits approved Word templates. It preserves Summary, Education and official role titles, selects master bullets, and maintains existing skill group labels. Code renders DOCX to PDF/page images. Images plus source evidence are passed back to a model for layout/factual QA; only passing outputs are installed. There is one bounded revision attempt. The model does not run shell commands to author documents; Docker default seccomp, dropped capabilities and `no-new-privileges` remain enabled. No privileged mode, Docker socket mount or sandbox bypass is needed.

`selftest --model` makes a tiny authenticated structured-output call. `selftest --documents` tests application-controlled DOCX creation/rendering and actual model image input. `worker document-check --capture-id ID` generates a diagnostic document pair for an existing capture under private worker logs without overwriting published documents. The original CLI authoring flow remains available with `JOB_DOCUMENT_MODE=legacy`.

## Inputs and backups

Private facts/templates mount read-only at `/private-inputs`; generated files and run/QA logs have separate writable mounts. The worker gets only the limited application database password, not database administrator credentials. Backup PostgreSQL and private assets using the existing service/context commands. Back up browser and worker authentication separately in private storage; do not put them in the portable applicant archive or public repository.

Worker/browser services use Compose's `pipeline` profile. `services up` starts only web/database; `worker up` also starts the browser. `worker down` stops the browser and refuses if a worker is still active; `services down` similarly refuses an active worker, then stops the stack without deleting volumes. `worker build` rebuilds worker/browser code and runtimes; no image contains private inputs.

## Scheduling and cloud boundary

The Compose scheduler starts with `./start_container.sh worker up`. It runs the same worker at 07:00 and 13:30 Australia/Sydney, including daylight saving changes. It records each attempted slot in the private run mount to prevent duplicate dispatch after a restart. Missed slots are skipped. Check progress with `docker compose --profile pipeline logs scheduler`. Keep Docker running for scheduled execution.

Official references: [CLI non-interactive execution](https://learn.chatgpt.com/docs/non-interactive-mode), [headless authentication and auth-cache copying](https://learn.chatgpt.com/docs/auth), [Playwright Docker runtime](https://playwright.dev/python/docs/docker), [LinkedIn guest search](https://www.linkedin.com/help/linkedin/answer/a529131).

## Validation on 24 November 2026

39 regression tests passed. Container checks exercised database access, dedicated CLI authentication, actual structured model output, DOCX/PDF/page-image rendering and model image input. Live small runs saved one SEEK posting and one public LinkedIn posting. A real JD content plan produced a two-page resume and a one-page letter; application validation and model visual/factual QA passed in a private diagnostic folder without overwriting published documents.

Platform state can change independently: after browser restart LinkedIn required sign-in, SEEK's “new to you” filter reported no new results, and Indeed showed an access challenge. These are recorded as source blockers or successful zero results, not hidden with retries or changed filters. The default launcher is containerized even when a source is unavailable.

## Model provider

Company review, scoring, document planning and the page check each send one structured request to a command-line assistant. `[model]` in `config/workflow.toml` chooses it:

```toml
[model]
provider = "claude"      # or "codex" or "session"
fallback = "codex"       # the other assistant takes over when this one fails; "" turns it off
claude_model = ""        # empty uses the CLI's default

[model.tasks]
company_review = "codex" # optional choice for one task
```

The tasks are `company_review`, `scoring`, `document_plan` and `document_check`. `JOB_MODEL_PROVIDER=claude ./start_job.sh` overrides every choice for one run. `./start_all.sh status` reports the assistants in use and whether each is signed in.

When the chosen assistant's command fails, the request is sent once to the `fallback` assistant. A usage limit moves the rest of that run to the fallback; any other failure moves only the one request. If both fail, the run reports the first assistant's error. The fallback must be signed in as well, and it is never used for `session` or when `JOB_MODEL_PROVIDER` chooses the assistant.

- Codex runs through `codex exec` with a read-only sandbox.
- Claude runs through `claude -p` in an empty temporary folder with no tools, except web search for company review and file reading for the page images copied into that folder. It needs the Claude Code CLI on `PATH`, at `~/.local/bin/claude`, or named by `JOB_CLAUDE_EXECUTABLE`, and a one-time `claude auth login`.
- Database settings are removed from the environment of both.

- `session` hands each request to an assistant working in a chat session instead of calling a CLI. The request is saved as a folder under `local/model_requests/` (`JOB_MODEL_EXCHANGE` changes the location) with `prompt.md`, `schema.json`, `request.json` and any page images. The stage stops with `Waiting for an answer in <folder>`. Once `answer.json` exists there, running the same stage again continues: `python -m scoring.delivery_review --run-id N`, `python -m scoring.match_review --run-id N`, or `python -m workflow.daily_pipeline --documents-only`. Answers go through the same validation, score calculation and document build as CLI answers. The folder holds private applicant inputs and stays under the ignored `local/` directory.

Scores from different assistants are not directly comparable, because each judges the resume evidence itself. Compare a sample of already scored jobs before switching scoring. The container worker carries the Codex CLI only and always uses Codex. The older unstructured document mode (`JOB_DOCUMENT_MODE` other than `structured`) also uses Codex only.

## Run records

Every pipeline run writes one row to `public.pipeline_runs`, so the two scheduled slots give two rows a day. A run started with `./start_job.sh` is recorded too, with `trigger = 'manual'`; scheduled rows carry their slot, such as `08:30`.

- `status` is `succeeded`, `partial` when a stage reported a problem but the run completed, or `failed` when the run stopped. A row left `running` by an interrupted run is closed as `failed` when the next run starts.
- `stages` holds `ok`, `problem`, `skipped` or `not_run` for collection, company review, scoring and documents.
- `source_results` holds each source's collection run, its status, the number of captures saved and the first line of any error. A source that never reached a collection run keeps its reason there.
- `jobs_captured`, `new_jobs`, `jobs_scored` and `matches` count the captures saved by this run; `matches` uses the run's minimum document score. `document_sets` counts the captures that gained a complete resume and cover letter.

A slot that passes while the computer is asleep is skipped and leaves no row. Recording never stops a run: when the table is missing the pipeline prints `Run record skipped` and continues.

```sql
SELECT started_at, trigger, slot, status, jobs_captured, new_jobs, matches, document_sets
FROM public.pipeline_runs ORDER BY started_at DESC LIMIT 10;
```

## Host document runtime

The host scheduler and `./start_job.sh` use the project virtual environment. Structured document generation is the default on both host and worker. The application builds documents using the running Python interpreter and resolves the renderer before requesting any document plans.

LibreOffice and Poppler are detected in the current PATH, standard macOS installation directories, and the Codex runtime cache. Set `JOB_DOCUMENT_TOOL_DIR` in the launch environment to prioritize a directory containing `soffice` and `pdftoppm`. When native tools are missing, the host starts Docker Desktop if needed and uses the worker image to render files. The render container has no network and does not change the selected job database.

To generate missing documents for today's eligible scored jobs without collecting again, run `./start_job.sh --documents-only`.
