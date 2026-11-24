# Portable pipeline context

Start here in a fresh checkout or worker. Chat history and host agent skills are not required sources of business rules. Read `prompts/README.md`, `prompts/shared_rules.md`, `prompts/daily_job_pipeline.md`, `config/workflow.toml`, then the stage-specific prompt. Executable Python/SQL remains authoritative for calculation, filtering and persistence; prompts are not a replacement implementation.

## Inputs and outputs

Collection takes configured sources plus authenticated browser search tabs/URLs; it writes captures and run status to PostgreSQL. Title exclusions run before expensive detail/research work. Company review takes company/posting data and public evidence; it returns the JSON contract in `prompts/schemas/company_review.json`. Matching takes full JD and private master; it returns `prompts/schemas/resume_matching.json`. Code validates evidence, computes weighted scores, applies Java factors and the single client-delivery display deduction. Document generation takes eligible captures, explicit date/threshold and private inputs; it outputs DOCX pairs or explicit skipped reasons, with rendered visual QA required.

The default document threshold is displayed score 75 for every hiring model. Do not reapply the client-delivery deduction. Mandatory eligibility exclusions still apply. Applied/excluded flags, title/company filters, deduplication and historical searches live in PostgreSQL and must migrate with it; they must not be reconstructed from chat.

## Private inputs

Set `JOB_PRIVATE_DIR` to a mounted private directory (default: project `local/resume`). It contains:

- `resume_master.md`: confirmed experience, with employer attribution.
- `applicant_profile.md`: identity, work rights/expiry, availability, location and preferences.
- `resume_template.docx`: approved resume layout.
- `cover_letter_style.docx`: approved letter style; never reuse old employer text.

These inputs are ignored by Git and excluded from the application image. The public letter structure remains `documents/templates/cover_letter.md`. Validate time-sensitive visa/availability facts before use. Do not put secrets or browser cookies in the applicant profile.

Run from the project root:

```sh
python -m workflow.context check
python -m workflow.context check --public-only
python -m workflow.context show --stage resume_matching
python -m workflow.context export --output local/backups/private-context.tar.gz
```

`show` prints shared rules plus the selected stage; document generation additionally expands its four guidance fragments and QA rules at runtime. Export includes only the four named private inputs and a SHA-256 manifest, never credentials, database connection profiles, browser sessions or generated applications. It refuses to overwrite an existing archive. The archive contains personal data: transfer it privately, never commit it. Extract your own trusted archive into a new private mount, compare its files with the manifest, restrict permissions, and set `JOB_PRIVATE_DIR` there. A separately restored database is still required.

## Runtime provisioning is separate

The web image remains minimal. The separate worker/browser images provide CLI model calls, browser/CDP access, application-controlled Word creation, DOCX rendering and model page-image inspection. Use `./start_job.sh worker up` and `worker selftest --model --documents`; see `CODEX_WORKERS.md`. Provision private applicant inputs and runtime login credentials. Credentials are injected at runtime; they are neither prompts nor portable applicant inputs. There is no dependency on a particular host document skill path. A missing rendering capability must fail/report rather than claim visual QA succeeded.

`check` verifies file presence and schema readability; it does not prove model authentication, database connectivity or visual rendering. See `CONTAINERS_AND_CLOUD.md` and `CODEX_WORKERS.md` for current deployment boundaries. Preserve current external schedules; this change does not recreate or modify them. Capture saved search URLs from the migrated database/current browser tabs when provisioning a collection worker; browser login sessions require their own setup.

After changing prompt files, restart long-running Python workers because module-level prompt constants are loaded at import. Never assume an existing chat has the updated rules.
