# Local containers and cloud deployment

## Current delivery

The local web service and an independent PostgreSQL 17 database run through
Docker Compose. A one-shot migration service initializes the schema and creates
a non-superuser application login. The web service waits for a healthy database
and successful migrations, then serves its own database-backed health endpoint.

Use the project launcher so Compose receives the host UID/GID needed to read
existing private document files. The application image defaults to UID 10001;
local Compose uses the invoking user's UID/GID without making those files public.
Run the local launcher as a regular user, not root.

```sh
./start_container.sh services up
./start_container.sh services status
./start_container.sh services logs web
./start_container.sh services down
```

Open http://127.0.0.1:8768. The database is reachable only on the host loopback at
127.0.0.1:55432. The existing host services at 8765 and 5432 are unaffected.
Override ports with `CONTAINER_WEB_PORT` and `CONTAINER_DB_PORT` when necessary.
`down` preserves the named database volume. Do not remove the volume to upgrade.
A fresh container database starts empty; no existing host data is migrated
implicitly. On this machine the data has since been returned to the host: ignored
`local/database.json` selects the host database `resume_db` on 127.0.0.1:5432, and the
container database is not the default. Document downloads become available after importing captures whose
IDs correspond to files in `local/generated_documents/`.

## Components and local dependencies

- Web: `python -m web.app`; container-ready with configurable bind address and
  explicit trusted public origins for the published port. `/healthz` verifies
  database access and table permissions.
- Database: PostgreSQL 17, named volume, admin credentials used only by database
  initialization/migrations. The web role cannot create databases or roles and
  cannot write the migration ledger. Table and sequence grants are restricted
  to the current job/collection/filter tables, not future private applicant tables.
- Collection: the `browser` service runs persistent Chromium; the `worker` service drives it over internal CDP. Public LinkedIn pages are supported where accessible, and login UI is available locally. Indeed may still return 403.
- Company research/scoring: pinned Linux Codex CLI runs in the worker with dedicated runtime authentication and existing scoring contracts.
- Document generation: structured content planning, template editing, LibreOffice/Poppler rendering and model page-image checks run in the worker. See `CODEX_WORKERS.md` for full startup and verification commands.
- Applicant data: still in ignored `local/resume/`; it has not moved to the
  database. Generated documents are mounted read-only into the web container.
- Scheduling: `./start_container.sh worker up` starts the Compose scheduler for the two daily Sydney time slots.

## Credentials and image contents

`services up` creates two random credential files in ignored
`local/container_secrets/`, preserving existing files on repeated runs. The
parent directory is owner-only (0700). Files are read-only (0444) so file-backed
Compose secrets can be read by the non-root container UID; other host users
cannot traverse the private parent directory. Each service receives only its
required secret files. Values are not printed or passed as command arguments.
Do not delete or regenerate credential files for an initialized database;
password rotation requires updating the database login too.

The Docker build context excludes `local/`, credentials, virtual environments,
Git history, documents and image files. Dockerfile COPY statements allow only
source/configuration directories. The web root filesystem is read-only, Linux
capabilities are dropped, and published ports bind to loopback. The image pins
Python package versions in `deployment/docker/requirements.lock`; refresh that
file from a clean dependency resolution when deliberately upgrading. Base-image
patch tags remain mutable; record immutable image digests before production.

This remains a local single-user service without login authentication. Loopback
publishing is intentional; do not expose it publicly before completing the cloud
access-control work below. The source guidance currently includes applicant name
and work-rights constants; separate those from the public runtime configuration
before distributing a general-purpose hosted application.

## Database initialization and upgrades

`storage.migrate` supports a fresh database and snapshots of the current schema.
It applies `schema.sql` only when the core tables do not exist, then installs the
current title-filter, citizenship, display-deduplication and match-ledger rules.
A checksum ledger prevents silently changing already applied migration files.
Older database versions must first apply their documented legacy migrations.

The migration service has admin credentials; the web service receives only its
application credentials. Recreate/restart the migration service when adding an
upgrade. Changing a migration that is already recorded will stop the upgrade;
add a new file and register it in `storage/migrate.py` instead.

## Backup and restore

```sh
# Back up the separate container database to ignored local/backups/.
./start_container.sh services backup

# Export the existing host database without changing it.
pg_dump -h localhost -p 5432 -U resume_user -d resume_db \
  -Fc --no-owner --no-privileges -f local/backups/host-resume-db.dump

# Replace only the container database after taking an automatic safety backup.
./start_container.sh services restore local/backups/host-resume-db.dump --replace --adopt-current-schema
```

Use only trusted PostgreSQL archives. The host-archive command above is for the
initial cutover only; never replace newer container work with the frozen host
copy. Use normal restore without adoption for container-generated archives. The restore operation stops the container
web service, recreates only the Compose `db` database and restores its archive, and reruns migration/permission
setup before starting the web service. It never targets host PostgreSQL. If a
restore fails, the safety backup remains in `local/backups/`; restore that file
with the same command to recover. Back up `local/` separately because database
archives do not contain document files, applicant templates or browser sessions.

## Host workers with the container database

After importing a host snapshot, a manually invoked host pipeline can use the
container database while retaining host browser/Codex/rendering dependencies:

```sh
PGHOST=127.0.0.1 PGPORT=55432 PGDATABASE=resume_db PGUSER=resume_app \
PGPASSWORD_FILE="$PWD/local/container_secrets/db_app_password" \
./start_job.sh --source linkedin --source seek --min-score 75
```

The explicit environment form is optional after the local profile is selected.
Existing schedule times and prompts are unchanged; project connections follow
the profile unless the caller explicitly overrides its database settings.

## AWS work remaining

1. Validate this local deployment and backup/restore process against a copy of
   representative data. Decide the initial cloud scope and estimate its cost.
2. Replace local-only HTTP serving with a production serving/access strategy;
   add authentication, authorization, HTTPS, trusted origins and restricted ingress.
3. Parameterize private applicant facts and decide whether to store versioned
   master/profile content in PostgreSQL. Define retention and access separately.
4. Provision private database/storage, runtime secrets and least-privilege IAM;
   migrate a backed-up copy and verify document storage and download permissions.
5. Deploy web separately from job workers, with health checks, structured logs,
   metrics, alerts and a tested rollback. Do not assume browser sessions or local
   Codex authentication can be copied into a cloud image unchanged.
6. Move workers incrementally, preserving run locks, retries and completed
   results; establish CI/CD and approved scheduling for the chosen cloud runtime.

No AWS resources are created by this setup. No cloud completion is claimed.

References: [Compose startup ordering](https://docs.docker.com/compose/how-tos/startup-order/),
[official PostgreSQL image](https://hub.docker.com/_/postgres).

## Release a new web version to AWS

The public demo runs the web image on ECS Fargate in `ap-southeast-2`. Stack names start with `job-enhancing-`. Sign in with `aws login` first.

1. Build the web image for ARM64, then add the guest sample documents. The plain image excludes them, and guest downloads fail without this layer.

   ```sh
   REPO=<account>.dkr.ecr.ap-southeast-2.amazonaws.com/<web repository>
   SHA=$(git rev-parse --short HEAD)
   docker build --platform linux/arm64 -t "$REPO:web-$SHA" .
   docker build --platform linux/arm64 --build-arg BASE="$REPO:web-$SHA" \
     -f deployment/aws/portfolio.Dockerfile -t "$REPO:portfolio-$SHA" local/public_samples
   ```

2. Sign Docker in to ECR and push `portfolio-$SHA`.
3. When the release adds a migration, update the `job-enhancing-import` stack with `deployment/aws/import.yaml` and the new `WebImage`, then run the `job-enhancing-migrate` task in the web service's subnet and security group. Its log must end with `Database migrations and application permissions are ready.` Never run `job-enhancing-import` again: that task restores the database from an archive.
4. Update the `job-enhancing-web` stack with the new `ImageUri` and keep the other parameters. Review the change set first; it should modify only `WebTask` and `WebService`.
5. Check `/healthz`, the sign-in page, a guest session and a sample download on the public address.

The service starts the new task before stopping the old one, and its deployment circuit breaker rolls back a task that fails health checks. To roll back by hand, update the web stack with the previous image tag.

## Serve the demo on a custom domain

The `job-enhancing-https` stack (`deployment/aws/https.yaml`) takes two optional parameters. Leave both empty to serve only the CloudFront address.

1. Request an ACM certificate for the domain in `us-east-1`, the region CloudFront reads certificates from, and validate it.
2. Update the `job-enhancing-https` stack with `DomainName` and `CertificateArn`. The distribution gains the alias and serves that certificate with SNI and TLS 1.2 or later.
3. Point the domain's DNS record at the distribution's CloudFront address.
4. Update the `job-enhancing-web` stack so its `PublicOrigin` parameter equals the `PublicOrigin` output of the HTTPS stack, which lists both addresses separated by a comma.

Step 4 is required. The web service rejects sign-in and other form requests whose `Origin` header is not listed, so a domain missing from `PublicOrigin` shows pages but answers sign-in with "The browser blocked this sign-in request."

## Refresh the AWS job data from the host database

The `job-enhancing-sync` task replaces the six job data tables in the cloud database with the host's current contents. Accounts, sessions, visitor statistics and the migration ledger stay as they are. Generated resumes and cover letters are files on the host and are not copied.

1. Take a manual RDS snapshot so the previous state can be restored.
2. Dump the job data tables only, and upload the archive as `sync.dump` to the `ArchiveBucket` of the `job-enhancing-import` stack. The bucket deletes it after two days.

   ```sh
   pg_dump -h 127.0.0.1 -U resume_user -d resume_db -Fc --data-only --no-owner --no-privileges \
     -t linkedin_searches -t linkedin_collection_runs -t linkedin_jobs -t linkedin_job_captures \
     -t linkedin_company_blacklist -t linkedin_title_blacklist -f sync.dump
   ```

3. Run the `job-enhancing-sync` task in the web service's subnet and security group. Its log prints the row counts before and after and ends with `Job data sync finished.`

The load runs in one transaction with the row triggers on those tables switched off, because the duplicate trigger would otherwise recompute stored links. A failed load leaves the cloud data unchanged. Both databases must be on the same migrations; run `job-enhancing-migrate` first when the host is ahead. The `job_sources` table is filled by its migration and is not part of the sync.

## Verification

Run `python3 deployment/local/smoke.py` against the running stack. It creates and
removes its own synthetic capture, checks form actions through the published
port, rejects an untrusted origin, checks application permissions and document
readability, restarts the database and verifies persistence. On a database
containing only that synthetic capture it also exercises backup/restore; it
skips the replacement test if other captures exist. This test never targets
the host database or calls Codex or a job board.

The initial setup was verified with Docker Engine 29.9.3 and Compose 5.7.0,
including a fresh schema, repeat migration runs, backup/restore, private
document access under the local UID, and the existing 24 Python tests.

## Verified host migration and local default

Inspect with `venv/bin/python deployment/local/migrate_host.py`. For the initial
cutover, stop native web/pipeline writers and use
`venv/bin/python deployment/local/migrate_host.py --execute --replace-target`.
The script backs up the host, restores only Compose, compares every source table
using canonical JSONB row hashes with C collation and compares identity sequences,
checks the host has not changed, then writes ignored `local/database.json`. It
refuses to overwrite an existing deployment profile to avoid replacing newer
container data with a stale host copy.

Current host archives already include the screening/deduplication functions. The
explicit `--adopt-current-schema` restore option verifies their exact bodies,
required columns and enabled triggers before recording migration baselines,
without rerunning data backfills. Standard container archives use normal restore.
Restore recreates only the container database after its safety backup so an old
archive cannot accidentally inherit migration history from the replaced target.

Project connections use environment variables first, then the local profile, then
legacy defaults. When an explicit host/port/account differs from the profile, its
saved password is not reused; supply matching credentials explicitly if needed.
Docker containers have explicit service settings and do not mount this profile.
Host workers and newly started native web processes use it automatically. Restart
older native processes after cutover. The collector launcher checks the effective
profile port and does not try to start host PostgreSQL to repair a stopped
container database. When the profile selects the container database, start
Docker/Compose before running the pipeline.

This machine has since returned to the host database. The profile selects
`resume_db` on 127.0.0.1:5432, which holds the data restored from the container on
26 November 2026 and everything written since. The pre-migration copy of
`resume_db` was dropped on 8 December 2026 after a dump to ignored `local/backups/`;
restore that dump into a separately named database if it is ever needed. To move
to the container again, stop writers, export the host database and restore it into
Compose before changing the profile.
See `docs/CODEX_WORKERS.md` for future container CLI/API integration choices.
