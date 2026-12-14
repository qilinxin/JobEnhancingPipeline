# Changelog

Generated from `core/releases.py`; edit that file and run `python -m core.releases > CHANGELOG.md`.

## 2.x: Community sources

### 2.12 (2026-12-14): Career sites of Macquarie and TikTok

- Company career pages can read a career site on Avature, which lists roles on pages with the newest first. Macquarie Group is the first: its list is read back to the oldest posting still wanted, and only a new engineering role in Australia has its page opened.
- TikTok's own career site is read through its public search, one request for the roles in Sydney.
- OKX joins the companies read from Greenhouse.
- A posting from either site is stored under the Company careers source.

### 2.11 (2026-12-14): Reply history, scored bullets and fitted pages

- Every bullet of the master resume has a score: the weights of the skills it shows, what it says was done, and the skills the posting names. The weights are settings in config/workflow.toml, because skills do not count the same.
- A resume is fitted to its pages. The application measures the empty space at the foot of each rendered page, adds the highest-scoring unused bullets while a page has room, and removes the lowest-scoring ones when the resume runs past two pages.
- Each reply about an application is kept as an event with its date. The job page shows the history, and Applications lists the latest replies.
- Company filters and Title filters are tabs under Admin. A guest reads the title filters from Filters, and tests check that a guest is refused every private page and form.
- The page of a LinkedIn hiring post links the addresses in the post, a search that finds the post again and the author's page.

### 2.10 (2026-12-14): Outcomes, alerts and sharper screening

- Applications is a new page: each job applied to records a recruiter call, interview, offer or rejection, and the page shows reply rates by match score, source and company.
- Captured jobs shows what the recent runs left wrong, such as a source that keeps failing or has gone quiet, and a finished run sends a desktop notification for each new problem. A search tab left on a browser error page is reloaded before collection.
- A posting that asks for a clearance the applicant must already hold is treated as requiring clearance. A posting with little text is marked Limited detail and its displayed score is lowered.
- A posting that repeats an earlier listing of another job, on another board or another day, is kept as that listing's duplicate, and the earlier listing's page links to it.
- Title filters suggests phrases whose titles were scored several times without one reaching the library, each with a button that adds the filter.
- When the configured assistant fails or reaches its usage limit, the request goes to the fallback assistant named in config/workflow.toml.
- The tests apply the schema and every migration to a throwaway PostgreSQL cluster.

### 2.9 (2026-12-14): Regular and full collection

- A regular collection reads LinkedIn, SEEK, Indeed and the company career pages. A full collection also reads the Chinese community boards and LinkedIn hiring posts.
- Scheduled runs are regular, except on Wednesday and Friday at 13:30, when they are full. ./start_job.sh --full starts a full collection by hand.
- LinkedIn hiring posts are read for the past week with a fixed number of screens per search, and the regular LinkedIn reader waits longer between postings.

### 2.8 (2026-12-14): LinkedIn hiring posts

- Hiring posts on LinkedIn can be read as a source: post searches for the large Australian cities, sorted by latest, are read through a temporary tab in the dedicated Chrome window.
- LinkedIn pauses an account's search after many searches in a short time, so the source is not read every day and the reader stops at that notice.
- A post is captured when it announces an engineering role in Australia. Job seekers' posts and digests of many roles are left out.
- A post has no address of its own, so its description names the author and holds a search that finds it again; the same advertisement reposted by several pages is stored once.

### 2.7 (2026-12-14): Company career pages

- Engineering roles in Australia are read from the public job feeds behind company career pages on Greenhouse, Lever, Ashby and Workable.
- The companies are listed in config/workflow.toml, and the Sources page links each company's career page.
- Postings stored since version 2.3 were all given the first source; each now has the source its address names.

### 2.6 (2026-12-13): Requirements stated in the title

- A requirement may quote the posting's title as well as its description, so a short post that names the role only in its title can be scored.

### 2.5 (2026-12-13): Several days in one list

- Captured jobs can show one capture day or the 3 or 7 days up to it, with each job listed once.
- The choice stays in place across capture dates, source languages and status changes.

### 2.4 (2026-12-13): Shorter sidebar

- Pipeline runs, Sources and Visitors share one Admin entry and switch by tabs on the page.
- The sidebar no longer repeats the board links that the Sources page holds.

### 2.3 (2026-12-13): Sources page

- The administrator's Sources page lists every board with a link to its job listings.

### 2.2 (2026-12-13): Sources stored with each job

- Each job stores its source, and the job_sources table gives every source its language.
- Captured jobs reads that table to show the English or the Chinese boards.
- Every capture keeps its company and location in their own columns; earlier LinkedIn captures were split.

### 2.1 (2026-12-13): English and Chinese source views

- Captured jobs can show every source, the English job boards or the Chinese community boards.
- The choice stays in place across capture dates, search and status changes.

### 2.0 (2026-12-13): Chinese community job boards

- Yeeyi, FreeOZ, Oursteps and Sydney Today are pipeline sources next to LinkedIn, SEEK and Indeed.
- Only technology roles are captured. Job seekers' posts, training and placement advertisements and likely scams are left out.
- Each community posting ends with a Listing details block that holds its pay, visa requirement and contact details.
- The reader follows each site's robots.txt, spaces its requests and does not open a stored or rejected post again.
- The Job Library shows its version and these release notes.

## 1.x: After the AWS release

### 1.5 (2026-12-12): Permanent work rights

- Postings that require permanent work rights carry the citizenship or PR flag.
- The host database is documented as the primary.

### 1.4 (2026-12-06): Custom domain and two daily runs

- The HTTPS stack can serve a custom domain.
- The scheduled pipeline runs at 07:00 and 13:30 Sydney time.

### 1.3 (2026-12-04): Steadier scoring and posting flags

- Java counts as core whenever a posting accepts it or its title names it.
- One posting text keeps one assessment, shared between listings that match 95% of their sentences.
- Citizenship or PR postings are flagged instead of scored zero, and cards show pay and level.

### 1.2 (2026-12-02): Pipeline run pages

- The Job Library lists every pipeline run with its stages, sources and saved jobs.
- A role can be left out of documents for the employers the resume master names.

### 1.1 (2026-11-30): Run records and model providers

- Every pipeline run is recorded in the database.
- Model calls run through Codex, Claude or a chat session.
- A task refreshes the AWS job data from the host database.

### 1.0 (2026-11-29): AWS release

- The Job Library is released on AWS Fargate behind CloudFront, with a guest preview of sample roles.
- Build and runtime prompts are documented for each module.

## 0.x: Beta, before the AWS release

### 0.7 (2026-11-29): Release preparation

- Project packages import in one direction, and one command prepares the host.
- An administrator page shows guest visitor statistics.
- Migrations can be repeated on a managed database.

### 0.6 (2026-11-27): Technical-fit scoring and checked documents

- Scoring gives priority to technical fit and penalises substitute stacks and core gaps.
- The scheduler can run the pipeline on the host.
- Document rendering is selected and verified before plans are requested.

### 0.5 (2026-11-24): Workers, sign-in and AWS templates

- The pipeline runs in container workers on a daily schedule.
- The Job Library has administrator and guest access, with scored sample roles and sample documents.
- CloudFormation templates define the AWS network, database, worker and web service.

### 0.4 (2026-11-23): New Job Library and auditable scores

- The Job Library uses the approved Captured jobs layout.
- Collection, scoring and documents form one modular pipeline.
- Match scores are stored and shown with requirement-level evidence.
- A Docker Compose stack runs the web app and database.

### 0.3 (2026-11-21): Resume master and screening

- Matching and application guidance use the resume master.
- Equivalent postings from different job boards are recognised as one.
- Security clearance and citizenship or PR requirements are screened.

### 0.2 (2026-11-13): More boards and document guidelines

- SEEK and Indeed are collected next to LinkedIn, with full SEEK pagination.
- Matching weighs Java alignment and skill depth.
- Resume and cover letter guidelines are defined, and jobs can be excluded or marked applied.

### 0.1 (2026-11-11): First build

- LinkedIn collection and a local Job Library.
