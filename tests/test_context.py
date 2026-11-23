import hashlib
import json
import os
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from workflow.context import PRIVATE_FILES, check, export_private, private_input, stage_prompt


class ContextTests(unittest.TestCase):
    def test_public_context_and_guardrails(self):
        self.assertFalse(check(True)['private_inputs_checked'])
        prompt = stage_prompt('resume_matching')
        self.assertIn('Never depend on chat history', prompt)
        self.assertIn('requirements', prompt)

    def test_portable_private_export(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            source = base / 'mounted-private'
            source.mkdir()
            for name in PRIVATE_FILES:
                (source / name).write_bytes(name.encode())
            (source / 'credentials.json').write_text('must not export')
            with patch.dict(os.environ, {'JOB_PRIVATE_DIR': str(source)}):
                self.assertEqual(private_input('resume_master.md').parent, source)
                self.assertTrue(check()['private_inputs_checked'])
                target = base / 'private.tar.gz'
                export_private(target)
                with self.assertRaises(FileExistsError):
                    export_private(target)
            self.assertEqual(target.stat().st_mode & 0o777, 0o600)
            with tarfile.open(target) as archive:
                self.assertEqual(set(archive.getnames()), {*PRIVATE_FILES, 'manifest.json'})
                manifest = json.load(archive.extractfile('manifest.json'))
                for name in PRIVATE_FILES:
                    self.assertEqual(hashlib.sha256(archive.extractfile(name).read()).hexdigest(), manifest['sha256'][name])

    def test_missing_private_inputs_fail(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {'JOB_PRIVATE_DIR': directory}):
                with self.assertRaises(RuntimeError):
                    check()
