# Job Library access

Open the Compose site at http://localhost:8768. Sign in as `william` with the generated password in ignored local file `local/container_secrets/william_password`. Keep this file private. Initial Compose setup generates the credential and the migration hashes it once. Later deployments preserve the database hash. The password file is mounted only into the migration service.

The **Explore as guest** button starts a session for the built-in `guest` role without a shared password. Guests see the same current capture list layout with company initials and read-only controls. Guest cards link to no real capture, private download, or mutation route. Capture details, private downloads and filters require private-read permission. Application and filter changes require write permission. Sessions expire after eight hours, rotate at sign-in and are revoked at sign-out. Cross-origin POSTs are rejected. William login attempts are limited to five per minute across replicas.

The administrator's **Visitors** page at `/visitors` summarises guest activity for the last 30 days: arrivals at the sign-in page, guest sessions, page views, sample downloads and external referrer hosts. It needs `jobs:private` permission, and guests receive no link to it. Each record holds a daily pseudonym built from the viewer address and browser; the address itself is not stored. Link previews, monitors and scripts are listed but excluded from totals. Records older than 90 days are deleted. The administrator's own activity is not recorded. `storage/sql/add_web_visits.sql` creates the table and `python -m storage.migrate` applies it.

The administrator's **Pipeline runs** page at `/runs` lists the recorded runs, newest first, and `/runs/<id>` shows one run: the outcome of each stage and source, any problem a source reported, and the jobs the run saved with the reason each one is listed or hidden in the Job Library. Both pages need `jobs:private` permission, and guests receive no link to them.

Optional demo downloads use the exact files `local/public_samples/resume.docx` and `local/public_samples/cover-letter.docx`. Add only deliberately sanitised documents. Missing samples are omitted. Private generated files and the resume master are never fallback sources for guest downloads.

Before public deployment, terminate HTTPS at the ingress, set `JOB_SECURE_COOKIE=1`, and give the web server the exact HTTPS browser origin via `PUBLIC_ORIGINS` (override the local Compose environment on the target). Keep the service and database behind private networking and disable caching for authenticated pages and downloads. For public operations, add ingress rate limits and use distinct database credentials for worker and web services. The local Compose stack uses the existing shared limited database login. Access to captured job data remains gated by the web application's database-backed role checks.

HTTP access on the local development ports intentionally allows a non-Secure cookie for loopback development. The migration ledger includes `add_web_auth.sql` and stores the roles, permissions and session records in PostgreSQL.

The native and Compose web entry points use separate session cookie names because browser cookies are scoped to the hostname, not the port. Use the same hostname throughout a signed-in visit.
