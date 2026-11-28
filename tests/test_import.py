"""Tests for archive import path safety."""
from __future__ import annotations

import tempfile
import unittest
import zipfile
from pathlib import Path

from scripts.import_trace_bundle import safe_extract


class TestTraceImport(unittest.TestCase):
    def test_benign_archive_extracts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "ok.zip"
            with zipfile.ZipFile(archive, "w") as zf:
                zf.writestr("session/trace.jsonl", "{}\n")
            destination = root / "dest"
            destination.mkdir()
            safe_extract(archive, destination)
            self.assertTrue((destination / "session" / "trace.jsonl").is_file())

    def test_parent_traversal_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "evil.zip"
            with zipfile.ZipFile(archive, "w") as zf:
                zf.writestr("../escape.txt", "nope")
            destination = root / "dest"
            destination.mkdir()
            with self.assertRaises(ValueError):
                safe_extract(archive, destination)
            self.assertFalse((root / "escape.txt").exists())


if __name__ == "__main__":
    unittest.main()
