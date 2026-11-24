import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from collector.search_tabs import persist_search_urls


class SearchStateTests(unittest.TestCase):
    def test_public_route_survives_login_redirect_and_preserves_other_filters(self):
        with TemporaryDirectory() as directory:
            path=Path(directory)/'searches.json'
            path.write_text(json.dumps({'LinkedIn':'https://www.linkedin.com/jobs/search/?keywords=java','SEEK':'https://au.seek.com/java-jobs?tags=new'}))
            persist_search_urls(['https://www.linkedin.com/authwall','https://au.seek.com/java-jobs?tags=new&daterange=3'],path)
            saved=json.loads(path.read_text())
            self.assertEqual(saved['LinkedIn'],'https://www.linkedin.com/jobs/search/?keywords=java')
            self.assertIn('daterange=3',saved['SEEK'])

    def test_duplicate_search_tabs_do_not_silently_choose_filters(self):
        with TemporaryDirectory() as directory:
            with self.assertRaises(ValueError):
                persist_search_urls(['https://www.linkedin.com/jobs/search/?keywords=java','https://www.linkedin.com/jobs/search/?keywords=python'],Path(directory)/'searches.json')
