import os
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bin"))
import sevenzip as z


@unittest.skipUnless(os.environ.get("SEVENZIP") or shutil.which("7z"), "7zip required")
class ArchiveWorkflow(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.archive = self.base / "sample.zip"
        self.exe = os.environ.get("SEVENZIP") or shutil.which("7z")
        self.choice = "overwrite"
        self.dest = self.base / "dest"
        self.dest.mkdir()

    def call(self, action, **fields):
        def deliver(paths, dest):
            for path in paths:
                shutil.move(str(path), dest)
            return {}
        return z.process(self.exe, dict(path=str(self.archive), action=action, **fields),
                         threading.Event(), lambda *_: self.choice, deliver)

    def file(self, name, text):
        p = self.base / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        return str(p)

    def test_workflow(self):
        self.file("examples/alpha.txt", "a")
        empty = self.base / "examples/empty"
        empty.mkdir()
        self.call("create", format="zip", sources=[str(empty.parent), self.file("-beta.txt", "b")], threads=2)
        original = self.archive.read_bytes()
        entries = self.call("list")["rows"]
        self.assertEqual(original, self.archive.read_bytes())
        self.assertFalse(list(self.dest.iterdir()))
        self.assertIn("examples/empty", [r["path"] for r in entries if r["folder"]])
        self.choice = "rename"
        self.call("add", sources=[self.file("else/alpha.txt", "different")], folder="examples")
        self.call("move", members=["examples/alpha.txt", "examples/alpha (2).txt"], folder="examples", dest=str(self.dest))
        self.assertEqual((self.dest / "alpha (2).txt").read_text(), "different")
        remaining = {r["path"] for r in self.call("list")["rows"]}
        self.assertEqual(remaining, {"examples", "examples/empty", "-beta.txt"})
        self.call("extract", dest=str(self.dest))
        self.assertEqual((self.dest / "-beta.txt").read_text(), "b")

    def test_declined_replacement_and_cancellation_keep_original(self):
        path = self.file("first.txt", "first")
        self.call("create", format="7z", sources=[path])
        before = self.archive.read_bytes()
        self.choice = "skip"
        self.call("add", sources=[path])
        self.assertEqual(before, self.archive.read_bytes())
        self.choice = "cancel"
        with self.assertRaises(z.ArchiveError):
            self.call("add", sources=[path])
        self.assertEqual(before, self.archive.read_bytes())

    def test_single_stream(self):
        self.archive = self.base / "sample.gz"
        self.call("create", format="gzip", sources=[self.file("single.txt", "one")])
        self.call("extract", dest=str(self.dest))
        self.assertEqual(next(self.dest.iterdir()).read_text(), "one")
