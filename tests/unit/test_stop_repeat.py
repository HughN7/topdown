"""Stop: the same blocking findings as the last blocked Stop of a session print a short form."""

from __future__ import annotations

import json

from tests.unit._gitrepo import GitRepoCase
from topdown.core.models import Violation
from topdown.core.report.diff_findings import HookVerdict
from topdown.core.report.events import stop_event
from topdown.core.report.stop_identity import findings_hash, repeated_block, same_findings_lines
from topdown.shell.event_log import LOG_DIR, LOG_FILE
from topdown.shell.stop_reach import _last_clear_stop
from topdown.shell.trust import write_trust

T = "[thresholds]\nrequire_tier_tags = false\n"
CLEAN = "def f(a: int) -> int:\n    return a\n"
NESTED_TWO = (
    "def first(a: int) -> int:\n    return (1 if a else 2) if a else 3\n\n\n"
    "def second(a: int) -> int:\n    return (4 if a else 5) if a else 6\n"
)
NESTED_THREE = NESTED_TWO + (
    "\n\ndef third(a: int) -> int:\n    return (7 if a else 8) if a else 9\n"
)
BLOCKED = 2
HINT_MARK = "->"
SAME_TWO = "same 2 findings as the last blocked Stop"


def _finding(path: str = "a.py", line: int = 3, rule: str = "CANON-05") -> Violation:
    return Violation(path, line, rule, "msg -> hint", category="x", symbol="f")


class StopIdentityUnitTests(GitRepoCase):
    def test_hash_ignores_order_and_hint_text_but_not_the_line(self) -> None:
        first, second = _finding(line=3), _finding(line=9)
        self.assertEqual(findings_hash([first, second]), findings_hash([second, first]))
        reworded = Violation("a.py", 3, "CANON-05", "msg -> other words", category="x", symbol="f")
        self.assertEqual(findings_hash([reworded]), findings_hash([first]))
        self.assertNotEqual(findings_hash([_finding(line=4)]), findings_hash([first]))

    def test_hash_sees_a_changed_measurement_and_a_changed_level_but_not_the_hint(self) -> None:
        base = Violation("a.py", 3, "R", "depth 5 -> flatten it", category="x", symbol="f")
        reworded_hint = Violation(
            "a.py", 3, "R", "depth 5 -> other words", category="x", symbol="f"
        )
        measured = Violation("a.py", 3, "R", "depth 6 -> flatten it", category="x", symbol="f")
        warned = Violation(
            "a.py", 3, "R", "depth 5 -> flatten it", category="x", symbol="f", level="warn"
        )
        self.assertEqual(findings_hash([base]), findings_hash([reworded_hint]))
        self.assertNotEqual(findings_hash([base]), findings_hash([measured]))
        self.assertNotEqual(findings_hash([base]), findings_hash([warned]))

    def test_short_lines_are_locations_then_the_count(self) -> None:
        lines = same_findings_lines([_finding(line=3), _finding(line=9)])
        self.assertEqual(lines[:2], ["a.py:3 [CANON-05/x]", "a.py:9 [CANON-05/x]"])
        self.assertEqual(lines[2], SAME_TWO)
        self.assertFalse(any(HINT_MARK in line for line in lines))

    def test_repeated_block_needs_the_last_event_of_the_session_to_match(self) -> None:
        stop = {"event": "stop", "outcome": "blocked", "session": "s1", "findings_hash": "h"}
        later_clear = {"event": "stop", "outcome": "clean", "session": "s1"}
        other = {"event": "stop", "outcome": "clean", "session": "s2"}
        self.assertTrue(repeated_block([stop], "s1", "h"))
        self.assertTrue(repeated_block([stop, other], "s1", "h"))  # another session's stop
        self.assertFalse(repeated_block([stop, later_clear], "s1", "h"))
        self.assertFalse(repeated_block([stop], "s2", "h"))
        self.assertFalse(repeated_block([stop], "", "h"))
        self.assertFalse(repeated_block([stop], "s1", "g"))
        self.assertFalse(repeated_block([stop], "s1", ""))

    def test_forged_values_are_ignored(self) -> None:
        for forged in (7, None, ["h"], {"h": 1}, True):
            with self.subTest(forged=forged):
                event = {
                    "event": "stop",
                    "outcome": "blocked",
                    "session": "s",
                    "findings_hash": forged,
                }
                self.assertFalse(repeated_block([event], "s", "h"))
        clear = {"event": "stop", "outcome": "clean", "session": "s", "findings_hash": "h"}
        self.assertFalse(repeated_block([clear], "s", "h"))
        edit = {"event": "edit", "outcome": "blocked", "session": "s", "findings_hash": "h"}
        self.assertFalse(repeated_block([edit], "s", "h"))

    def test_only_a_blocked_stop_event_carries_the_hash(self) -> None:
        verdict = HookVerdict((), (), ())
        common = {
            "ts": "t",
            "verdict": verdict,
            "files": 1,
            "ms": 1,
            "version": "v",
            "session": "s",
        }
        blocked = stop_event(outcome="blocked", findings_hash="h", **common)  # type: ignore[arg-type]
        clean = stop_event(outcome="clean", findings_hash="h", **common)  # type: ignore[arg-type]
        bare = stop_event(outcome="blocked", **common)  # type: ignore[arg-type]
        self.assertEqual(blocked["findings_hash"], "h")
        self.assertNotIn("findings_hash", clean)
        self.assertNotIn("findings_hash", bare)

    def test_hash_does_not_change_last_clear_stop(self) -> None:
        events = [
            {"event": "stop", "outcome": "clean", "ts": "2026-01-01T00:00:00", "session": "s"},
            {"event": "stop", "outcome": "blocked", "ts": "2026-01-02T00:00:00", "session": "s"},
        ]
        hashed = [{**event, "findings_hash": "h"} for event in events]
        self.assertEqual(_last_clear_stop(events, "s"), _last_clear_stop(hashed, "s"))
        self.assertEqual(_last_clear_stop(hashed, "s"), "2026-01-01T00:00:00")
        forged = [{**events[1], "findings_hash": "h"}]
        self.assertEqual(_last_clear_stop(forged, "s"), "")  # a hash on a block clears nothing


class StopRepeatTests(GitRepoCase):
    def _start(self, config: str = T) -> None:
        self.write("topdown.toml", config)
        self.write("a.py", CLEAN)
        self.commit_all()
        write_trust(self.root)
        self.write("b.py", NESTED_TWO)

    def _log_path(self):
        return self.root / LOG_DIR / LOG_FILE

    def _stop_events(self) -> list[dict[str, object]]:
        lines = self._log_path().read_text(encoding="utf-8").splitlines()
        events = [json.loads(line) for line in lines if line.strip()]
        return [event for event in events if event.get("event") == "stop"]

    def test_second_identical_block_prints_short_form(self) -> None:
        self._start()
        first = self.stop(session_id="s1")
        second = self.stop(session_id="s1")
        self.assertEqual((first.returncode, second.returncode), (BLOCKED, BLOCKED))
        self.assertIn(HINT_MARK, first.stderr)
        self.assertNotIn("same 2 findings", first.stderr)
        self.assertIn("b.py:2 [CANON-05/nested-ternary]", second.stderr)
        self.assertIn("b.py:6 [CANON-05/nested-ternary]", second.stderr)
        self.assertIn(SAME_TWO, second.stderr)
        self.assertNotIn("block b.py", second.stderr)

    def test_changed_finding_prints_full_message(self) -> None:
        self._start()
        self.stop(session_id="s1")
        self.write("b.py", NESTED_THREE)
        again = self.stop(session_id="s1")
        self.assertEqual(again.returncode, BLOCKED)
        self.assertNotIn("same 3 findings", again.stderr)
        self.assertIn("block b.py:2: [CANON-05/nested-ternary]", again.stderr)

    def test_other_session_never_short(self) -> None:
        self._start()
        self.stop(session_id="s1")
        other = self.stop(session_id="s2")
        self.assertEqual(other.returncode, BLOCKED)
        self.assertNotIn("same 2 findings", other.stderr)
        self.assertIn("block b.py:2:", other.stderr)

    def test_empty_session_never_short(self) -> None:
        self._start()
        self.stop()
        again = self.stop()
        self.assertEqual(again.returncode, BLOCKED)
        self.assertNotIn("same 2 findings", again.stderr)
        self.assertIn("block b.py:2:", again.stderr)

    def test_log_off_never_short(self) -> None:
        self._start(T + "[hook]\nlog = false\n")
        self.stop(session_id="s1")
        again = self.stop(session_id="s1")
        self.assertEqual(again.returncode, BLOCKED)
        self.assertNotIn("same 2 findings", again.stderr)
        self.assertIn("block b.py:2:", again.stderr)
        self.assertFalse(self._log_path().exists())

    def test_forged_hash_on_clear_stop_ignored(self) -> None:
        self._start()
        self.stop(session_id="s1")
        events = self._stop_events()
        forged = {**events[-1], "outcome": "clean"}
        self._log_path().write_text(json.dumps(forged) + "\n", encoding="utf-8")
        again = self.stop(session_id="s1")
        self.assertEqual(again.returncode, BLOCKED)
        self.assertNotIn("same 2 findings", again.stderr)

    def test_non_string_hash_ignored(self) -> None:
        self._start()
        self.stop(session_id="s1")
        base = self._stop_events()[-1]
        for forged in (7, None, ["x"]):
            with self.subTest(forged=forged):
                record = {**base, "findings_hash": forged}
                self._log_path().write_text(json.dumps(record) + "\n", encoding="utf-8")
                again = self.stop(session_id="s1")
                self.assertEqual(again.returncode, BLOCKED)
                self.assertNotIn("same 2 findings", again.stderr)

    def test_corrupt_and_partial_log_lines_ignored(self) -> None:
        self._start()
        self.stop(session_id="s1")
        good = self._log_path().read_text(encoding="utf-8").splitlines()[-1]
        garbage = 'not json at all\n{"event": "stop", "outcome": \n[1, 2\n\x00\x01\n'
        for body in (garbage, good[: len(good) // 2] + "\n" + garbage):
            with self.subTest(body=body[:12]):
                self._log_path().write_text(body, encoding="utf-8")
                again = self.stop(session_id="s1")
                self.assertEqual(again.returncode, BLOCKED)
                self.assertNotIn("same 2 findings", again.stderr)
                self.assertIn("block b.py:2:", again.stderr)

    def test_forged_hash_can_only_shorten_text(self) -> None:
        self._start()
        self.stop(session_id="s1")
        forged = self._stop_events()[-1]
        self._log_path().unlink()
        self._log_path().write_text(json.dumps(forged) + "\n", encoding="utf-8")
        again = self.stop(session_id="s1")
        self.assertEqual(again.returncode, BLOCKED)  # the findings still block
        self.assertIn(SAME_TWO, again.stderr)  # the count is the live count, not the logged one
        self.write("b.py", NESTED_THREE)
        three = self.stop(session_id="s1")
        self.assertEqual(three.returncode, BLOCKED)
        self.assertNotIn("same", three.stderr)

    def test_clear_stop_between_blocks_resets(self) -> None:
        self._start()
        self.stop(session_id="s1")
        self.write("b.py", CLEAN)
        self.assertEqual(self.stop(session_id="s1").returncode, 0)
        self.write("b.py", NESTED_TWO)
        again = self.stop(session_id="s1")
        self.assertEqual(again.returncode, BLOCKED)
        self.assertNotIn("same 2 findings", again.stderr)
        self.assertIn("block b.py:2:", again.stderr)

    def test_blocked_event_stores_hash_and_clear_event_does_not(self) -> None:
        self._start()
        self.stop(session_id="s1")
        self.write("b.py", CLEAN)
        self.stop(session_id="s1")
        blocked, clear = self._stop_events()
        self.assertIsInstance(blocked.get("findings_hash"), str)
        self.assertNotIn("findings_hash", clear)

    def test_loop_guard_path_unchanged(self) -> None:
        self._start()
        self.stop(session_id="s1")
        guard = self.stop(session_id="s1", stop_hook_active=True)
        self.assertEqual(guard.returncode, 0)
        self.assertNotIn("same 2 findings", guard.stdout + guard.stderr)
        self.assertIn("2 block finding(s) remain", guard.stdout)
        self.assertIn("CANON-05/nested-ternary", guard.stdout)

    def test_a_changed_measurement_on_the_same_line_prints_in_full(self) -> None:
        self.write("topdown.toml", T)
        self.write("a.py", CLEAN)
        self.commit_all()
        write_trust(self.root)
        body = (
            "def f(a: int, b: int, c: int, d: int, e: int, g: int, h: int) -> int:\n    return a\n"
        )
        self.write("b.py", body)
        first = self.stop(session_id="s1")
        self.assertEqual(first.returncode, BLOCKED)
        self.write("b.py", body.replace("g: int, h: int", "g: int, h: int, i: int, j: int"))
        again = self.stop(session_id="s1")
        self.assertEqual(again.returncode, BLOCKED)
        self.assertNotIn("same 1 findings", again.stderr)
