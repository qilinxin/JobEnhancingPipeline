"""Initialize or migrate the current schema and provision a limited app login."""
import hashlib
import os
from pathlib import Path
import re

from psycopg import sql
from storage.postgres import connect, environment_password

ROOT = Path(__file__).resolve().parent / "sql"
RUNTIME_TABLES = ("linkedin_searches", "linkedin_collection_runs", "linkedin_jobs",
                  "linkedin_job_captures", "linkedin_company_blacklist", "linkedin_title_blacklist")
MIGRATIONS = ("add_title_blacklist.sql", "add_citizenship_screening.sql",
              "add_display_deduplication.sql", "add_match_breakdown.sql")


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


def main():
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
        for filename in MIGRATIONS:
            apply(conn, filename)
        if username == conn.execute("SELECT current_user").fetchone()[0] or username == "postgres":
            raise RuntimeError("The application login must differ from the migration administrator.")
        with conn.transaction():
            exists = conn.execute("SELECT 1 FROM pg_roles WHERE rolname=%s", (username,)).fetchone()
            command = "ALTER ROLE" if exists else "CREATE ROLE"
            conn.execute(sql.SQL(command + " {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD {}").format(sql.Identifier(username), sql.Literal(password)))
            conn.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(sql.Identifier(os.environ.get("PGDATABASE", "resume_db")), sql.Identifier(username)))
            conn.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(sql.Identifier(username)))
            conn.execute(sql.SQL("REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {}").format(sql.Identifier(username)))
            conn.execute(sql.SQL("REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM {}").format(sql.Identifier(username)))
            for table in RUNTIME_TABLES:
                conn.execute(sql.SQL("GRANT SELECT, INSERT, UPDATE, DELETE ON {} TO {}").format(sql.Identifier("public", table), sql.Identifier(username)))
            for table in RUNTIME_TABLES[:4]:
                sequence = conn.execute("SELECT pg_get_serial_sequence(%s,'id')", ("public." + table,)).fetchone()[0]
                if sequence:
                    conn.execute(sql.SQL("GRANT USAGE, SELECT ON SEQUENCE {} TO {}").format(sql.Identifier(*sequence.split(".", 1)), sql.Identifier(username)))
        print("Database migrations and application permissions are ready.", flush=True)


if __name__ == "__main__":
    main()
