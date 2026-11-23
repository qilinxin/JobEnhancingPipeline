# Container workers and Codex integration

## Current implementation

`scoring/delivery_review.py` launches `codex exec` in a temporary directory with a
JSON output schema. `scoring/match_review.py` uses that helper for evidence-based
matching. `documents/generate.py` runs Codex with staged applicant facts and Word
templates, then validates and installs its output files. These are programmatic
CLI integrations; they do not require driving the desktop chat interface.

The current Compose image runs only web and migrations. It does not install or
authenticate Codex, provide a document renderer, or move browser sessions.

## Lowest-change next step

Add a separate, authenticated worker image that runs the existing CLI stages.
Install a pinned supported Linux Codex CLI, select an authentication method, and
keep worker credentials in dedicated runtime secrets/private storage. Do not bake
authentication into an image or mount the entire personal Codex home directory.
Give the worker only its job data, prompt files, temporary workspace, required
applicant evidence and output directory. Keep web request handling separate from
long-running model jobs, with persisted job status, bounded retries and run locks.

Headless `codex exec` supports saved CLI authentication and API-key authentication.
Its structured output and schema options fit the existing scorer. Containerized
Word generation additionally needs a supported document runtime, fonts, templates,
LibreOffice/rendering and visual quality checks; installing the CLI alone is not
a complete document worker.

[Official non-interactive mode documentation](https://learn.chatgpt.com/docs/non-interactive-mode)

## Direct API alternative

A backend worker can call the OpenAI Responses API using a server-side key. This
requires an adapter that returns the existing requirement schema, uses the same
rubric and evidence validation, and persists the same result structure. Company
research also needs its supported search tooling. Preserve application-side
point calculation instead of letting a new integration silently change scoring.

Document generation needs a different adapter: produce a verified content plan,
then build and render DOCX files using application-controlled templates/tools.
A model text response alone does not perform the current local file/render loop.

API-key usage is billed through the OpenAI Platform at API rates, rather than
implicitly using the included ChatGPT plan credits. No API key has been created,
mounted or tested by this migration, and no new paid API calls were made.

[Developer quickstart](https://developers.openai.com/api/docs/quickstart)
[Authentication and API-key billing](https://learn.chatgpt.com/docs/auth)

## App Server is a separate choice

For an interactive product integration, Codex App Server provides a bidirectional
JSON-RPC protocol; its default transport is stdio. It is not a drop-in HTTP
`POST /score` endpoint. The documented TCP WebSocket transport is experimental
and requires explicit remote authentication before any remote exposure. This
project's batch jobs do not currently need that integration surface.

[Official App Server documentation](https://learn.chatgpt.com/docs/app-server)

## State after database migration

Web and host workers now share the container database through an ignored local
connection profile. Collection still uses the host's signed-in Chrome, while
company research, matching and document generation still invoke the host CLI.
A dedicated worker container is the next implementation step, not a completed
feature. Scheduling times and the scheduler configuration remain unchanged.
