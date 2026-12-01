"""Two sessions in one checkout: one session's clean Stop never clears the other's blocked edit."""

from __future__ import annotations

import json
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path

from tests.unit._gitrepo import GitRepoCase
from topdown.shell.hook import run_hook_payload
from topdown.shell.trust import write_trust

CONFIG = "require_tier_tags = false\n"
CLEAN = "def f(a: int) -> int:\n    return a\n"
NESTED = "def f(a: int) -> int:\n    return (1 if a else 2) if a else 3\n"


class TwoSessionTests(GitRepoCase):
    def _edit_as(self, session: str, target: Path) -> int:
        payload = {"tool_input": {"file_path": str(target)}, "session_id": session}
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            return run_hook_payload(json.dumps(payload))

    def test_b_clean_stop_does_not_clear_a_blocked_edit(self) -> None:
        self.write("topdown.toml", CONFIG)
        self.write(".gitignore", "ignored/\n")
        self.write("a.py", CLEAN)
        self.commit_all()
        write_trust(self.root)
        bad = self.write("ignored/bad.py", NESTED)
        self.assertEqual(self._edit_as("session-a", bad), 2)
        self.assertEqual(self.stop(session_id="session-a").returncode, 2)
        self.assertEqual(self.stop(session_id="session-b").returncode, 0)
        after = self.stop(session_id="session-a")
        self.assertEqual(after.returncode, 2)
        self.assertIn("nested-ternary", after.stderr)
