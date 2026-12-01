"""Stop reach (Wave 9 3f, audit F9/F10): blocked edits git cannot see are judged again at Stop."""

from __future__ import annotations

import json
import subprocess
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path

from tests.unit._gitrepo import GitRepoCase
from topdown.shell.hook import run_hook_payload
from topdown.shell.stop_reach import SUBMODULE_LINE, blocked_paths
from topdown.shell.trust import write_trust

T = "require_tier_tags = false\n"
CLEAN = "def f(a: int) -> int:\n    return a\n"
NESTED = "def f(a: int) -> int:\n    return (1 if a else 2) if a else 3\n"


class StopReachTests(GitRepoCase):
    def _start(self) -> None:
        self.write("topdown.toml", T)
        self.write("a.py", CLEAN)
        self.commit_all()
        write_trust(self.root)

    def _blocked_hook(self, target: Path) -> None:
        code, _, _ = self.hook(target)
        self.assertEqual(code, 2)

    def test_gitignored_new_bad_file_blocks_stop(self) -> None:
        self._start()
        self.write(".gitignore", "ignored/\n")
        self.commit_all("ignore")
        bad = self.write("ignored/bad.py", NESTED)
        self._blocked_hook(bad)
        result = self.stop()
        self.assertEqual(result.returncode, 2)
        self.assertIn("nested-ternary", result.stderr)

    def test_nested_git_folder_bad_file_blocks_stop(self) -> None:
        self._start()
        subprocess.run(["git", "init", "-q", str(self.root / "inner")], check=True)
        bad = self.write("inner/bad.py", NESTED)
        self._blocked_hook(bad)
        self.assertEqual(self.stop().returncode, 2)

    def test_sibling_worktree_edit_blocks_stop_from_the_other_checkout(self) -> None:
        self._start()
        sibling = self.tmp / "sibling"
        self.git("worktree", "add", "-q", str(sibling), "-b", "other")
        bad = sibling / "bad.py"
        bad.write_text(NESTED, encoding="utf-8")
        self.assertEqual(self._hook_as("session-a", bad), 2)
        result = self.stop(session_id="session-a")
        self.assertEqual(result.returncode, 2)
        self.assertIn("nested-ternary", result.stderr)

    def test_submodule_change_prints_a_named_line(self) -> None:
        self._start()
        origin = self.tmp / "origin"
        origin.mkdir()
        self.git("init", "-q", "-b", "main", cwd=origin)
        (origin / "m.py").write_text(CLEAN, encoding="utf-8")
        self.git("add", "-A", cwd=origin)
        self.git("commit", "-q", "-m", "m", cwd=origin)
        self.git("-c", "protocol.file.allow=always", "submodule", "add", "-q", str(origin), "sub")
        self.commit_all("add submodule")
        self.stop()  # the first stop says which base it compares against
        self.assertEqual(self.stop().stdout, "")
        (self.root / "sub" / "m.py").write_text(NESTED, encoding="utf-8")
        result = self.stop()
        self.assertEqual(result.returncode, 0)
        message = json.loads(result.stdout)["systemMessage"]
        self.assertIn(SUBMODULE_LINE.format(path="sub"), message)

    def test_clean_session_adds_no_lines(self) -> None:
        self._start()
        self.write("b.py", "def total(amount: int) -> int:\n    return amount\n")
        self.hook(self.root / "b.py")
        self.stop()  # the first stop says which base it compares against
        result = self.stop()
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))

    def test_fixed_file_is_not_blocked(self) -> None:
        self._start()
        self.write(".gitignore", "ignored/\n")
        self.commit_all("ignore")
        bad = self.write("ignored/bad.py", NESTED)
        self._blocked_hook(bad)
        bad.write_text(CLEAN, encoding="utf-8")
        self.assertEqual(self.stop().returncode, 0)

    def test_path_outside_every_checkout_is_named(self) -> None:
        self._start()
        stray = self.tmp / "stray.py"
        stray.write_text(NESTED, encoding="utf-8")
        event = {"ts": "2026-01-01T00:00:00+00:00", "event": "edit", "outcome": "blocked"}
        event["file"] = "../stray.py"
        self.write(".topdown/events.jsonl", json.dumps(event) + "\n")
        result = self.stop()
        self.assertEqual(result.returncode, 0)
        message = json.loads(result.stdout)["systemMessage"]
        self.assertIn("could not check", message)
        self.assertIn(str(stray), message)

    def test_edits_before_a_clear_stop_are_not_reread(self) -> None:
        self._start()
        early = {"ts": "2026-01-01T00:00:00+00:00", "event": "edit", "outcome": "blocked"}
        stop = {"ts": "2026-01-02T00:00:00+00:00", "event": "stop", "outcome": "clean"}
        late = {"ts": "2026-01-03T00:00:00+00:00", "event": "edit", "outcome": "blocked"}
        rows = [json.dumps({**row, "file": "a.py"}) + "\n" for row in (early, stop, late)]
        self.write(".topdown/events.jsonl", "".join(rows))
        self.assertEqual(blocked_paths(self.root, []), [self.root / "a.py"])
        self.assertEqual(blocked_paths(self.tmp, []), [])

    def _hook_as(self, session: str, target: Path) -> int:
        payload = {"tool_input": {"file_path": str(target)}, "session_id": session}
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            return run_hook_payload(json.dumps(payload))

    def test_sessions_in_sibling_worktrees_do_not_block_each_other(self) -> None:
        self._start()
        sibling = self.tmp / "sibling"
        self.git("worktree", "add", "-q", str(sibling), "-b", "other")
        bad = sibling / "bad.py"
        bad.write_text(NESTED, encoding="utf-8")
        self.assertEqual(self._hook_as("session-a", bad), 2)
        self.assertEqual(self.stop(session_id="session-b").returncode, 0)
        self.assertEqual(self.stop(session_id="session-a").returncode, 2)

    def test_without_a_session_id_only_the_current_checkout_log_counts(self) -> None:
        self._start()
        sibling = self.tmp / "sibling"
        self.git("worktree", "add", "-q", str(sibling), "-b", "other")
        bad = sibling / "bad.py"
        bad.write_text(NESTED, encoding="utf-8")
        self._blocked_hook(bad)
        self.assertEqual(self.stop().returncode, 0)
        ignored = self.write("ignored/bad.py", NESTED)
        self.write(".gitignore", "ignored/\n")
        self._blocked_hook(ignored)
        self.assertEqual(self.stop().returncode, 2)

    def test_another_sessions_clean_stop_does_not_clear_a_blocked_edit(self) -> None:
        self._start()
        self.write(".gitignore", "ignored/\n")
        self.commit_all("ignore")
        bad = self.write("ignored/bad.py", NESTED)
        self.assertEqual(self._hook_as("session-a", bad), 2)
        self.assertEqual(self.stop(session_id="session-a").returncode, 2)
        self.assertEqual(self.stop(session_id="session-b").returncode, 0)
        again = self.stop(session_id="session-a")
        self.assertEqual(again.returncode, 2)
        self.assertIn("nested-ternary", again.stderr)

    def test_a_stop_without_a_session_id_does_not_clear_a_sessions_blocked_edit(self) -> None:
        self._start()
        sibling = self.tmp / "sibling"
        self.git("worktree", "add", "-q", str(sibling), "-b", "other")
        bad = sibling / "bad.py"
        bad.write_text(NESTED, encoding="utf-8")
        self.assertEqual(self._hook_as("session-a", bad), 2)
        self.assertEqual(self.stop().returncode, 0)
        self.assertEqual(self.stop(session_id="session-a").returncode, 2)

    def test_stop_events_carry_the_session_id(self) -> None:
        self._start()
        self.stop(session_id="session-a")
        log = (self.root / ".topdown/events.jsonl").read_text()
        rows = [json.loads(line) for line in log.splitlines()]
        stops = [row for row in rows if row.get("event") == "stop"]
        self.assertEqual([row.get("session") for row in stops], ["session-a"])
