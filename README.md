# JobEnhancingPipeline

A personal job-search pipeline. It reads job postings, scores each one against a verified resume with quoted evidence, and drafts a tailored resume and cover letter for the roles worth applying to. A person still reviews and submits every application.

## What it does

1. **Gather.** Brings the postings from your open job-board search pages into one database, together with technology roles from Chinese-language community boards, [company career pages](#company-career-pages) and [LinkedIn hiring posts](#linkedin-hiring-posts). A title filter drops unwanted roles before a posting is opened.
2. **Review the company.** Uses public sources to tell work on a company's own products from external client delivery.
3. **Score the match.** A model extracts each requirement from the job description and quotes the supporting line in the resume. Code checks both quotes and calculates the score from a fixed rubric.
4. **Prepare documents.** For postings above the score threshold, builds a resume and cover letter from confirmed bullets, renders the pages and checks them.
5. **Browse.** The Job Library web app lists postings by date and score, with the requirement ledger, company review and document downloads.

## Design choices

- **Every point traces to text.** The model never returns a total score. A result is rejected when a quote is missing from the job description or the resume master. See [auditable match requirements](#auditable-match-requirements).
- **No invented experience.** Documents select and lightly tailor bullets from a confirmed resume master.
- **Eligibility comes first.** A posting that requires security clearance scores zero. A posting that requires citizenship, permanent residency or permanent work rights keeps its score and carries a flag in the Job Library, and no documents are generated for it.
- **A person submits.** The pipeline ends at document generation. It does not fill in or submit application forms.
- **Access controls are respected.** A sign-in wall, CAPTCHA or HTTP 403 stops that source and is reported. You are responsible for following each job board's terms of use.

## Built with

Python 3.13, PostgreSQL 17, Playwright, the Codex CLI or the Claude Code CLI for model calls, python-docx and LibreOffice for documents, Docker Compose, and AWS CloudFormation templates for a Fargate deployment. The Job Library runs on the Python standard library HTTP server.

## Versions

The [changelog](CHANGELOG.md) lists each release. The Job Library shows the running version in its header and opens the same notes from there.

## Prompts for building your own

[Module prompts](docs/MODULE_PROMPTS.md) has two prompts for each module. A build prompt lets an AI coding assistant build that module from scratch. A runtime prompt is the instruction the pipeline sends to a model for company review, match scoring and document planning.

## Quick start

```sh
./start_all.sh
./start_job.sh
```

`start_all.sh` prepares the virtual environment, PostgreSQL, the browser and the Job Library. `start_job.sh` runs the pipeline. Before the first run:

- Apply the database schema. See [optional host development setup](#optional-host-development-setup).
- Add your private inputs to `local/resume/`: `resume_master.md`, `applicant_profile.md`, `resume_template.docx` and `cover_letter_style.docx`. Git ignores this directory.
- Sign in to the Codex CLI, or to the Claude Code CLI when `config/workflow.toml` selects it. `fallback` under `[model]` names a second command-line assistant, `claude` by default, that takes a request when the configured one's command fails, and takes the rest of the run once the configured one reports a usage limit; sign in to it too, or set `fallback = ""` to turn it off. See [choosing the model assistant](docs/CODEX_WORKERS.md#model-provider).

## Project layout

- [workflow/](workflow/) runs the daily steps in order. Start with [start_job.sh](start_job.sh).
- [core/](core/) holds the shared settings, prompt loading and the Codex and Claude CLI wrappers. It imports no other project package.
- [collector/](collector/) contains one adapter for each job board and the shared reading and storage loop. [collector/community/](collector/community/) holds the [community boards](#community-job-boards) and the loop that the career pages and LinkedIn posts share with them.
- [storage/](storage/) writes captures, classifies repeats and maintains PostgreSQL. The [SQL files](storage/sql/) include the schema, migrations and verification query.
- [scoring/](scoring/) runs company review and resume matching.
- [documents/](documents/) selects eligible postings and prepares resumes and cover letters.
- [web/](web/) serves the Job Library and its stylesheet.
- [docs/](docs/) contains the [collection runbook](docs/RUN_LINKEDIN_COLLECTION.md) and the [module prompts](docs/MODULE_PROMPTS.md).
- `local/resume/` holds the private applicant profile, Markdown master and Word templates. `local/generated_documents/<capture-id>/` holds generated files. Git ignores both directories.

Use `./start_all.sh` to prepare the host in one step. It creates the virtual environment when it is missing,
starts PostgreSQL, debugging Chrome and the Job Library, then opens the Job Library. A component that is
already running is left as it is. `./start_all.sh status` reports each component and `./start_all.sh stop`
stops the Job Library.
Use `./start_job.sh` for the complete collection → company review → scoring → document workflow on this machine.
Use `./start_container.sh` to run the same workflow and its services in Docker Compose.
Use `./collector/start_collection.sh` for interactive collection or browser setup only.
The Python entry points `run.py`, `linkedin_storage.py` and `jobs_web.py` remain available
for direct collection, database commands and the web server.
See [the prompt and rule index](prompts/README.md) for the persisted workflow policy.

Imports point one way: `storage` uses `core`, `scoring` uses `storage`, and `documents` uses `scoring`.
`collector` uses only `core` and `storage`. `web` and `workflow` sit on top and nothing imports them.
[The import direction test](tests/test_import_direction.py) enforces these rules.

The pipeline ends with document generation. Applying through a job site would
be a separate workflow for opening the application form, uploading documents,
answering questions and submitting the form.

## Local containers

See [Job Library access](docs/WEB_ACCESS.md) for William sign-in, guest access and sample downloads.

Run `./start_container.sh worker up` for the containerized database, web and browser stack, then `./start_container.sh` to run the pipeline in a worker. Open [Job Library](http://127.0.0.1:8768) and the [browser login UI](http://localhost:7900/vnc.html). Private applicant files and runtime credentials remain outside images and Git.

See [the worker runbook](docs/CODEX_WORKERS.md) for setup, authentication, self-tests, source limitations and resuming batches. See [containers and cloud deployment](docs/CONTAINERS_AND_CLOUD.md) for backup/restore and AWS work. The Compose scheduler runs at 07:00 and 13:30 Australia/Sydney. `./start_job.sh` runs the same pipeline on the host.

## Optional host development setup

`./start_all.sh` performs the virtual environment, PostgreSQL, Chrome and Job Library steps below. The manual steps remain for reference and for a new database.

The project uses PostgreSQL 17 with these connection defaults: `PGHOST=localhost`, `PGPORT=5432`, `PGDATABASE=resume_db`, and `PGUSER=resume_user`. Set `PGPASSWORD` in the terminal environment if your PostgreSQL server requires a password.

```sh
cd ~/Desktop/JobEnhancingPipeline
venv/bin/python -m pip install -r requirements.txt
```

For a new database, apply [the schema](storage/sql/schema.sql). For an existing database created from an earlier schema, apply the applicable migrations in this order:

1. [Match fields](storage/sql/add_match_fields.sql)
2. [Job metadata](storage/sql/add_job_metadata.sql)
3. [Hiring model](storage/sql/add_hiring_model.sql)
4. [Company review fields](storage/sql/add_delivery_review.sql)
5. [Capture classification and technologies](storage/sql/add_capture_classification.sql)
6. [Company blacklist](storage/sql/add_company_blacklist.sql)
7. [Applied jobs](storage/sql/add_applied_jobs.sql)
8. [Excluded jobs](storage/sql/add_excluded_jobs.sql)
9. [Title blacklist](storage/sql/add_title_blacklist.sql)
10. [Citizenship screening](storage/sql/add_citizenship_screening.sql)
11. [Display deduplication](storage/sql/add_display_deduplication.sql)
12. [Requirement evidence ledger](storage/sql/add_match_breakdown.sql)
13. [Citizenship flag](storage/sql/add_citizenship_flag.sql)
14. [Permanent work rights screening](storage/sql/add_permanent_work_rights_screening.sql)

After applying the capture classification migration to an existing database, run `venv/bin/python -m storage.posting` to classify earlier captures and extract their key technologies.

After applying the blacklist migration to an existing database, populate the company keys for earlier captures:

```sh
venv/bin/python -c 'from storage.postgres import connect; from storage.blacklist import backfill_company_keys; conn = connect(); backfill_company_keys(conn); conn.close()'
```

To populate city and clearance fields on existing captures, run `venv/bin/python linkedin_storage.py --backfill-metadata`.

## View captured jobs

```sh
venv/bin/python jobs_web.py
```

Open the [Job Library](http://127.0.0.1:8765/). The sidebar groups captures by Sydney local date. Each date combines all collection runs, and the Source column identifies the job board. The list sorts by displayed match score, with unscored jobs last. Outsourced roles receive a 10-point display adjustment, floored at zero. The 60-point visibility threshold uses the adjusted score. Application document eligibility uses the stored score. Select a job title to see the full description, original posting link, match details, company review evidence, and available downloads. You can also run the [verification query](storage/sql/verify_latest_capture.sql) in DBeaver.

The **In-house** column shows `Y` for work on a company's own products or systems and `N` for external client delivery. Pending and unconfirmed roles have a blank cell. Company review starts automatically after the collector finishes a run and processes that run's pending captures. It uses a signed-in Codex CLI available on `PATH` to research the company, then uses the job description to connect the role to the relevant product or service line. Every classification requires a public source, linked in the job detail. The job detail shows whether the review is pending or unconfirmed. A change to the title, company, or description queues a new review.

To retry pending reviews for a finished run without collecting the jobs again, use:

```sh
venv/bin/python -m scoring.delivery_review --run-id 1
```

The list shows new and explicitly reposted jobs for the selected run. It uses the LinkedIn job ID and identical posting text with matching job metadata to identify repeats. The same listing seen again is always a repeat. A listing with identical text under another address is a repeat only when the earlier posting was captured in the last `duplicate_window_days` days; after that the role counts as advertised again and is shown as a new posting. The Key technologies column shows up to five terms found in the job description.

Open **Admin**, then **Company filters**, to add or remove a company. Captures from blocked companies are hidden and receive a match score of 0. Removing a company restores its earlier scores. Block a company when you know that its roles are unsuitable, for example when all of its roles require security clearance.

Use **Applied** in the **Status** column to hide that posting from the default list, including captures from later runs. Open **Applied jobs** to see marked jobs for the selected date, and use **Undo** to return a posting to the default list.

Use `--score-with-codex` to send the resume text and job descriptions to Codex for matching after company review succeeds. To score a finished run separately, use `venv/bin/python -m scoring.match_review --run-id 2`, replacing `2` with the actual run ID. The collector assigns a score of 0 to jobs requiring security clearance. Place application documents under the same capture ID, for example `local/generated_documents/1/resume.pdf` and `local/generated_documents/1/cover-letter.docx`. Both PDF and DOCX are supported. The PDF is preferred when both versions exist.

## Collection

See the [collection runbook](docs/RUN_LINKEDIN_COLLECTION.md) for browser setup, single-tab runs, full runs and retries.

### Regular and full collection

A run collects in one of two ways, set under `[workflow]` in `config/workflow.toml`:

| Collection | Sources | When |
| --- | --- | --- |
| Regular | `sources`: LinkedIn, SEEK, Indeed and the company career pages | `./start_job.sh`, and every scheduled run that is not a full one |
| Full | The regular sources and `full_sources`: the Chinese community boards and LinkedIn hiring posts | `./start_job.sh --full`, and the scheduled runs listed in `full_runs` (Wednesday and Friday at 13:30) |

The pipeline reads the weekday and time of a scheduled run to choose between the two, so a change to `full_runs` takes effect at the next run. `--source` still selects sources one by one.

## Community job boards

Chinese-language community boards carry postings from local Chinese-owned businesses that rarely reach LinkedIn or SEEK. The pipeline reads four of them in the [full collection](#regular-and-full-collection):

| Source | Board | How it is read |
| --- | --- | --- |
| `yeeyi` | Yeeyi job classifieds, eight cities | Public pages over HTTP |
| `freeoz` | FreeOZ job forum | Public pages over HTTP |
| `oursteps` | Oursteps job forum | Public pages over HTTP, only between 01:00 and 09:00 Sydney time |
| `sydneytoday` | Sydney Today IT and internet categories | A temporary tab in the dedicated Chrome window |

These boards list every kind of work, so only technology roles are captured: a keyword rule reads the title and the board's position name, and leaves out job seekers' posts, training and placement advertisements, likely scams and adult-entertainment advertisements. [The rules](collector/community/screening.py) use keywords and make no model call. A captured posting then goes through the title filter, company review, scoring and documents like any other.

All sources share the same tables. Each job stores its source, and the `job_sources` table gives every source its language, which is how Captured jobs shows the English or the Chinese boards.

A posting that is already stored is not read again, so each run opens only new posts. The posts have no online application form. The description ends with a **Listing details** block that holds the board's own fields: job type, pay, visa requirement and the phone, WeChat and email contacts. Sydney Today hides its contacts behind a button, so those stay on the original posting. When a Chinese posting demands PR or citizenship, the block states it in English so that the citizenship flag applies.

The reader is single-threaded. It follows each site's robots.txt, including crawl delays and visit times, waits at least 2.5 seconds between requests to one site, and stops a board on HTTP 401, 403 or 429 or on a verification page. A board that robots.txt rules out at the time of a run is recorded as skipped. `config/workflow.toml` holds the cities, categories and look-back range under `[community]`.

To read the boards without the rest of the pipeline:

```sh
venv/bin/python -m collector.community --preview            # print the postings, store nothing
venv/bin/python -m collector.community --source yeeyi --days 45
```

The second command stores a longer first range than the daily default. It prints a run ID for each board; review and score a run with `venv/bin/python -m scoring.delivery_review --run-id ID` and `venv/bin/python -m scoring.match_review --run-id ID`.

## Company career pages

Many employers publish their openings on an applicant-tracking platform whose job feed is public. The `careers` source reads those feeds for the companies listed under `[careers]` in `config/workflow.toml`:

| Platform | Feed | Posting address |
| --- | --- | --- |
| `greenhouse` | `boards-api.greenhouse.io/v1/boards/<board>/jobs` | `job-boards.greenhouse.io/<board>/jobs/<id>` |
| `lever` | `api.lever.co/v0/postings/<board>` | `jobs.lever.co/<board>/<id>` |
| `ashby` | `api.ashbyhq.com/posting-api/job-board/<board>` | `jobs.ashbyhq.com/<board>/<id>` |
| `workable` | `apply.workable.com/api/v1/widget/accounts/<board>` | `apply.workable.com/j/<shortcode>` |

One request per company returns every open role with its description. A role is captured when its location is in Australia, its title names a software engineering role and it was first published within `max_age_days`. It then goes through the title filter, company review, scoring and documents like any other posting. The administrator's Sources page links every listed company's career page.

Two kinds of career site have no such feed and are read another way:

| Platform | What is read | Board |
| --- | --- | --- |
| `avature` | The site's public job list, nine roles a page and newest first, until a page holds only roles older than `max_age_days`. The page of a role is opened only when the role is new, in Australia and an engineering role. | The site's address without `https://`, such as `recruitment.macquarie.com/en_US/careers` |
| `tiktok` | The public search of TikTok's career site, which answers with every role of one city and its description. The search does not date a role, so the age limit does not apply. | The site's code for the city; `CT_244` is Sydney |

A posting is given its source from the host of its address, so a new site's host also has to be added to the Company careers row of `public.job_sources` with a migration, as `storage/sql/add_career_site_hosts.sql` does for these two. Macquarie Group's own site is read this way, so a role it advertises only there or on Indeed is still captured. A Chinese bank's Australian site was checked too: Bank of China's "Join Us" page lists no roles, so there is nothing to read.

To add a company, find the platform and board name in the address of its career page and add a line to `companies`. A platform whose robots.txt rules out the reader is not read: SmartRecruiters is one, so companies that use it are not listed. A company whose feed fails is skipped for that run and the others are still read.

## LinkedIn hiring posts

Recruiters and hiring managers often announce a role in an ordinary LinkedIn post instead of a job listing. The `linkedinposts` source runs the post searches under `[linkedinposts]` in `config/workflow.toml`, sorted by latest, through a temporary tab in the dedicated Chrome window, which must be signed in to LinkedIn. It waits at least 20 seconds between searches and stops on a sign-in or verification page.

LinkedIn pauses an account's search ("unusual search traffic") after many searches in a short time: about 25 searches within an hour did it during testing. The source therefore belongs to the [full collection](#regular-and-full-collection) only, which runs twice a week, and each search reads a fixed number of screens. When LinkedIn shows the pause notice the reader stops and nothing is bypassed.

A post is captured when it has hiring wording, names an engineering role and mentions an Australian location. Job seekers' posts, digests of many roles and posts by the authors in `blocked_authors` are left out. [The rules](collector/linkedin_posts.py) use keywords and make no model call, so the title is the role the post names and the company is known only when the author's headline or company page gives it.

A post in the search results carries no address of its own. It is stored under `urn:post:linkedin-posts:<digest of its text>`, so the same advertisement reposted by several pages is stored once, and its **Listing details** block names the author and holds a search for the post. The search quotes a few words that stand together in the post, because a quoted search finds nothing when a link, a hashtag, an emoji or a line break lies between them. A post's page in the Job Library shows the links written in the post first, such as where to apply, then that search as **Find the post on LinkedIn**, then the **Author's page**, which lists the author's recent posts. The search is rebuilt from the stored words each time, so earlier captures get the current one.

```sh
venv/bin/python -m collector.community --source careers --preview
venv/bin/python -m collector.community --source linkedinposts --preview
venv/bin/python -m collector.community --source linkedinposts --days 1   # the past day instead of the past week
```

## Import existing JSONL records

```sh
venv/bin/python linkedin_storage.py --jsonl path/to/archive.jsonl --run-id 1
```

To create a new run for historical data, replace `--run-id` with `--search-url 'LINKEDIN_SEARCH_RESULTS_URL'`. Split files containing multiple search runs before importing. The importer also accepts a single JSON record on standard input.

- `public.linkedin_searches` stores saved searches.
- `public.linkedin_collection_runs` stores each run and the search URL used.
- `public.pipeline_runs` stores one row for each pipeline run, scheduled or started by hand: its status, the outcome of each stage and source, and how many jobs were captured, scored and matched. The Job Library shows these rows on its Pipeline runs page.
- `public.linkedin_jobs` stores job identities and canonical URLs.
- `public.linkedin_job_captures` stores the details for each run. The job identity and capture are written in one transaction. `captured_at` records when the full description was read, and imports retain the original timestamp.


## Application document guidelines

Keep confirmed education, work arrangements and role preferences in the local
`local/resume/applicant_profile.md` file. The application guidance references this file for
eligibility and role screening. Git ignores the profile.

The [application guidance](documents/guidance.py) defines the
eligibility checks, score thresholds, resume editing rules, cover letter
format and delivery checks for preparing application documents. Use the
Markdown resume master (`local/resume/resume_master.md`) as the source of verified bullets
and the confirmed Word resume as the layout template. For each application,
select the strongest evidence for the posting and adapt the wording where the
meaning stays the same. Add newly confirmed responsibilities and corrections
to the matching role in the master. The scoring command also uses
the same Markdown master for resume matching, starting at the Summary section.
On a new checkout, place your private master at `local/resume/resume_master.md` with a `## Summary` heading. Git ignores this file.

Every bullet of the master has a score, so a resume is filled with the strongest ones.
The score adds three parts: the weights of the skills the bullet shows (up to 60), what the
bullet says the applicant did and what came of it (up to 40), and the same weights again for
each of its skills that the posting names (up to 40). Skills do not count the same; the weights
are under `[documents.skill_weights]` in `config/workflow.toml`. List the scores with
`venv/bin/python -m documents.bullet_scores`, or add `--capture 3531` to score for one posting.

The model plans a resume without seeing the page, so the application fits the plan to the
pages itself. It renders the resume and measures the empty space at the foot of each page.
While a page has more than `page_blank_share` left, it adds the highest-scoring unused bullet
of a role on that page, in the master's own wording; when the resume runs past two pages it
removes the lowest-scoring bullet. A bullet scoring under `fill_min_score` is never added
just to fill space. Each run keeps what was added and removed in `fit-<attempt>/changes.json`
beside the plan.

To leave a role out for particular employers, add a line such as
`**Omit for employers:** Example Bank, Example Group` under that role's heading in the master.
Documents for a posting from one of those employers are then planned without the role:
it is removed from the master and from the resume layout for that application only.

For cover letters, map the
posting's main responsibilities and mandatory requirements to verified evidence
before drafting. Use the [Markdown cover letter template](documents/templates/cover_letter.md)
for structure and inspect the rendered one-page DOCX before delivery. The Job
Library serves files placed in the capture's application directory using the
download names specified in the guidance. Collection and scoring do not
generate application documents.

Use **Exclude** in the list or job detail to hide a posting from captured and applied views. Open **Excluded jobs** and select **Restore** to show it again. The job detail also supports **Applied** and **Undo**.

### Applications and outcomes

Open **Applications** in the sidebar to see every job marked as applied. Choose what came of each one: waiting for a reply, recruiter reply, interview, offer or rejected. The same choice appears on an applied job's own page. The page shows reply rates by match score, by source and by company, and counts the applications that have waited more than 14 days. `storage/sql/add_application_outcomes.sql` adds the two columns. Undoing **Applied** also clears the outcome.

Each reply is also kept as an event in `public.application_events`: the confirmation that the application arrived, a recruiter's reply, an interview, an offer or a rejection, with the time it really came. The outcome is the current state and only moves forward, so a recruiter's follow-up after an interview leaves the interview in place; a rejection replaces whatever came before it. An outcome chosen by hand is stored as an event too. The Applications page lists the latest replies, and an applied job's page shows its own.

Replies found in a mailbox are stored from a JSON list with `python -m storage.application_events events.json`. Each item names the job by `job_id` or `capture_id` and gives `kind` (`acknowledged`, `recruiter_call`, `interview`, `offer` or `rejected`), `happened_at` with a UTC offset, and the mailbox's `message_id`; `sender_domain` and `subject` are optional. Reading the same mailbox again stores nothing twice. Only the sender's domain and the subject line are kept, never the message text, and the table is not part of the cloud data sync.

### Run health

The Captured jobs page shows the owner a **Needs attention** notice built from the recent pipeline runs: a run that stopped, a stage that did not finish, a source that failed in its latest runs, and a source that stored nothing in its last six runs after storing jobs before. On macOS a finished run also sends a desktop notification for each problem the run before did not have; set `notify_problems = false` under `[workflow]` to turn that off. Before collection, a tab that Chrome left on its own error page is reloaded so its search page is found again.

### Limited detail

A posting shorter than `thin_posting_length` under `[scoring]` names few requirements, so a strong match on them says less. The card shows **Limited detail** and the displayed score is lowered by `thin_posting_penalty`. The length is counted in UTF-8 bytes, so a Chinese character counts as three letters.

### Job title exclusions

Open **Admin**, then **Title filters**, to add or remove a title keyword or phrase. A guest reads the list from a **Filters** entry and cannot change it. PostgreSQL stores the rules in `public.linkedin_title_blacklist`. The starting rules include intern, internship, graduate, sales and other unrelated titles. New rules match whole words or phrases without regard to case. Collection skips matching titles and continues paginating. The Job Library hides matching captures from the main listing and search, and company research, matching and document generation skip them. Removing a keyword reveals previously captured jobs that meet the other visibility rules.

The Title filters page also lists **Suggested filters**: phrases whose titles were reviewed and scored at least five times, never scored within five points of the visible score and were never applied to. **Add filter** adds the phrase. Nothing is filtered until you add it.

### Workflow prompt files

Scheduled runs read `prompts/daily_job_pipeline.md`. Company review, resume matching and document generation load their prompts from `prompts/` at runtime. See `prompts/README.md` for the file map. Applicant facts stay in `local/resume/`; document evidence and formatting rules stay in `documents/guidance.py`.

### Mandatory citizenship and permanent residency

After creating a new database or upgrading an existing one, apply `storage/sql/add_citizenship_screening.sql`. It adds `citizenship_pr_required`, detects mandatory Australian citizenship/PR restrictions, and backfills existing captures. A database trigger keeps the flag in step with the posting text. `storage/sql/add_citizenship_flag.sql` then removes the zero score this rule first enforced: a flagged posting is scored like any other, the Job Library shows "Citizenship or PR required" on its card, and the document stage leaves it out. `storage/sql/add_permanent_work_rights_screening.sql` extends the detector: a posting that demands permanent work rights, such as "permanent work rights in Australia" or "authorised to work in Australia on a permanent basis", carries the same flag. "Permanent" has to describe the work rights; a permanent role that asks for full or unrestricted work rights is not flagged, because the 485 visa meets those. The rule reflects the confirmed subclass 485 visa. Explicit visa alternatives, optional preferences and unrelated citizenship references do not trigger it. Reapply the migration to refresh the detector and backfill after rule changes. Changing the applicant's residency status requires reviewing this rule.

Run `venv/bin/python -m unittest discover -s tests -p test_citizenship_screening.py -v` against the migrated local database. The tests roll back their attempted updates.

### Pay and level

Each card shows the pay and the level a posting states. Pay comes from the board's pay field, then the title, then the description, and is shortened to a form such as `$120k–$140k`, `$800–$900/day` or `$95–$110/hr`. A figure counts as pay only when it lies in a plausible range for its period and is not a bonus, budget or allowance. Level comes from the job title alone: Junior, Mid, Senior, a span such as Mid–Senior, or Lead for lead, principal and staff roles. `storage/metadata.py` holds both rules, and nothing is stored: the labels are worked out when the page is shown, so earlier captures show them too.

### Cross-platform display deduplication

Apply `storage/sql/add_display_deduplication.sql` after the schema and other migrations. It retains raw captures, records `display_duplicate_of`, and marks equivalent same-day postings from different job identities as duplicates before scoring or generation. Matching requires the same normalized title, company, metro city and complete unique-word vocabulary from a substantial JD. Company legal suffixes, whitespace, a duplicated body and the standard repeated skills heading do not create separate jobs. Different cities, levels and technology versions remain distinct. The earliest eligible capture is retained; search also excludes linked duplicate captures.

Verify with `venv/bin/python -m unittest discover -s tests -p test_display_deduplication.py -v`.

After each collection the pipeline also merges a posting that repeats an earlier listing of another job from the last `duplicate_window_days` days: the same title, no conflicting city, and at least `duplicate_text_share` of the shorter text's sentences in common. Both settings are under `[workflow]`. The window is 7 days and is the same one that applies to listings with identical text: a role listed again later than that is a new posting, which is reviewed, scored and given documents like any other, also when you applied to the earlier listing. The earliest listing that the library shows, or that you marked, stays and its page links to the later ones under **Also listed**. A posting is never merged into a hidden listing, and a job you marked as applied or excluded is never hidden. `venv/bin/python -m workflow.duplicates --days 7` lists the repeats among recent captures, and `--apply` merges them.

### Migration tests

`tests/test_migrations_database.py` starts a temporary PostgreSQL cluster with `initdb`, applies `storage/sql/schema.sql` and every migration, and inserts jobs through the triggers. It never contacts the configured database and is skipped when `initdb` is not installed.

### Live Captured jobs layout

The approved preview is implemented by `web/library_view.py`, `web/library.css` and `web/library.js`. The list uses real capture dates, final scores, delivery models, document links and application status forms. Global keyword search remains server-side; source, minimum-score and 75+ filters narrow the loaded view. Comfortable or compact density is stored as a browser preference. The mobile date selector provides access to the same capture history as the desktop sidebar. Detail and filter pages retain their existing routes and styling.

CSS and JavaScript are served as same-origin assets under the existing security policy; inline scripts/styles are not enabled. Run `venv/bin/python -m unittest discover -s tests -p test_library_view.py -v` for rendering and escaping checks.

## Auditable match requirements

Apply `storage/sql/add_match_breakdown.sql` to an existing database after the
citizenship screening migration. New tables include the `match_breakdown` JSONB
column in the schema; apply the migration to install its invalidation trigger.
The scorer stores JD quotes, required depth, verified resume quotes, evidence
depth and computed item points in this column. The detail page renders a compact dimension/score/evidence table, grouping
technologies by required depth and naming evidenced, partial and unverified skills.

`prompts/resume_matching.md` defines depth interpretation; `scoring/requirements.py`
validates quotes and calculates category-normalized points. A requirement quote may
come from the posting's title or its description. Missing evidence means
that the current master needs confirmation, not that the applicant lacks experience.
The current master remains the sole source of candidate claims.

One posting text keeps one assessment. Two listings with the same title are the
same posting when at least 95% of the shorter listing's sentences appear in the
longer one, so a company introduction or a closing paragraph that only one
listing carries does not separate them. They are scored from the same
requirement list, and a repost or a second listing cannot drift from the first.
A listing that shares 80% to 95% may have reworded a requirement, so it is
assessed on its own text:
the model receives the similar listing's assessment, without the entries this
text cannot quote, and the lines that only this text contains. An assessment
stands for as long as the prompt, the schema and the master it was made from.
When one of them changes, the next score run sends the posting to the model with
its previous assessment, and the model revises only what the change affects.
Add `--fresh` to assess a posting anew without its previous assessment.

To enrich one Sydney capture date without repeating completed ledgers:

```sh
venv/bin/python -m scoring.match_review --date 2026-11-23 --missing-breakdown
```

A date run recalculates eligible scores from the evidence ledger. Screening zeroes,
company/title filters and duplicates remain excluded. Existing generated documents
are preserved. Changes to verified experience require a new score run; use
`--run-id <id> --rescore` (optionally `--capture-id <id>`) after updating the master.
While the prompt and the master are unchanged, a rescore recalculates from the
recorded assessment and makes no model call.

## Local database selection

Ignored `local/database.json` selects the host database `resume_db` on
127.0.0.1:5432 on this machine, which matches the built-in defaults. Project entry
points use it unless their database environment is explicitly overridden. The
Compose database is a separate, optional stack. Dumps taken before each migration
step are kept in ignored `local/backups/`.
See [the migration runbook](docs/CONTAINERS_AND_CLOUD.md) and
[Codex worker integration options](docs/CODEX_WORKERS.md).
