# Versioned pipeline prompts

Fresh worker entry point: `docs/CONTAINER_CONTEXT.md`. Shared guardrails: `shared_rules.md`. Prompt registry, private path resolution, inspection and private export: `core/context.py`.

- `daily_job_pipeline.md`: orchestration SOP; `collection.md`: source collection and recovery rules.
- `company_review.md`: employer delivery-model research; `schemas/company_review.json`: actual runtime output contract.
- `resume_matching.md`: JD-to-master evidence extraction; `schemas/resume_matching.json`: actual runtime contract. Code computes scores from validated requirements; the model does not invent a final score.
- `eligibility.md`: hard eligibility and displayed-score generation threshold.
- `resume.md`: master-based bullet selection and factual tailoring.
- `cover_letter.md`: employer-value, evidence coverage and length.
- `document_delivery.md` and `document_qa.md`: filenames, pagination, rendering and visual verification.
- `document_plan.md` and `schemas/document_plan.json`: actual worker content-plan contract; code edits templates, renders pages and requests visual/factual QA. Before the check, `documents/fitting.py` fills each page with the highest-scoring unused master bullets and trims an overflow, using the scores from `documents/bullet_scores.py`.
- `document_runtime.md`: provisioned document tools for the optional host-style authoring flow.
- `document_generation.md`: staged generation inputs/output contract; Python expands guidance from the files above.
- `resume_master_maintenance.md`: confirmed-fact updates and attribution.
- `short_application_answer.md`: concise employer-value statements.
- `resume_matching_references.md`: background references, not additional scoring rules.

Company review, matching and generation prepend shared rules through `stage_prompt`. Collection and maintenance are operating instructions to read alongside their deterministic code; they do not imply additional model calls. `config/workflow.toml` controls numeric settings. SQL/database state controls current exclusions, application status and deduplication. See `storage/export_policy.py` for policy export support.

Private facts and Word templates live under `JOB_PRIVATE_DIR`, not public prompts. Credentials remain runtime secrets. Restart long-running workers after editing prompt files. The unchanged external scheduler should continue invoking the repository SOP.
