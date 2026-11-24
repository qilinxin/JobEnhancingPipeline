import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from workflow.worker import logged_run, execute_resume
from documents.rendering import verify_rendered


class WorkerTests(unittest.TestCase):
    def test_partial_run_retains_private_log_and_exit_status(self):
        with TemporaryDirectory() as directory, patch.dict(os.environ, {'JOB_RUN_DIR':directory}):
            with patch('workflow.worker.subprocess.run',return_value=SimpleNamespace(returncode=1)):
                self.assertEqual(logged_run(['synthetic-command'],{'action':'run'}),1)
            run=next(Path(directory).iterdir())
            status=json.loads((run/'status.json').read_text())
            self.assertEqual(status['status'],'partial_or_failed')
            self.assertEqual(status['exit_code'],1)
            self.assertIn('finished_at',status)
            self.assertEqual(run.stat().st_mode & 0o777,0o700)
            self.assertTrue((run/'pipeline.log').exists())

    def test_cancelled_collection_is_never_resumed(self):
        with patch('storage.postgres.connect') as connect:
            connection=connect.return_value.__enter__.return_value
            connection.execute.return_value.fetchone.side_effect=[(True,),('cancelled',)]
            with patch('scoring.delivery_review.review_run') as review:
                with self.assertRaises(ValueError):
                    execute_resume([1],None,75)
                review.assert_not_called()

    def test_worker_will_not_publish_without_renderer(self):
        with patch.dict(os.environ,{'JOB_REQUIRE_RENDER':'1'}),patch('documents.rendering.shutil.which',return_value=None):
            with self.assertRaises(RuntimeError):
                verify_rendered({},123)

    def test_wrong_cover_letter_pagination_fails(self):
        with TemporaryDirectory() as directory,patch.dict(os.environ,{'JOB_REQUIRE_RENDER':'1','JOB_RUN_DIR':directory}):
            with patch('documents.rendering.shutil.which',return_value='/tool/render_docx'):
                with patch('documents.rendering.subprocess.run',side_effect=[SimpleNamespace(),SimpleNamespace(stdout='Pages: 2\n')]):
                    with self.assertRaisesRegex(RuntimeError,'page count 2'):
                        verify_rendered({'cover-letter':Path(directory)/'cover-letter.docx'},123)

    def test_interrupted_partial_collection_is_not_resumed(self):
        with patch('storage.postgres.connect') as connect:
            connection=connect.return_value.__enter__.return_value
            connection.execute.return_value.fetchone.side_effect=[(True,),('partial','KeyboardInterrupt')]
            with patch('scoring.delivery_review.review_run') as review:
                with self.assertRaises(ValueError):
                    execute_resume([1],None,75)
                review.assert_not_called()
