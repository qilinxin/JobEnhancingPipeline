"""Verify secret-file loading and trusted published origins."""
import os
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from storage.postgres import environment_password, database_options
from web.app import public_origins
from unittest.mock import MagicMock

from storage.migrate import main as migrate, migration_body, provision_login


class ContainerSettingsTests(unittest.TestCase):
    def test_password_file_and_ambiguous_sources(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "secret"
            path.write_text("example-test-secret\n")
            with patch.dict(os.environ, {"PGPASSWORD_FILE": str(path)}, clear=True):
                self.assertEqual(environment_password(), "example-test-secret")
            with patch.dict(os.environ, {"PGPASSWORD_FILE": str(path), "PGPASSWORD": "second"}, clear=True):
                with self.assertRaises(ValueError):
                    environment_password()
            path.write_text("")
            with patch.dict(os.environ, {"PGPASSWORD_FILE": str(path)}, clear=True):
                with self.assertRaises(ValueError):
                    environment_password()

    def test_existing_environment_auth_is_preserved(self):
        with patch.dict(os.environ, {"PGPASSWORD": "example-test-secret"}, clear=True):
            self.assertEqual(environment_password(), "example-test-secret")
        with patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(environment_password())

    def test_published_origin_is_explicit(self):
        trusted = public_origins(8765, ["http://localhost:8768", "https://jobs.example.test/"])
        self.assertIn("http://localhost:8768", trusted)
        self.assertIn("http://127.0.0.1:8765", trusted)
        self.assertIn("https://jobs.example.test", trusted)
        self.assertNotIn("https://other.example.test", trusted)

    def test_invalid_origin_is_rejected(self):
        for value in ("*", "https://user:password@example.test", "https://example.test/path", "https://example.test?next=1", "file:///tmp"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                public_origins(8765, [value])

    def test_migrations_require_explicit_configuration_before_connecting(self):
        with patch.dict(os.environ, {}, clear=True), patch("storage.migrate.connect") as connect:
            with self.assertRaises(RuntimeError):
                migrate([])
            connect.assert_not_called()

    def test_application_login_is_created_limited_and_refreshed_without_superuser_attributes(self):
        def statement(conn):
            return conn.execute.call_args.args[0].as_string()

        conn = MagicMock()
        conn.execute.return_value.fetchone.return_value = None
        provision_login(conn, "resume_app", "example-test-secret")
        self.assertIn("CREATE ROLE", statement(conn))
        self.assertIn("NOSUPERUSER NOCREATEDB NOCREATEROLE", statement(conn))
        conn = MagicMock()
        conn.execute.return_value.fetchone.return_value = (False,)
        provision_login(conn, "resume_app", "example-test-secret")
        self.assertIn("ALTER ROLE", statement(conn))
        self.assertNotIn("SUPERUSER", statement(conn))
        conn = MagicMock()
        conn.execute.return_value.fetchone.return_value = (True,)
        with self.assertRaises(RuntimeError):
            provision_login(conn, "resume_app", "example-test-secret")
        self.assertEqual(conn.execute.call_count, 1)

    def test_outer_sql_transaction_preserves_function_blocks(self):
        body = "-- migration\nBEGIN;\nCREATE FUNCTION f() RETURNS void LANGUAGE plpgsql AS $$ BEGIN RETURN; END; $$;\nCOMMIT;"
        result = migration_body(body)
        self.assertNotIn("migration\nBEGIN;", result)
        self.assertIn("$$ BEGIN RETURN; END; $$;", result)
        self.assertFalse(result.rstrip().endswith("COMMIT;"))

    def test_local_profile_and_explicit_connection_overrides(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "local").mkdir()
            (root / "local/password").write_text("test-profile-secret\n")
            profile = root / "local/database.json"
            profile.write_text(json.dumps({"host":"127.0.0.1","port":"55432","dbname":"resume_db","user":"resume_app","password_file":"local/password"}))
            with patch.dict(os.environ, {}, clear=True):
                options = database_options(profile)
                self.assertEqual(options["port"], "55432")
                self.assertEqual(options["password"], "test-profile-secret")
            with patch.dict(os.environ, {"PGPORT":"5432"}, clear=True):
                options = database_options(profile)
                self.assertEqual(options["port"], "5432")
                self.assertIsNone(options["password"])
            with patch.dict(os.environ, {"PGPORT":"5432","PGPASSWORD":"explicit-test-secret"}, clear=True):
                self.assertEqual(database_options(profile)["password"], "explicit-test-secret")
