"""Apply the schema and every migration to a throwaway PostgreSQL and exercise the triggers.

The other tests read the SQL files as text. They cannot see how PostgreSQL resolves a name,
which is how public.job_source_for_url once gave every new posting the first source.
This module starts its own cluster in a temporary directory, reachable only through a unix
socket there, and never connects to the project database.
"""
import atexit
import contextlib
import io
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import psycopg

from storage import migrate

SEARCH_PATH = os.pathsep.join(("/opt/homebrew/bin", "/usr/local/bin", "/usr/lib/postgresql/17/bin"))
LEDGER = ("CREATE TABLE IF NOT EXISTS public.job_schema_migrations "
          "(version text PRIMARY KEY, checksum text NOT NULL, applied_at timestamptz NOT NULL DEFAULT now())")
SETTINGS = """
listen_addresses = ''
unix_socket_directories = '{directory}'
port = {port}
max_connections = 5
shared_buffers = 16MB
fsync = off
synchronous_commit = off
full_page_writes = off
autovacuum = off
"""
PORT = 54329  # Only names the socket file: no TCP port is opened.

cluster = {}
connection = None


def tool(name):
    return shutil.which(name) or shutil.which(name, path=SEARCH_PATH)


def run(*command):
    """Run a PostgreSQL tool without the caller's PG* settings, such as PGDATA or PGPORT."""
    environment = {key: value for key, value in os.environ.items() if not key.startswith("PG")}
    # On macOS the server refuses to start ("postmaster became multithreaded during startup")
    # unless LC_ALL names a valid locale. C also keeps the tools' messages in English.
    environment["LC_ALL"] = "C"
    result = subprocess.run(command, env=environment, capture_output=True, text=True, timeout=60)
    if result.returncode:
        raise RuntimeError(f"{Path(command[0]).name} failed: {result.stderr.strip() or result.stdout.strip()}")


def stop_cluster():
    """Close the connection, stop the server and delete its directory. Safe to call twice."""
    global connection
    if connection is not None:
        with contextlib.suppress(Exception):
            connection.close()
        connection = None
    directory = cluster.pop("directory", None)
    if directory is None:
        return
    data = directory / "data"
    if (data / "postmaster.pid").exists():
        subprocess.run([cluster.pop("pg_ctl"), "-D", str(data), "-m", "immediate", "-w", "-t", "20", "stop"],
                       capture_output=True, timeout=60)
    shutil.rmtree(directory, ignore_errors=True)


def apply_all():
    """Apply the schema and the migrations as storage.migrate.main does, without its output."""
    with contextlib.redirect_stdout(io.StringIO()):
        for filename in ("schema.sql", *migrate.MIGRATIONS):
            try:
                migrate.apply(connection, filename)
            except psycopg.Error as error:
                raise AssertionError(f"{filename} cannot be applied to a fresh schema: {error}") from error


def setUpModule():
    global connection
    initdb, pg_ctl = tool("initdb"), tool("pg_ctl")
    if not initdb or not pg_ctl:
        raise unittest.SkipTest("PostgreSQL's initdb and pg_ctl are not installed.")
    # A unix socket path is limited to about 100 bytes, so the directory sits directly under /tmp.
    directory = Path(tempfile.mkdtemp(prefix="jobpg-", dir="/tmp"))
    cluster.update(directory=directory, pg_ctl=pg_ctl)
    # Module cleanups run even when this setup or a test fails; atexit covers an interrupted run.
    unittest.addModuleCleanup(stop_cluster)
    atexit.register(stop_cluster)
    data = directory / "data"
    run(initdb, "-D", str(data), "-U", "postgres", "-A", "trust", "-E", "UTF8", "--locale=C",
        "--no-sync", "--no-instructions")
    with (data / "postgresql.conf").open("a", encoding="utf-8") as settings:
        settings.write(SETTINGS.format(directory=directory, port=PORT))
    try:
        run(pg_ctl, "-D", str(data), "-l", str(directory / "server.log"), "-w", "-t", "30", "start")
    except RuntimeError as error:
        log = directory / "server.log"
        raise RuntimeError(f"{error}\n{log.read_text(encoding='utf-8') if log.exists() else ''}") from error
    # The same connection settings as storage.postgres.connect, pointed at the temporary socket.
    connection = psycopg.connect(host=str(directory), port=PORT, dbname="postgres", user="postgres",
                                 autocommit=True, connect_timeout=5)
    connection.execute(LEDGER)
    apply_all()


class DatabaseTestCase(unittest.TestCase):
    """Each test runs in a transaction that is rolled back, so tests do not see each other's rows."""

    def setUp(self):
        transaction = connection.transaction(force_rollback=True)
        transaction.__enter__()
        self.addCleanup(transaction.__exit__, None, None, None)

    def value(self, query, *parameters):
        return connection.execute(query, parameters).fetchone()[0]

    def stored_source(self, url):
        return self.value("INSERT INTO public.linkedin_jobs (canonical_url) VALUES (%s) RETURNING source", url)


class MigrationLedgerTests(DatabaseTestCase):
    def test_every_migration_is_recorded_once(self):
        expected = sorted(("schema.sql", *migrate.MIGRATIONS))
        recorded = "SELECT array_agg(version ORDER BY version) FROM public.job_schema_migrations"
        self.assertEqual(self.value(recorded), expected)

    def test_applying_again_changes_nothing(self):
        before = connection.execute("SELECT version, checksum, applied_at FROM public.job_schema_migrations ORDER BY version").fetchall()
        apply_all()
        after = connection.execute("SELECT version, checksum, applied_at FROM public.job_schema_migrations ORDER BY version").fetchall()
        self.assertEqual(after, before)

    def test_the_fresh_schema_has_the_columns_the_runner_requires(self):
        # storage.migrate.main refuses a schema without these capture columns as a legacy one.
        required = {"match_score", "company_blacklisted", "clearance_required", "capture_kind", "key_technologies"}
        columns = {row[0] for row in connection.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema='public' AND table_name='linkedin_job_captures'")}
        self.assertLessEqual(required, columns)


class JobSourceTests(DatabaseTestCase):
    def test_the_nine_sources_are_seeded_with_their_languages(self):
        rows = connection.execute("SELECT name, language FROM public.job_sources ORDER BY position").fetchall()
        self.assertEqual(rows, [
            ("SEEK", "english"), ("LinkedIn", "english"), ("Indeed", "english"),
            ("Yeeyi", "chinese"), ("FreeOZ", "chinese"), ("Oursteps", "chinese"), ("Sydney Today", "chinese"),
            ("Company careers", "english"), ("LinkedIn posts", "english"),
        ])

    def test_the_lookup_reads_its_argument_not_the_url_column(self):
        # job_sources has a url column. While the function used the bare name "url", it compared
        # each source's own link, so every address was given the first source, SEEK.
        self.assertEqual(self.value("SELECT public.job_source_for_url('https://www.linkedin.com/jobs/view/1/')"), "LinkedIn")
        self.assertIsNone(self.value("SELECT public.job_source_for_url('https://example.org/x')"))

    def test_a_new_job_gets_the_source_its_address_names(self):
        addresses = {
            "https://www.seek.com.au/job/81234567": "SEEK",
            "https://www.linkedin.com/jobs/view/4012345678/": "LinkedIn",
            "https://jobs.lever.co/acme/1": "Company careers",
            "https://job-boards.greenhouse.io/acme/jobs/1": "Company careers",
            "urn:post:linkedin-posts:abc123": "LinkedIn posts",
            "urn:manual:indeed:something": "Indeed",
            "https://www.yeeyi.com/classified-advertisement/au/sydney/jobs/1": "Yeeyi",
        }
        for url, source in addresses.items():
            with self.subTest(url=url):
                self.assertEqual(self.stored_source(url), source)

    def test_a_changed_address_changes_the_source(self):
        self.assertEqual(self.stored_source("https://www.seek.com.au/job/81234568"), "SEEK")
        changed = self.value("UPDATE public.linkedin_jobs SET canonical_url = 'https://au.indeed.com/viewjob?jk=1' "
                             "WHERE canonical_url = 'https://www.seek.com.au/job/81234568' RETURNING source")
        self.assertEqual(changed, "Indeed")

    def test_an_address_on_an_unknown_host_is_refused(self):
        with self.assertRaises(psycopg.errors.RaiseException) as raised:
            with connection.transaction():
                self.stored_source("https://example.org/x")
        self.assertIn("No job source lists the address https://example.org/x", str(raised.exception))
        self.assertEqual(self.value("SELECT count(*) FROM public.linkedin_jobs"), 0)


if __name__ == "__main__":
    unittest.main()
