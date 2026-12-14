"""A guest reads the captured jobs, the title filters and the release notes, and nothing else.

The requests go through the real handler on a local port. The session is replaced by the guest
role's one permission, and the database by one that fails when touched: a refused request must
be refused before it reads or writes anything.
"""
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from unittest import mock

from web import app
from web.library_view import ADMIN_PAGES, admin_tabs, render_shell

GUEST = {"portfolio:read"}
PRIVATE_PAGES = ("/blacklist", "/runs", "/runs/1", "/sources", "/visitors", "/applications", "/captures/1",
                 "/captures/1/download/resume", "/captures/1/download/cover-letter")
FORMS = ("/blacklist", "/title-blacklist", "/applied", "/excluded", "/outcome")


class NoDatabase:
    """Stands in for a connection: entering it is allowed, using it is the failure."""

    def __enter__(self):
        return self

    def __exit__(self, *error):
        return False

    def __getattr__(self, name):
        raise AssertionError(f"A refused request reached the database ({name}).")


class GuestRequestTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), app.JobsHandler)
        cls.origin = f"http://127.0.0.1:{cls.server.server_port}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.addClassCleanup(cls.server.server_close)
        cls.addClassCleanup(cls.server.shutdown)

    def setUp(self):
        for target, replacement in (("connect", NoDatabase), ("log_message", lambda *arguments: None)):
            owner = app if target == "connect" else app.JobsHandler
            patcher = mock.patch.object(owner, target, replacement)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch.object(app.auth, "permissions", lambda conn, token: set(GUEST))
        patcher.start()
        self.addCleanup(patcher.stop)

    def status(self, path, data=None):
        request = urllib.request.Request(self.origin + path, data=data, headers={"Cookie": "session=guest", "Origin": self.origin})
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return response.status, response.read().decode()
        except urllib.error.HTTPError as error:
            return error.code, error.read().decode()

    def test_every_private_page_is_refused(self):
        for path in PRIVATE_PAGES:
            with self.subTest(path=path):
                status, body = self.status(path)
                self.assertEqual(status, 403)
                self.assertIn("Access denied", body)

    def test_every_admin_tab_but_the_title_filters_is_refused(self):
        for key, path, _ in ADMIN_PAGES:
            if key != "titles":
                with self.subTest(path=path):
                    self.assertEqual(self.status(path)[0], 403)

    def test_every_form_is_refused(self):
        for path in FORMS:
            with self.subTest(path=path):
                status, body = self.status(path, b"action=add&keyword=java&company=Acme&capture_id=1&outcome=offer")
                self.assertEqual(status, 403)
                self.assertIn("Access denied", body)

    def test_a_session_without_the_guest_permission_is_refused_everywhere(self):
        with mock.patch.object(app.auth, "permissions", lambda conn, token: {"something:else"}):
            for path in ("/", "/title-blacklist", "/releases", "/sample", "/applications"):
                with self.subTest(path=path):
                    self.assertEqual(self.status(path)[0], 403)


class GuestPageTests(unittest.TestCase):
    PRIVATE_LINKS = ('href="/blacklist"', 'href="/runs"', 'href="/sources"', 'href="/visitors"', 'href="/applications"')

    def test_the_owner_reaches_the_filters_through_admin(self):
        for active in ("companies", "titles"):
            shell = render_shell("Admin", "", active=active)
            self.assertEqual(shell.count('class="navitem active"'), 2)  # the sidebar and the mobile navigation
            self.assertIn("<span>Admin</span>", shell)
            self.assertNotIn("<span>Filters</span>", shell)
            tabs = admin_tabs(active)
            self.assertEqual(tabs.count('aria-current="page"'), 1)
        self.assertIn('href="/blacklist" class="filter-tab">Company filters</a>', admin_tabs("runs"))
        self.assertIn('href="/title-blacklist" class="filter-tab">Title filters</a>', admin_tabs("runs"))

    def test_a_guest_shell_links_no_private_page(self):
        for active in ("jobs", "titles", "releases"):
            shell = render_shell("Captured jobs", "", active=active, guest=True)
            for link in self.PRIVATE_LINKS:
                self.assertNotIn(link, shell)
            self.assertNotIn("<span>Admin</span>", shell)
            self.assertIn('href="/title-blacklist"', shell)
        self.assertIn('class="navitem active" href="/title-blacklist"', render_shell("Title filters", "", active="titles", guest=True))

    def test_a_guest_reads_the_title_filters_without_tabs_forms_or_suggestions(self):
        class Rules:
            def execute(self, query, *parameters):
                return iter([("intern",), ("sales",)])

        with mock.patch.object(app, "detail_capture_history", lambda conn: ""):
            page = app.title_blacklist(Rules(), guest=True)
        self.assertIn("<strong>intern</strong>", page)
        for private in (*self.PRIVATE_LINKS, "<form", "filter-tab", "Suggested filters", "Add keyword", "Remove"):
            self.assertNotIn(private, page)


if __name__ == "__main__":
    unittest.main()
