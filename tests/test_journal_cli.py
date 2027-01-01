import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import journal


class JournalCLI(unittest.TestCase):
    def cli(self, path, *args):
        return subprocess.run([sys.executable, str(ROOT/"check.py"), "reconcile", "--journal", path,
                               *args], capture_output=True, timeout=12)

    def test_does_not_create_and_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"absent.sqlite"
            self.assertEqual(self.cli(path).returncode, 2)
            self.assertFalse(path.exists())
            path.write_text("unrelated")
            self.assertEqual(self.cli(path).returncode, 2)
            self.assertEqual(self.cli(path, "--demo").returncode, 2)
            self.assertEqual(self.cli(path, "-").returncode, 2)

    def test_localized_status_and_private_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"demo.sqlite"
            ref = journal.begin(path, "PRIVATE", "private-msg", operation_id="private-op")
            report = self.cli(path)
            self.assertEqual(report.returncode, 1)
            self.assertFalse(json.loads(report.stdout)["retry_authorized"])
            for language in ["en","es","pt-BR","zh-CN"]:
                report = self.cli(path, "--lang", language)
                self.assertEqual(report.returncode, 1)
                self.assertNotIn(b"private", report.stdout.lower())
                self.assertIn(b"1:1", report.stdout)
            journal.observe(path, ref, {"message":{"messageId":"private-reply"}})
            self.assertEqual(self.cli(path, "--lang", "es").returncode, 0)
            self.assertEqual(self.cli(path).returncode, 0)
