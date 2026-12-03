"""`topdown report` and `triage` use the log of the project they name, not of the current folder."""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from topdown.shell.cli import main_entry

SOURCE = "def f(i):\n    return i\n"
EDIT = {"event": "edit", "file": "v.py", "outcome": "clean", "new_block": [], "ms": 5}


class LogRootTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name).resolve()
        self.here = self._project(base / "here", edits=3)
        self.there = self._project(base / "there", edits=1)
        self.addCleanup(os.chdir, Path.cwd())

    def _project(self, root: Path, *, edits: int) -> Path:
        (root / ".topdown").mkdir(parents=True)
        (root / "src").mkdir()
        (root / "src" / "v.py").write_text(SOURCE, encoding="utf-8")
        line = json.dumps(EDIT) + "\n"
        (root / ".topdown" / "events.jsonl").write_text(line * edits, encoding="utf-8")
        return root

    def _edits(self, cwd: Path, path: Path) -> int:
        os.chdir(cwd)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(main_entry(["report", "--json", str(path)]), 0)
        return json.loads(out.getvalue())["edits"]

    def _git_init(self) -> None:
        for root in (self.here, self.there):
            subprocess.run(["git", "init", "-q", str(root)], check=True)

    def test_other_project_without_git_reads_its_own_log(self) -> None:
        self.assertEqual(self._edits(self.here, self.there), 1)

    def test_other_git_project_reads_its_git_root_log(self) -> None:
        self._git_init()
        self.assertEqual(self._edits(self.here, self.there / "src"), 1)
        self.assertEqual(self._edits(self.here, self.there / "src" / "v.py"), 1)

    def test_nested_git_project_inside_the_current_folder_reads_its_own_log(self) -> None:
        self._git_init()
        self.assertEqual(self._edits(self.here.parent, self.there), 1)

    def test_own_subfolder_still_reads_the_current_folders_log(self) -> None:
        self.assertEqual(self._edits(self.here, Path("src")), 3)
        self._git_init()
        self.assertEqual(self._edits(self.here, Path("src")), 3)

    def test_triage_writes_into_the_named_project_only(self) -> None:
        os.chdir(self.here)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main_entry(["triage", str(self.there)]), 0)
        self.assertTrue((self.there / ".topdown" / "triage.jsonl").is_file())
        self.assertFalse((self.here / ".topdown" / "triage.jsonl").exists())


if __name__ == "__main__":
    unittest.main()
