"""Tests for PostToolUse PREEXISTING_NOTE change-only deduplication (T5)."""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.conformance.test_conformance import GIT_IDENTITY
from topdown.shell.hook import run_hook_payload
from topdown.shell.hook_report import (
    PREEXISTING_STATE_FILE,
    _should_show_preexisting,
)

ORDER_BAD = (
    "def leaf_step(value: int) -> int:\n    return value + 1\n\n\n"
    "def orchestrate(value: int) -> int:\n    return leaf_step(value)\n"
)


class PreexistingNoteDedupTests(unittest.TestCase):
    def setUp(self) -> None:
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.root = Path(temp_dir.name)

    def test_emits_only_when_count_changes_and_clears_on_zero(self) -> None:
        self.assertTrue(_should_show_preexisting(self.root, "s1", "a.py", 2))
        self.assertFalse(_should_show_preexisting(self.root, "s1", "a.py", 2))
        self.assertTrue(_should_show_preexisting(self.root, "s1", "a.py", 3))
        self.assertFalse(_should_show_preexisting(self.root, "s1", "a.py", 3))
        # Dropping to zero clears the recorded state and suppresses the note.
        self.assertFalse(_should_show_preexisting(self.root, "s1", "a.py", 0))
        state = json.loads(
            (self.root / ".topdown" / PREEXISTING_STATE_FILE).read_text(encoding="utf-8")
        )
        self.assertEqual(state, {})
        # Becoming positive again emits the note.
        self.assertTrue(_should_show_preexisting(self.root, "s1", "a.py", 3))

    def test_tracks_sessions_and_files_independently(self) -> None:
        self.assertTrue(_should_show_preexisting(self.root, "s1", "a.py", 1))
        self.assertTrue(_should_show_preexisting(self.root, "s1", "b.py", 1))
        self.assertTrue(_should_show_preexisting(self.root, "s2", "a.py", 1))
        self.assertFalse(_should_show_preexisting(self.root, "s1", "a.py", 1))
        self.assertFalse(_should_show_preexisting(self.root, "s1", "b.py", 1))
        self.assertFalse(_should_show_preexisting(self.root, "s2", "a.py", 1))

    def test_unwritable_state_dir_falls_back_without_crashing(self) -> None:
        with mock.patch("topdown.shell.hook_report.prepare_log_dir", side_effect=OSError("ro")):
            self.assertTrue(_should_show_preexisting(self.root, "s1", "a.py", 2))
            self.assertFalse(_should_show_preexisting(self.root, "s1", "a.py", 0))

    def test_corrupt_state_file_recovers_cleanly(self) -> None:
        state_dir = self.root / ".topdown"
        state_dir.mkdir(parents=True)
        (state_dir / PREEXISTING_STATE_FILE).write_text("{not valid json", encoding="utf-8")
        self.assertTrue(_should_show_preexisting(self.root, "s1", "a.py", 4))
        self.assertFalse(_should_show_preexisting(self.root, "s1", "a.py", 4))

    def test_post_tool_use_emits_note_once_for_unchanged_preexisting_count(self) -> None:
        ceiling = mock.patch.dict(os.environ, {"GIT_CEILING_DIRECTORIES": tempfile.gettempdir()})
        ceiling.start()
        self.addCleanup(ceiling.stop)
        (self.root / "topdown.toml").write_text("require_tier_tags = false\n", encoding="utf-8")
        target = self.root / "a.py"
        target.write_text(ORDER_BAD, encoding="utf-8")
        subprocess.run(
            ["git", *GIT_IDENTITY, "init", "-q"],
            cwd=str(self.root),
            check=True,
            capture_output=True,
        )
        subprocess.run(
            ["git", *GIT_IDENTITY, "add", "topdown.toml", "a.py"],
            cwd=str(self.root),
            check=True,
            capture_output=True,
        )
        subprocess.run(
            ["git", *GIT_IDENTITY, "commit", "-q", "-m", "base"],
            cwd=str(self.root),
            check=True,
            capture_output=True,
        )
        target.write_text(ORDER_BAD + "\n\nLIMIT = 3\n", encoding="utf-8")
        payload = json.dumps(
            {
                "session_id": "sess-1",
                "tool_input": {"file_path": str(target)},
                "hookEventName": "PostToolUse",
            }
        )

        code1, out1, err1 = _call_hook(payload)
        self.assertEqual(code1, 0, err1)
        self.assertIn("pre-existing", json.loads(out1)["hookSpecificOutput"]["additionalContext"])

        code2, out2, err2 = _call_hook(payload)
        self.assertEqual(code2, 0, err2)
        self.assertNotIn("pre-existing", out2)

    def test_log_false_emits_preexisting_note_without_creating_state_dir(self) -> None:
        ceiling = mock.patch.dict(os.environ, {"GIT_CEILING_DIRECTORIES": tempfile.gettempdir()})
        ceiling.start()
        self.addCleanup(ceiling.stop)
        (self.root / "topdown.toml").write_text(
            "require_tier_tags = false\n\n[hook]\nlog = false\n", encoding="utf-8"
        )
        target = self.root / "a.py"
        target.write_text(ORDER_BAD, encoding="utf-8")
        subprocess.run(
            ["git", *GIT_IDENTITY, "init", "-q"],
            cwd=str(self.root),
            check=True,
            capture_output=True,
        )
        subprocess.run(
            ["git", *GIT_IDENTITY, "add", "topdown.toml", "a.py"],
            cwd=str(self.root),
            check=True,
            capture_output=True,
        )
        subprocess.run(
            ["git", *GIT_IDENTITY, "commit", "-q", "-m", "base"],
            cwd=str(self.root),
            check=True,
            capture_output=True,
        )
        target.write_text(ORDER_BAD + "\n\nLIMIT = 3\n", encoding="utf-8")
        payload = json.dumps(
            {
                "session_id": "sess-1",
                "tool_input": {"file_path": str(target)},
                "hookEventName": "PostToolUse",
            }
        )

        code1, out1, err1 = _call_hook(payload)
        self.assertEqual(code1, 0, err1)
        self.assertIn("pre-existing", json.loads(out1)["hookSpecificOutput"]["additionalContext"])
        self.assertFalse((self.root / ".topdown").exists())

        code2, out2, err2 = _call_hook(payload)
        self.assertEqual(code2, 0, err2)
        self.assertIn("pre-existing", json.loads(out2)["hookSpecificOutput"]["additionalContext"])
        self.assertFalse((self.root / ".topdown").exists())


def _call_hook(payload: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = run_hook_payload(payload)
    return code, out.getvalue(), err.getvalue()


if __name__ == "__main__":
    unittest.main()
