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
from topdown.shell.stop_check import LOOP_GUARD_ERROR, SYNTAX_GUARD, skip_lines
from topdown.shell.stop_outcome import StopJudgement
from topdown.shell.stop_report import (
    BASE_MOVED,
    TRUST_INVALID,
    StopState,
    bypass_lines,
    pending_lines,
    read_state,
    write_state,
)
from topdown.shell.trust import TRUST_DIR, TRUST_NAME, write_trust

T = "require_tier_tags = false\n"
NESTED = "def f(a: int) -> int:\n    return (1 if a else 2) if a else 3\n"
W = '# topdown-ignore(CANON-05/nested-ternary, reason="legacy wire format")\n'


class StopReportTests(unittest.TestCase):
    def test_first_stop_has_no_moves(self) -> None:
        self.assertEqual(bypass_lines(None, StopState("remote:origin/main:abc", ""), {}), [])

    def test_unrecorded_stop_names_a_non_default_setup(self) -> None:
        state = StopState("trust:trust point:" + "a" * 40, "b" * 40 + ":h", True)
        lines = bypass_lines(None, state, {})
        self.assertEqual(
            lines,
            [
                "Topdown: comparing against trust point "
                + "a" * 12
                + "; trust point "
                + "b" * 12
                + "."
            ],
        )
        head = bypass_lines(None, StopState("head:HEAD:HEAD", ""), {})
        self.assertEqual(head, ["Topdown: comparing against HEAD; trust point none."])
        remote_trust = bypass_lines(None, StopState("remote:origin/main:abc", "c:h", True), {})
        self.assertIn("comparing against origin/main abc; trust point c", remote_trust[0])

    def test_base_moved(self) -> None:
        old = StopState("remote:origin/main:abc", "c:h")
        new = StopState("remote:origin/main:def", "c:h")
        self.assertEqual(
            bypass_lines(old, new, {}),
            [BASE_MOVED.format(old="remote:origin/main:abc", new="remote:origin/main:def")],
        )

    def test_base_moved_cuts_full_shas(self) -> None:
        old = StopState("trust:t:" + "a" * 40, "")
        new = StopState("trust:t:" + "b" * 40, "")
        self.assertEqual(
            bypass_lines(old, new, {}),
            [BASE_MOVED.format(old="trust:t:" + "a" * 12, new="trust:t:" + "b" * 12)],
        )

    def test_trust_moved(self) -> None:
        lines = bypass_lines(StopState("b", "c:h", True), StopState("b", "d:h", True), {})
        self.assertEqual(len(lines), 1)
        self.assertIn("the trust point moved", lines[0])

    def test_trust_deleted(self) -> None:
        lines = bypass_lines(StopState("b", "c:h", True), StopState("b", "", False), {})
        self.assertEqual(
            lines, ["Topdown: the trust file .topdown/trust.toml was deleted since the last stop."]
        )

    def test_env_names_only(self) -> None:
        env = {"TOPDOWN_FUTURE_SWITCH": "1", "PATH": "x"}
        with mock.patch(
            "topdown.shell.stop_report.LOOSENING_VARS", frozenset({"TOPDOWN_FUTURE_SWITCH"})
        ):
            self.assertIn(
                "Topdown: TOPDOWN_* override active: TOPDOWN_FUTURE_SWITCH.",
                bypass_lines(None, StopState("b", ""), env),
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


class StopReportFlowTests(GitRepoCase):
    def _start(self, trust: bool = True) -> None:
        self.write("topdown.toml", T)
        self.write("a.py", "X = 1\n")
        self.commit_all()
        if trust:
            write_trust(self.root)

    def _message(self, result: subprocess.CompletedProcess[str]) -> str:
        return json.loads(result.stdout)["systemMessage"]

    def test_state_round_trip(self) -> None:
        state = StopState("a:b:c", "d:e", True)
        self.assertIsNone(write_state(self.root, state))
        self.assertEqual(read_state(self.root), state)

    def test_trust_move_reported(self) -> None:
        self._start()
        self.assertIn("comparing against", self._message(self.stop()))
        self.assertEqual(self.stop().stdout, "")
        self.write("README.md", "x\n")
        self.commit_all("more")
        write_trust(self.root)
        self.assertIn("the trust point moved", self._message(self.stop()))

    def _tamper_trust(self) -> None:
        path = self.root / TRUST_DIR / TRUST_NAME
        text = path.read_text(encoding="utf-8")
        path.write_text(text.replace("require_tier_tags = false", "x = 1"), encoding="utf-8")

    def test_tampered_trust_reported_without_a_remote(self) -> None:
        self._start()
        self.stop()
        self._tamper_trust()
        result = self.stop()  # no remote and no valid trust: an unhealthy setup blocks
        self.assertEqual(result.returncode, 2)
        self.assertIn("trust file is invalid or was changed by hand", result.stderr)

    def test_tampered_trust_reported_with_a_remote(self) -> None:
        self._start()
        self.make_remote()
        self.stop()
        self._tamper_trust()
        self.assertIn(TRUST_INVALID, self._message(self.stop()))
        self.assertIn(TRUST_INVALID, self._message(self.stop()))  # reported every stop

    def test_deleted_state_after_remote_move_still_names_the_base(self) -> None:
        self._start()
        self.make_remote()
        self.stop()
        self.write("README.md", "x\n")
        self.commit_all("more")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        (self.root / ".topdown" / "stop-state.json").unlink()
        self.assertIn("comparing against origin/main", self._message(self.stop()))
        self.assertEqual(self.stop().stdout, "")

    def test_deleted_state_after_remote_removal_names_the_base(self) -> None:
        self._start()
        self.make_remote()
        self.stop()
        self.git("remote", "remove", "origin")
        (self.root / ".topdown" / "stop-state.json").unlink()
        self.assertIn("comparing against trust point", self._message(self.stop()))

    def test_deleted_state_after_trust_repoint_names_the_trust(self) -> None:
        self._start()
        self.stop()
        self.write("README.md", "x\n")
        self.commit_all("more")
        write_trust(self.root)
        (self.root / ".topdown" / "stop-state.json").unlink()
        message = self._message(self.stop())
        self.assertIn("comparing against trust point", message)
        self.assertIn("; trust point ", message)

    def test_trust_deletion_reported(self) -> None:
        self._start()
        self.make_remote()
        self.stop()
        (self.root / TRUST_DIR / TRUST_NAME).unlink()
        self.assertIn("was deleted since the last stop", self._message(self.stop()))

    def test_pending_waiver_listed(self) -> None:
        self._start()
        self.write("a.py", W + NESTED)
        result = self.stop()
        self.assertEqual(result.returncode, 2)
        self.assertIn("1 new waiver(s) not applied", result.stderr)
        self.assertIn("a.py:1", result.stderr)

    def test_blocked_stop_does_not_write_state(self) -> None:
        self._start()
        self.write("a.py", NESTED)
        self.assertEqual(self.stop().returncode, 2)
        self.assertIsNone(read_state(self.root))

    def test_head_fallback_notice_once(self) -> None:
        self._start(trust=False)  # no trust point and no remote: every stop blocks, not once
        for _ in range(2):
            result = self.stop()
            self.assertEqual(result.returncode, 2)
            self.assertIn("no remote and no trust point", result.stderr)

    def test_env_override_reported(self) -> None:
        self._start()
        result = self.stop(extra_env={"TOPDOWN_FUTURE_SWITCH": "1"})
        self.assertNotIn("override active", self._message(result))

    def test_untrusted_config_reported(self) -> None:
        self.write("README.md", "x\n")
        self.commit_all()
        self.write("topdown.toml", T)
        write_trust(self.root)
        self.write("topdown.toml", "require_tier_tags = true\n")
        self.assertIn("differs from the trust point", self._message(self.stop()))

    def test_loop_guard_lists_pending_waivers(self) -> None:
        self._start()
        self.write("a.py", W + NESTED)
        result = self.stop(stop_hook_active=True)
        self.assertEqual(result.returncode, 0)
        self.assertIn("1 new waiver(s) not applied", self._message(result))
        self.assertIn("not applied until a human approves it", self._message(result))

    def test_loop_guard_lists_the_syntax_line_and_keeps_the_tail_last(self) -> None:
        self._start()
        self.stop()  # records the stop state, so no base notice is added after the tail
        self.write("b.py", "Y = 2\n")
        trade = "this change cut B from 30% to 10%."
        blocking = (Violation("b.py", 1, "CANON-05", "m", "nested-ternary"),)
        payload = json.dumps({"cwd": str(self.root), "stop_hook_active": True})
        for findings, count in (((), 1), (blocking, 2)):
            verdict = HookVerdict(findings, (), (), syntax_blocked=True)
            judgement = StopJudgement(verdict, (), trade, 1)
            buffer = io.StringIO()
            with (
                mock.patch(
                    "topdown.shell.stop_judge.judge_changed", return_value=(judgement, None)
                ),
                contextlib.redirect_stdout(buffer),
            ):
                code = stop_check.run_stop_check(payload)
            self.assertEqual(code, 0)
            message = json.loads(buffer.getvalue())["systemMessage"]
            self.assertTrue(message.startswith(f"Topdown: {count} block finding(s) remain"))
            lines = message.splitlines()
            self.assertIn(SYNTAX_GUARD, lines)
            self.assertEqual(lines[-1], trade)


if __name__ == "__main__":
    unittest.main()
