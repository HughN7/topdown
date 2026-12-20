"""Stop: one non-blocking line names git-ignored source files that were not checked (item 8)."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from unittest import mock

from tests.unit._gitrepo import GitRepoCase
from topdown.core.report.stop_identity import ignored_hash
from topdown.shell.event_log import LOG_DIR, LOG_FILE
from topdown.shell.git_ignored import ignored_listing

T = "[thresholds]\nrequire_tier_tags = false\n"
CLEAN = "def f(value: int) -> int:\n    return value\n"
NESTED = "def f(value: int) -> int:\n    return (1 if value else 2) if value else 3\n"
LINE_MARK = "git-ignored source files were not checked"
BLOCKED = 2


def ignored_source_files(root: Path, limit: int) -> tuple[str, ...]:
    return ignored_listing(root, limit).paths


class IgnoredListingTests(GitRepoCase):
    def _repo(self, ignore: str) -> None:
        self.write(".gitignore", ignore)
        self.write("topdown.toml", T)
        self.write("a.py", CLEAN)
        self.commit_all()

    def test_lists_supported_untracked_ignored_files_sorted_and_limited(self) -> None:
        self._repo("scratch*.py\nnotes.txt\n")
        for name in ("scratch_b.py", "scratch_a.py", "notes.txt"):
            self.write(name, CLEAN)
        self.assertEqual(ignored_source_files(self.root, 10), ("scratch_a.py", "scratch_b.py"))
        self.assertEqual(ignored_source_files(self.root, 1), ("scratch_a.py",))

    def test_tracked_or_unsupported_files_not_listed(self) -> None:
        self._repo("forced.py\n*.txt\n")
        self.write("forced.py", CLEAN)
        self.git("add", "-f", "forced.py")
        self.git("commit", "-q", "-m", "force")
        self.write("notes.txt", "hello\n")
        self.write("data.json", "{}\n")
        self.assertEqual(ignored_source_files(self.root, 10), ())

    def test_skip_dir_ignored_file_not_listed(self) -> None:
        self._repo("node_modules/\n.venv/\n.worktrees/\nout_dir/\n")
        self.write("node_modules/pkg/index.js", "export const a = 1;\n")
        self.write(".venv/lib/site.py", CLEAN)
        self.write(".worktrees/task/app.py", CLEAN)
        self.write("out_dir/gen.py", CLEAN)
        self.assertEqual(ignored_source_files(self.root, 10), ("out_dir/gen.py",))

    def test_backdated_ignored_file_still_listed(self) -> None:
        self._repo("scratch.py\n")
        path = self.write("scratch.py", CLEAN)
        os.utime(path, (946684800, 946684800))
        self.assertEqual(ignored_source_files(self.root, 10), ("scratch.py",))

    def test_git_failure_is_silent_no_exception(self) -> None:
        self._repo("scratch.py\n")
        self.write("scratch.py", CLEAN)
        for failure in (
            OSError("no git"),
            subprocess.TimeoutExpired("git", 1),
            subprocess.SubprocessError("boom"),
        ):
            with self.subTest(failure=type(failure).__name__):
                with mock.patch("topdown.shell.git_ignored.subprocess.run", side_effect=failure):
                    self.assertEqual(ignored_source_files(self.root, 10), ())
        failed = subprocess.CompletedProcess([], 128, stdout=b"scratch.py\0", stderr=b"")
        with mock.patch("topdown.shell.git_ignored.subprocess.run", return_value=failed):
            self.assertEqual(ignored_source_files(self.root, 10), ())

    def test_not_a_git_repository_is_silent(self) -> None:
        plain = self.tmp / "plain"
        plain.mkdir()
        (plain / "x.py").write_text(CLEAN, encoding="utf-8")
        self.assertEqual(ignored_source_files(plain, 10), ())


class IgnoredNoticeStopTests(GitRepoCase):
    def _start(self, config: str = T) -> None:
        self.write(".gitignore", "scratch*.py\n.topdown/\n")
        self.write("topdown.toml", config)
        self.write("a.py", CLEAN)
        self.commit_all()

    def _message(self, result: subprocess.CompletedProcess[str]) -> str:
        text = result.stdout.strip()
        return json.loads(text).get("systemMessage", "") if text else ""

    def _log_path(self) -> Path:
        return self.root / LOG_DIR / LOG_FILE

    def test_notice_counts_new_ignored_file_without_paths_and_exit_unchanged(self) -> None:
        self._start()
        before = self.stop(session_id="s1")
        self.write("scratch.py", NESTED)  # an ignored file with a real finding: never judged
        after = self.stop(session_id="s2")
        self.assertEqual(before.returncode, after.returncode)
        self.assertEqual(after.returncode, 0)
        self.assertNotIn(LINE_MARK, self._message(before))
        self.assertIn("1 " + LINE_MARK, self._message(after))
        self.assertNotIn("scratch.py", self._message(after))
        self.assertNotIn("CANON-05", after.stdout + after.stderr)

    def test_quiet_when_set_unchanged_in_session(self) -> None:
        self._start()
        self.write("scratch.py", CLEAN)
        first = self.stop(session_id="s1")
        second = self.stop(session_id="s1")
        self.assertIn(LINE_MARK, self._message(first))
        self.assertNotIn(LINE_MARK, second.stdout + second.stderr)
        self.assertEqual(second.returncode, 0)

    def test_shown_again_when_set_changes(self) -> None:
        self._start()
        self.write("scratch.py", CLEAN)
        self.stop(session_id="s1")
        self.write("scratch_two.py", CLEAN)
        again = self.stop(session_id="s1")
        self.assertIn("2 " + LINE_MARK, self._message(again))
        self.assertNotIn("scratch.py", self._message(again))
        self.assertNotIn("scratch_two.py", self._message(again))

    def test_shown_again_in_a_new_session(self) -> None:
        self._start()
        self.write("scratch.py", CLEAN)
        self.stop(session_id="s1")
        self.assertIn(LINE_MARK, self._message(self.stop(session_id="s2")))

    def test_line_prints_count_only_without_file_paths(self) -> None:
        self._start()
        for index in range(5):
            self.write(f"scratch_{index}.py", CLEAN)
        message = self._message(self.stop(session_id="s1"))
        self.assertIn("5 " + LINE_MARK, message)
        for index in range(5):
            self.assertNotIn(f"scratch_{index}.py", message)

    def test_forged_ignored_hash_only_hides_the_line(self) -> None:
        self._start()
        self.write("scratch.py", CLEAN)
        self.stop(session_id="s1")
        events = [json.loads(line) for line in self._log_path().read_text().splitlines()]
        forged = {**events[-1], "ignored_hash": ignored_hash(("scratch.py",))}
        self._log_path().write_text(json.dumps(forged) + "\n", encoding="utf-8")
        self.write("b.py", NESTED)  # a real finding in a judged file still blocks
        again = self.stop(session_id="s1")
        self.assertEqual(again.returncode, BLOCKED)
        self.assertNotIn(LINE_MARK, again.stdout + again.stderr)
        self.assertIn("CANON-05/nested-ternary", again.stderr)

    def test_non_string_ignored_hash_shows_the_line(self) -> None:
        self._start()
        self.write("scratch.py", CLEAN)
        self.stop(session_id="s1")
        events = [json.loads(line) for line in self._log_path().read_text().splitlines()]
        for forged in (7, None, ["x"]):
            with self.subTest(forged=forged):
                record = {**events[-1], "ignored_hash": forged}
                self._log_path().write_text(json.dumps(record) + "\n", encoding="utf-8")
                self.assertIn(LINE_MARK, self._message(self.stop(session_id="s1")))

    def test_without_a_session_the_line_rides_only_on_output_stop_already_prints(self) -> None:
        self._start()
        self.stop()  # the first stop says which base it compares against
        self.write("scratch.py", CLEAN)
        quiet = self.stop()
        self.assertEqual(quiet.returncode, 0)
        self.assertNotIn(LINE_MARK, quiet.stdout + quiet.stderr)
        self.write("b.py", NESTED)
        blocked = self.stop()
        self.assertEqual(blocked.returncode, BLOCKED)
        self.assertIn("1 " + LINE_MARK, blocked.stderr)
        self.assertNotIn("scratch.py", blocked.stderr)

    def test_log_off_behaves_like_no_session(self) -> None:
        self._start(T + "[hook]\nlog = false\n")
        self.write("scratch.py", CLEAN)
        first = self.stop(session_id="s1")  # says the log is off, so the line may ride along
        again = self.stop(session_id="s1")  # no memory: said again, never silently dropped
        for result in (first, again):
            self.assertEqual(result.returncode, 0)
            self.assertIn(LINE_MARK, result.stdout)
        self.write("b.py", NESTED)
        blocked = self.stop(session_id="s1")
        self.assertEqual(blocked.returncode, BLOCKED)
        self.assertIn(LINE_MARK, blocked.stderr)
        self.assertFalse(self._log_path().exists())

    def test_a_blocked_stop_records_the_hash_and_still_blocks(self) -> None:
        self._start()
        self.write("scratch.py", CLEAN)
        self.write("b.py", NESTED)
        first = self.stop(session_id="s1")
        second = self.stop(session_id="s1")
        self.assertEqual((first.returncode, second.returncode), (BLOCKED, BLOCKED))
        self.assertIn(LINE_MARK, first.stderr)
        self.assertNotIn(LINE_MARK, second.stderr)
