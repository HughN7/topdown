"""Stop reports pending waivers and visible bypass moves (Wave 8 E.19, spec R6/R11/R12)."""

from __future__ import annotations

import json
import subprocess
import unittest

from tests.unit._gitrepo import GitRepoCase
from topdown.shell.stop_check import LOOP_GUARD_ERROR, SYNTAX_GUARD, skip_lines
from topdown.shell.stop_report import (
    BASE_MOVED,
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
        self.assertEqual(bypass_lines(None, StopState("remote:origin/main:abc", "c:h"), {}), [])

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
        env = {"TOPDOWN_LOCK_CONFIGS": "1", "PATH": "x"}
        self.assertIn(
            "Topdown: TOPDOWN_* override active: TOPDOWN_LOCK_CONFIGS.",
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
        self.assertTrue(SYNTAX_GUARD)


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
        self.assertEqual(self.stop().stdout, "")
        self.write("README.md", "x\n")
        self.commit_all("more")
        write_trust(self.root)
        self.assertIn("the trust point moved", self._message(self.stop()))

    def test_trust_deletion_reported(self) -> None:
        self._start()
        self.assertEqual(self.stop().stdout, "")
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
        self._start(trust=False)
        self.assertIn("comparing against HEAD", self._message(self.stop()))
        self.assertEqual(self.stop().stdout, "")

    def test_env_override_reported(self) -> None:
        self._start()
        result = self.stop(extra_env={"TOPDOWN_LOCK_CONFIGS": "1"})
        self.assertIn("TOPDOWN_LOCK_CONFIGS", self._message(result))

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


if __name__ == "__main__":
    unittest.main()
