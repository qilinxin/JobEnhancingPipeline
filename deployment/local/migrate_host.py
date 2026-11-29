"""Back up host PostgreSQL, restore Compose, verify all rows, then select it locally."""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import subprocess
import sys
from zoneinfo import ZoneInfo

import psycopg
from psycopg import sql

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from storage.postgres import environment_password

TABLES = ("linkedin_searches", "linkedin_collection_runs", "linkedin_jobs", "linkedin_job_captures", "linkedin_company_blacklist", "linkedin_title_blacklist")
SEQUENCES = ("linkedin_searches_id_seq", "linkedin_collection_runs_id_seq", "linkedin_jobs_id_seq", "linkedin_job_captures_id_seq")


def snapshot(conn):
    conn.execute("SET TIME ZONE 'UTC'")
    result = {"tables": {}, "sequences": {}}
    for table in TABLES:
        statement = sql.SQL("SELECT count(*), md5(coalesce(string_agg(md5(to_jsonb(t)::text), '' ORDER BY md5(to_jsonb(t)::text) COLLATE \"C\"), '')) FROM {} t").format(sql.Identifier("public", table))
        count, digest = conn.execute(statement).fetchone()
        result["tables"][table] = {"count": count, "digest": digest}
    for sequence in SEQUENCES:
        result["sequences"][sequence] = list(conn.execute(sql.SQL("SELECT last_value,is_called FROM {}").format(sql.Identifier("public", sequence))).fetchone())
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute", action="store_true", help="Perform backup, restore, verification and local profile cutover.")
    parser.add_argument("--replace-target", action="store_true", help="Allow replacing the container database after its safety backup.")
    args = parser.parse_args()
    source = dict(host=os.environ.get("SOURCE_PGHOST", "127.0.0.1"), port=os.environ.get("SOURCE_PGPORT", "5432"),
                  dbname=os.environ.get("SOURCE_PGDATABASE", "resume_db"), user=os.environ.get("SOURCE_PGUSER", "resume_user"),
                  password=environment_password("SOURCE_PGPASSWORD"), autocommit=True, connect_timeout=5)
    target = dict(host="127.0.0.1", port=os.environ.get("CONTAINER_DB_PORT", "55432"), dbname="resume_db", user="resume_app",
                  password=(ROOT / "local/container_secrets/db_app_password").read_text().strip(), autocommit=True, connect_timeout=5)
    profile = ROOT / "local/database.json"
    if args.execute and profile.exists():
        raise RuntimeError("A local database profile already exists. Do not overwrite an active container database from an older host copy.")
    with psycopg.connect(**source) as conn:
        unfinished = conn.execute("SELECT count(*) FROM linkedin_collection_runs WHERE status='running'").fetchone()[0]
        if unfinished:
            raise RuntimeError("Finish or investigate running collection batches before migrating.")
        before = snapshot(conn)
    print("Source row counts:", {name: value["count"] for name, value in before["tables"].items()}, flush=True)
    if not args.execute:
        print("Inspection only. Use --execute --replace-target after stopping writers.")
        return
    if not args.replace_target:
        raise RuntimeError("--replace-target is required to replace the container database.")
    os.umask(0o077)
    stamp = datetime.now(ZoneInfo("Australia/Sydney")).strftime("%Y%m%d-%H%M%S")
    backup = ROOT / "local/backups" / ("host-before-container-" + stamp + ".dump")
    backup.parent.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env.pop("PGPASSWORD", None)
    if source["password"] is not None:
        env["PGPASSWORD"] = source["password"]
    with backup.open("xb") as stream:
        subprocess.run(["pg_dump", "-h", source["host"], "-p", str(source["port"]), "-U", source["user"], "-d", source["dbname"], "-Fc", "--no-owner", "--no-privileges"], env=env, stdout=stream, check=True)
    subprocess.run([str(ROOT / "start_container.sh"), "services", "restore", str(backup), "--replace", "--adopt-current-schema"], cwd=ROOT, check=True)
    with psycopg.connect(**target) as conn:
        after = snapshot(conn)
    with psycopg.connect(**source) as conn:
        source_after = snapshot(conn)
    report = ROOT / "local/backups" / ("migration-verification-" + stamp + ".json")
    report.write_text(json.dumps({"source": before, "container": after, "equal": before == after and before == source_after, "backup": str(backup)}, indent=2) + "\n")
    if before != after or before != source_after:
        raise RuntimeError("Source/container rows or sequences differ; cutover was not activated. Inspect the private verification report.")
    selected = {"host": "127.0.0.1", "port": str(target["port"]), "dbname": "resume_db", "user": "resume_app",
                "password_file": "local/container_secrets/db_app_password"}
    with profile.open("x") as stream:
        stream.write(json.dumps(selected, indent=2) + "\n")
    print("Verified all table hashes and identity sequences. Container database selected for local project connections.")
    print("Host database retained unchanged. Backup:", backup)
    print("Private verification report:", report)


if __name__ == "__main__":
    main()
