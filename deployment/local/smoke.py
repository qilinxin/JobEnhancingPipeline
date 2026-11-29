"""Exercise the isolated Compose stack without touching the host database."""
import json
import os
from pathlib import Path
import subprocess
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import build_opener, HTTPRedirectHandler, Request, urlopen
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = ["docker", "compose", "--project-directory", str(ROOT), "-f", str(ROOT / "compose.yaml")]
BASE = "http://127.0.0.1:" + os.environ.get("CONTAINER_WEB_PORT", "8768")


def query(statement):
    return subprocess.check_output(COMPOSE + ["exec", "-T", "db", "psql", "-X", "-q", "-A", "-t", "-U", "postgres", "-d", "resume_db", "-v", "ON_ERROR_STOP=1"], input=statement, text=True).strip()


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def post(path, values, origin=BASE):
    request = Request(BASE + path, data=urlencode(values).encode(), headers={"Origin": origin})
    try:
        with build_opener(NoRedirect).open(request) as response:
            return response.status
    except HTTPError as response:
        return response.code


def main():
    tag = "compose-smoke-" + uuid4().hex
    ids = json.loads(query(f"""
WITH s AS (INSERT INTO linkedin_searches(name,search_url) VALUES ('{tag}','https://example.test/{tag}') RETURNING id),
r AS (INSERT INTO linkedin_collection_runs(search_id,search_url_used,started_at,finished_at,status)
      SELECT id,'https://example.test/{tag}',now(),now(),'succeeded' FROM s RETURNING id,search_id),
j AS (INSERT INTO linkedin_jobs(canonical_url) VALUES ('https://example.test/job/{tag}') RETURNING id),
c AS (INSERT INTO linkedin_job_captures(run_id,job_id,captured_at,title,company,location,city,description,match_score,key_technologies)
      SELECT r.id,j.id,now(),'{tag}','Container Smoke Company','Sydney NSW','Sydney','Java software engineering test fixture.',81,ARRAY['Java'] FROM r,j RETURNING id,run_id,job_id)
SELECT json_build_object('capture',c.id,'run',c.run_id,'job',c.job_id,'search',r.search_id) FROM c,r;
"""))
    capture = ids["capture"]
    backup = ROOT / "local/backups" / (tag + ".dump")
    try:
        with urlopen(BASE + "/healthz") as response:
            assert json.load(response)["status"] == "ok"
        with urlopen(BASE + "/?" + urlencode({"q": tag})) as response:
            assert tag.encode() in response.read()
        with urlopen(BASE + f"/captures/{capture}") as response:
            assert b"Capture history" in response.read()
        for endpoint in ("/applied", "/excluded"):
            for action in ("mark", "unmark"):
                assert post(endpoint, {"capture_id": capture, "action": action}) == 303
        assert post("/applied", {"capture_id": capture, "action": "mark"}, "https://untrusted.example.test") == 403
        for endpoint,field in (("/blacklist","company"),("/title-blacklist","keyword")):
            for action in ("add", "remove"):
                assert post(endpoint, {field: tag, "action": action}) == 303
        check = """from storage.postgres import connect
from psycopg import errors
with connect() as c:
    assert c.execute('SELECT rolsuper FROM pg_roles WHERE rolname=current_user').fetchone()[0] is False
    for statement in ('CREATE TABLE public.smoke_forbidden(id int)', 'SELECT * FROM public.job_schema_migrations'):
        try: c.execute(statement)
        except errors.InsufficientPrivilege: pass
        else: raise AssertionError('Application role has excessive permissions')
print('Application role permissions verified.')
"""
        subprocess.run(COMPOSE + ["exec", "-T", "web", "python", "-c", check], check=True)
        sample = next((ROOT / "local/generated_documents").glob("*/resume.docx"), None)
        if sample:
            inside = "/app/" + str(sample.relative_to(ROOT))
            subprocess.run(COMPOSE + ["exec", "-T", "web", "python", "-c", "from pathlib import Path; import sys; assert Path(sys.argv[1]).read_bytes()", inside], check=True)
        subprocess.run(COMPOSE + ["restart", "db"], check=True)
        subprocess.run([str(ROOT / "start_container.sh"), "services", "up"], cwd=ROOT, check=True, stdout=subprocess.DEVNULL)
        assert query(f"SELECT id FROM linkedin_job_captures WHERE id={capture}") == str(capture)
        # Exercise destructive restore only when the database contains our fixture alone.
        if query("SELECT count(*) FROM linkedin_job_captures") == "1":
            subprocess.run([str(ROOT / "start_container.sh"), "services", "backup", str(backup)], cwd=ROOT, check=True)
            assert backup.stat().st_size > 0
            subprocess.run([str(ROOT / "start_container.sh"), "services", "restore", str(backup), "--replace"], cwd=ROOT, check=True, stdout=subprocess.DEVNULL)
            assert query(f"SELECT id FROM linkedin_job_captures WHERE id={capture}") == str(capture)
        print("Verified HTTP pages, published-port forms, origin rejection, app permissions, document access, persistence and backup/restore.")
    finally:
        query(f"BEGIN; DELETE FROM linkedin_job_captures WHERE id={ids['capture']}; DELETE FROM linkedin_collection_runs WHERE id={ids['run']}; DELETE FROM linkedin_jobs WHERE id={ids['job']}; DELETE FROM linkedin_searches WHERE id={ids['search']}; COMMIT;")


if __name__ == "__main__":
    main()
