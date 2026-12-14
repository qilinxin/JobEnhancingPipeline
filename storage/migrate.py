"""Initialize or migrate the current schema and provision a limited app login."""
import hashlib
import argparse
import os
from pathlib import Path
import re

from psycopg import sql
from storage.passwords import hash_password
from storage.postgres import connect, environment_password

ROOT = Path(__file__).resolve().parent / "sql"
RUNTIME_TABLES = ("linkedin_searches", "linkedin_collection_runs", "linkedin_jobs",
                  "linkedin_job_captures", "linkedin_company_blacklist", "linkedin_title_blacklist")
LEGACY_MIGRATIONS = ("add_title_blacklist.sql", "add_citizenship_screening.sql",
              "add_display_deduplication.sql", "add_match_breakdown.sql")
MIGRATIONS = (*LEGACY_MIGRATIONS, "add_web_auth.sql", "add_web_visits.sql", "add_pipeline_runs.sql",
              "add_citizenship_flag.sql", "add_permanent_work_rights_screening.sql",
              "add_job_sources.sql", "split_posting_headers.sql", "add_job_source_links.sql",
              "fix_job_source_lookup.sql",
              "add_company_careers_source.sql", "add_linkedin_posts_source.sql",
              "add_application_outcomes.sql", "add_application_events.sql",
              "add_career_site_hosts.sql")


def migration_body(body):
    """Remove only the outer transaction, preserving PL/pgSQL blocks."""
    body = re.sub(r"(?is)^(\s*(?:--[^\n]*(?:\n|$)\s*)*)BEGIN;", r"\1", body, count=1)
    return re.sub(r"(?is)COMMIT;\s*$", "", body)


def apply(conn, filename):
    body = (ROOT / filename).read_text(encoding="utf-8")
    checksum = hashlib.sha256(body.encode()).hexdigest()
    previous = conn.execute("SELECT checksum FROM public.job_schema_migrations WHERE version=%s", (filename,)).fetchone()
    if previous:
        if previous[0] != checksum:
            raise RuntimeError(f"Applied migration changed: {filename}. Add a new migration instead.")
        return
    # Existing SQL files have outer transactions; keep the SQL and ledger atomic.
    body = migration_body(body)
    with conn.transaction():
        conn.execute(body)
        conn.execute("INSERT INTO public.job_schema_migrations(version,checksum) VALUES (%s,%s)", (filename, checksum))
    print(f"Applied {filename}", flush=True)


def provision_login(conn, username, password):
    """Create the limited application login, or refresh the password of an existing limited one."""
    elevated = conn.execute("SELECT rolsuper OR rolcreatedb OR rolcreaterole FROM pg_roles WHERE rolname=%s", (username,)).fetchone()
    if elevated is None:
        conn.execute(sql.SQL("CREATE ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD {}").format(sql.Identifier(username), sql.Literal(password)))
        return
    if elevated[0]:
        raise RuntimeError("The application login has administrator attributes. Remove them before migrating.")
    # A managed database administrator cannot restate SUPERUSER attributes, so they are checked above instead.
    conn.execute(sql.SQL("ALTER ROLE {} LOGIN PASSWORD {}").format(sql.Identifier(username), sql.Literal(password)))


def adopt_current_schema(conn):
    """Record an exact already-installed schema without rerunning data backfills."""
    if conn.execute("SELECT count(*) FROM public.job_schema_migrations").fetchone()[0]:
        raise RuntimeError("Schema adoption requires an archive without a migration ledger. Use normal restore for container archives.")
    required = {"citizenship_pr_required", "display_identity", "display_duplicate_of", "match_breakdown"}
    columns = {row[0] for row in conn.execute("SELECT column_name FROM information_schema.columns WHERE table_schema='public' AND table_name='linkedin_job_captures'")}
    if not required <= columns or conn.execute("SELECT to_regclass('public.linkedin_title_blacklist')").fetchone()[0] is None:
        raise RuntimeError("The imported schema is not the complete current schema.")
    expected_triggers = {"enforce_citizenship_pr_score", "suppress_display_duplicate", "invalidate_match_breakdown"}
    triggers = {row[0] for row in conn.execute("SELECT tgname FROM pg_trigger WHERE tgrelid='public.linkedin_job_captures'::regclass AND NOT tgisinternal AND tgenabled='O'")}
    if not expected_triggers <= triggers:
        raise RuntimeError("Current screening and invalidation triggers are required for adoption.")
    for filename in LEGACY_MIGRATIONS:
        text = (ROOT / filename).read_text(encoding="utf-8")
        for name, body in re.findall(r"CREATE OR REPLACE FUNCTION public\.(\w+)\(.*?\).*?AS\s*\$\$(.*?)\$\$;", text, re.S | re.I):
            installed = conn.execute("SELECT prosrc FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='public' AND p.proname=%s", (name,)).fetchall()
            if len(installed) != 1 or installed[0][0].strip() != body.strip():
                raise RuntimeError(f"Installed function does not match the current migration: {name}")
    with conn.transaction():
        for filename in LEGACY_MIGRATIONS:
            digest = hashlib.sha256((ROOT / filename).read_bytes()).hexdigest()
            conn.execute("INSERT INTO public.job_schema_migrations(version,checksum) VALUES (%s,%s)", (filename, digest))
    print("Adopted the verified current schema without rewriting imported rows.", flush=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--adopt-current-schema", action="store_true", help="Verify and baseline a current host archive without rewriting its rows.")
    args = parser.parse_args(argv)
    username = os.environ.get("APP_DB_USER", "resume_app")
    password = environment_password("APP_DB_PASSWORD")
    if not password or not os.environ.get("PGHOST"):
        raise RuntimeError("Explicit PGHOST and APP_DB_PASSWORD_FILE or APP_DB_PASSWORD are required before migrations.")
    with connect() as conn:
        conn.execute("SELECT pg_advisory_lock(7348912)")
        conn.execute("CREATE TABLE IF NOT EXISTS public.job_schema_migrations (version text PRIMARY KEY, checksum text NOT NULL, applied_at timestamptz NOT NULL DEFAULT now())")
        if conn.execute("SELECT to_regclass('public.linkedin_searches')").fetchone()[0] is None:
            apply(conn, "schema.sql")
        # Current local database snapshots and fresh schemas are supported.
        # Older installations must first apply their documented legacy migrations.
        required = {"match_score", "company_blacklisted", "clearance_required", "capture_kind", "key_technologies"}
        columns = {row[0] for row in conn.execute("SELECT column_name FROM information_schema.columns WHERE table_schema='public' AND table_name='linkedin_job_captures'")}
        if not required <= columns:
            raise RuntimeError("Legacy schema detected. Apply the README legacy migrations before using this runner.")
        if args.adopt_current_schema:
            adopt_current_schema(conn)
        for filename in MIGRATIONS:
            apply(conn, filename)
        if username == conn.execute("SELECT current_user").fetchone()[0] or username == "postgres":
            raise RuntimeError("The application login must differ from the migration administrator.")
        with conn.transaction():
            provision_login(conn, username, password)
            conn.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(sql.Identifier(os.environ.get("PGDATABASE", "resume_db")), sql.Identifier(username)))
            conn.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(sql.Identifier(username)))
            conn.execute(sql.SQL("REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {}").format(sql.Identifier(username)))
            conn.execute(sql.SQL("REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM {}").format(sql.Identifier(username)))
            for table in RUNTIME_TABLES:
                conn.execute(sql.SQL("GRANT SELECT, INSERT, UPDATE, DELETE ON {} TO {}").format(sql.Identifier("public", table), sql.Identifier(username)))
            for table, privileges in {
                "web_users": "SELECT", "web_permissions": "SELECT",
                "web_sessions": "SELECT, INSERT, DELETE",
                "web_login_attempts": "SELECT, INSERT, UPDATE",
                "web_visits": "SELECT, INSERT, DELETE",
                "pipeline_runs": "SELECT, INSERT, UPDATE",
                "job_sources": "SELECT",
                "application_events": "SELECT, INSERT",
            }.items():
                conn.execute(sql.SQL("GRANT " + privileges + " ON {} TO {}").format(
                    sql.Identifier("public", table), sql.Identifier(username)))
            admin_password = environment_password("JOB_ADMIN_PASSWORD")
            if admin_password:
                if len(admin_password) < 16:
                    raise ValueError("The administrator password must contain at least 16 characters.")
                if conn.execute("SELECT password_hash IS NULL FROM public.web_users WHERE username='william'").fetchone()[0]:
                    conn.execute("UPDATE public.web_users SET password_hash=%s WHERE username='william'",
                                 (hash_password(admin_password),))
            for table in RUNTIME_TABLES[:4]:
                sequence = conn.execute("SELECT pg_get_serial_sequence(%s,'id')", ("public." + table,)).fetchone()[0]
                if sequence:
                    conn.execute(sql.SQL("GRANT USAGE, SELECT ON SEQUENCE {} TO {}").format(sql.Identifier(*sequence.split(".", 1)), sql.Identifier(username)))
        print("Database migrations and application permissions are ready.", flush=True)


if __name__ == "__main__":
    main()
