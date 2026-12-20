"""Stop reports pending waivers and visible bypass moves (Wave 8 E.19, spec R6/R11/R12)."""

from __future__ import annotations

import contextlib
import io
import json
import subprocess
import unittest
from unittest import mock

from tests.unit._gitrepo import GitRepoCase
from topdown.core.models import Violation
from topdown.core.report.diff_findings import HookVerdict
from topdown.shell import stop_check
from topdown.shell.setup_health import CONFIG_REMOVED
from topdown.shell.stop_check import LOOP_GUARD, LOOP_GUARD_ERROR, skip_lines
from topdown.shell.stop_outcome import StopJudgement
from topdown.shell.stop_report import (
    BASE_MOVED,
    ENV_ACTIVE,
    PENDING_HEADER,
    SAME_WARNS,
    UNRECORDED,
    StopState,
    bypass_lines,
    deduped_warn_lines,
    pending_lines,
    read_state,
    warn_digest,
    write_state,
)

T = "require_tier_tags = false\n"
NESTED = "def f(a: int) -> int:\n    return (1 if a else 2) if a else 3\n"
W = '# topdown-ignore(CANON-05/nested-ternary, reason="legacy wire format")\n'


class StopReportTests(unittest.TestCase):
    def test_unrecorded_stop_names_a_non_default_setup(self) -> None:
        head = bypass_lines(None, StopState("head:HEAD:HEAD"), {})
        self.assertEqual(head, [UNRECORDED.format(base="HEAD")])
        no_base = bypass_lines(None, StopState("head::-"), {})
        self.assertEqual(no_base, [UNRECORDED.format(base="no base (every file counts as new)")])

    def test_bypass_lines_name_each_move(self) -> None:
        self.assertEqual(bypass_lines(None, StopState("remote:origin/main:abc"), {}), [])
        old = StopState("remote:origin/main:abc")
        new = StopState("remote:origin/main:def")
        self.assertEqual(
            bypass_lines(old, new, {}),
            [BASE_MOVED.format(old="remote:origin/main:abc", new="remote:origin/main:def")],
        )
        cut_old, cut_new = (
            StopState("remote:origin/main:" + "a" * 40),
            StopState("remote:origin/main:" + "b" * 40),
        )
        self.assertEqual(
            bypass_lines(cut_old, cut_new, {}),
            [
                BASE_MOVED.format(
                    old="remote:origin/main:" + "a" * 12,
                    new="remote:origin/main:" + "b" * 12,
                )
            ],
        )
        env = {"TOPDOWN_FUTURE_SWITCH": "1", "PATH": "x"}
        with mock.patch(
            "topdown.shell.stop_report.LOOSENING_VARS", frozenset({"TOPDOWN_FUTURE_SWITCH"})
        ):
            self.assertIn(
                ENV_ACTIVE.format(names="TOPDOWN_FUTURE_SWITCH"),
                bypass_lines(None, StopState("b"), env),
            )

    def test_pending_lines_are_capped(self) -> None:
        rows = [("a.py", index + 1, "CANON-05/nested-ternary") for index in range(12)]
        lines = pending_lines(rows)
        self.assertEqual(len(lines), 12)
        self.assertEqual(lines[-1], "  +2 more")
        self.assertEqual(pending_lines([]), [])

    def test_loop_guard_skip_names_the_error(self) -> None:
        self.assertEqual(
            skip_lines("boom.", report_only=True), [LOOP_GUARD_ERROR.format(error="boom")]
        )
        self.assertIn("skipped: boom", skip_lines("boom.", report_only=False)[0])

    def test_deduped_warn_lines_summarizes_unchanged_warnings(self) -> None:
        self.assertEqual(deduped_warn_lines([], 0, None), ([], ""))
        rendered = ["warn a.py:1: [LLM-06/unlinked-todo] todo"]
        shown, digest = deduped_warn_lines(rendered, 1, None)
        self.assertEqual(shown, rendered)
        self.assertEqual(digest, warn_digest(rendered))
        same_state = StopState("head:HEAD:HEAD", digest)
        repeat, repeat_digest = deduped_warn_lines(rendered, 1, same_state)
        self.assertEqual(repeat, [SAME_WARNS.format(count=1, noun="warning")])
        self.assertEqual(repeat_digest, digest)
        many, _ = deduped_warn_lines(rendered, 3, same_state)
        self.assertEqual(many, [SAME_WARNS.format(count=3, noun="warnings")])
        changed = ["warn a.py:2: [LLM-06/unlinked-todo] other"]
        shown_changed, changed_digest = deduped_warn_lines(changed, 1, same_state)
        self.assertEqual(shown_changed, changed)
        self.assertNotEqual(changed_digest, digest)


class StopReportFlowTests(GitRepoCase):
    def _start(self, *, remote: bool = False) -> None:
        self.write("topdown.toml", T)
        self.write("a.py", "X = 1\n")
        self.commit_all()
        if remote:
            self.make_remote()

    def _message(self, result: subprocess.CompletedProcess[str]) -> str:
        return json.loads(result.stdout)["systemMessage"]

    def test_state_round_trip(self) -> None:
        state = StopState("a:b:c", "abc123")
        self.assertIsNone(write_state(self.root, state))
        self.assertEqual(read_state(self.root), state)
        state_file = self.root / ".topdown" / "stop-state.json"
        state_file.write_text(json.dumps({"base": "a:b:c"}), encoding="utf-8")
        self.assertEqual(read_state(self.root), StopState("a:b:c", ""))
        state_file.write_text(json.dumps({"base": "a:b:c", "warn_hash": 99}), encoding="utf-8")
        self.assertEqual(read_state(self.root), StopState("a:b:c", ""))

    def test_exit_zero_stop_dedups_unchanged_warnings_on_system_message(self) -> None:
        self._start()
        self.write("w.py", "# TODO: tidy up\ndef f(value: int) -> int:\n    return value\n")
        first = self.stop()
        self.assertEqual(first.returncode, 0, first.stderr)
        first_payload = json.loads(first.stdout)
        self.assertIn("systemMessage", first_payload)
        self.assertNotIn("decision", first_payload)
        self.assertIn("warn w.py:", first_payload["systemMessage"])
        self.assertIn("comparing against HEAD", first_payload["systemMessage"])
        saved = read_state(self.root)
        self.assertIsNotNone(saved)
        self.assertTrue(saved and saved.warn_hash)

        second = self.stop()
        self.assertEqual(second.returncode, 0, second.stderr)
        second_msg = self._message(second)
        self.assertEqual(second_msg, SAME_WARNS.format(count=1, noun="warning"))
        self.assertNotIn("warn w.py:", second_msg)
        self.assertNotIn("comparing against HEAD", second_msg)

        # Changing the warnings prints full lines again without re-printing the base notice
        self.write(
            "w.py",
            "# TODO: tidy up\n# TODO: second note\ndef f(value: int) -> int:\n    return value\n",
        )
        third = self.stop()
        self.assertEqual(third.returncode, 0, third.stderr)
        third_msg = self._message(third)
        self.assertIn("warn w.py:", third_msg)
        self.assertNotIn("same 1 warning", third_msg)
        self.assertNotIn("comparing against HEAD", third_msg)

        # Clearing warnings resets warn_hash so reappearing warnings print in full
        self.write("w.py", "def f(value: int) -> int:\n    return value\n")
        cleared = self.stop()
        self.assertEqual(cleared.returncode, 0, cleared.stderr)
        self.assertEqual(cleared.stdout, "")
        cleared_state = read_state(self.root)
        self.assertEqual(cleared_state.warn_hash if cleared_state else None, "")

        self.write("w.py", "# TODO: tidy up\ndef f(value: int) -> int:\n    return value\n")
        fourth = self.stop()
        self.assertEqual(fourth.returncode, 0, fourth.stderr)
        self.assertIn("warn w.py:", self._message(fourth))

    def test_a_deleted_state_file_still_names_the_base(self) -> None:
        self._start(remote=True)
        self.stop()
        state_file = self.root / ".topdown" / "stop-state.json"
        self.write("README.md", "x\n")
        self.commit_all("more")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.assertIn("the comparison base changed", self._message(self.stop()))
        self.assertEqual(self.stop().stdout, "")
        self.git("remote", "remove", "origin")
        state_file.unlink()
        self.assertIn("comparing against HEAD", self._message(self.stop()))
        self.assertEqual(self.stop().stdout, "")

    def test_deleted_config_blocks_as_unhealthy(self) -> None:
        self._start()
        (self.root / "topdown.toml").unlink()
        result = self.stop()
        self.assertEqual(result.returncode, 2)
        self.assertIn(CONFIG_REMOVED, result.stderr)

    def test_pending_waiver_listed(self) -> None:
        self._start()
        self.write("a.py", W + NESTED)
        result = self.stop()
        self.assertEqual(result.returncode, 2)
        self.assertIn(PENDING_HEADER.format(count=1), result.stderr)
        self.assertIn("a.py:1", result.stderr)

    def test_consecutive_blocked_stops_dedup_head_fallback_notice(self) -> None:
        self._start()
        self.write("w.py", "# TODO: tidy up\ndef f(value: int) -> int:\n    return value\n")
        clean_warn = self.stop()
        self.assertEqual(clean_warn.returncode, 0, clean_warn.stderr)
        prior_state = read_state(self.root)
        self.assertIsNotNone(prior_state)
        assert prior_state is not None
        self.assertTrue(prior_state.warn_hash)

        # Fresh state: first blocked stop prints the base notice and records base
        (self.root / ".topdown" / "stop-state.json").unlink()
        self.write("a.py", NESTED)
        first = self.stop()
        self.assertEqual(first.returncode, 2)
        self.assertIn("comparing against HEAD", first.stderr)
        self.assertEqual(read_state(self.root), StopState("head:HEAD:HEAD", ""))

        # Second consecutive blocked stop does not re-print the base notice
        second = self.stop()
        self.assertEqual(second.returncode, 2)
        self.assertNotIn("comparing against HEAD", second.stderr)

        # A blocked stop after an exit-0 warning stop preserves warn_hash untouched
        write_state(self.root, prior_state)
        third = self.stop()
        self.assertEqual(third.returncode, 2)
        self.assertEqual(read_state(self.root), prior_state)

    def test_blocked_stop_respects_log_false(self) -> None:
        self.write("topdown.toml", T + "[hook]\nlog = false\n")
        self.write("a.py", "X = 1\n")
        self.commit_all()
        self.write("a.py", NESTED)
        first = self.stop()
        self.assertEqual(first.returncode, 2)
        self.assertIn("comparing against HEAD", first.stderr)
        self.assertFalse((self.root / ".topdown" / "stop-state.json").exists())
        self.assertFalse((self.root / ".topdown" / "events.jsonl").exists())
        self.assertIsNone(read_state(self.root))
        second = self.stop()
        self.assertEqual(second.returncode, 2)
        self.assertIn("comparing against HEAD", second.stderr)
        self.assertFalse((self.root / ".topdown" / "stop-state.json").exists())
        self.assertFalse((self.root / ".topdown" / "events.jsonl").exists())
        self.assertIsNone(read_state(self.root))

    def test_head_fallback_notice_once(self) -> None:
        self._start()
        first = self.stop()
        self.assertEqual(first.returncode, 0)
        self.assertIn("comparing against HEAD", self._message(first))
        self.assertEqual(self.stop().stdout, "")

    def test_env_override_reported(self) -> None:
        self._start()
        result = self.stop(extra_env={"TOPDOWN_FUTURE_SWITCH": "1"})
        self.assertNotIn(ENV_ACTIVE.split("{", 1)[0], self._message(result))

    def test_loop_guard_lists_pending_waivers(self) -> None:
        self._start()
        self.write("a.py", W + NESTED)
        result = self.stop(stop_hook_active=True)
        self.assertEqual(result.returncode, 0)
        self.assertIn(PENDING_HEADER.format(count=1), self._message(result))

    def test_loop_guard_counts_the_blocks_and_keeps_the_tail_last(self) -> None:
        self._start()
        self.stop()  # records the stop state, so no base notice is added after the tail
        self.write("b.py", "Y = 2\n")
        trade = "this change cut B from 30% to 10%."
        blocking = (Violation("b.py", 1, "CANON-05", "m", "nested-ternary"),)
        payload = json.dumps({"cwd": str(self.root), "stop_hook_active": True})
        verdict = HookVerdict(blocking, (), ())
        judgement = StopJudgement(verdict, (), trade, 1)
        buffer = io.StringIO()
        with (
            mock.patch("topdown.shell.stop_judge.judge_changed", return_value=(judgement, None)),
            contextlib.redirect_stdout(buffer),
        ):
            code = stop_check.run_stop_check(payload)
        self.assertEqual(code, 0)
        message = json.loads(buffer.getvalue())["systemMessage"]
        self.assertTrue(message.startswith(LOOP_GUARD.format(count=1)))
        self.assertEqual(message.splitlines()[-1], trade)


if __name__ == "__main__":
    unittest.main()
