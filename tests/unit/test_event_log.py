"""Local event log `.topdown/events.jsonl`: one record per hook decision, never source text
(Task 1.13, spec 7.1.5)."""

from __future__ import annotations

import contextlib
import io
import itertools
import json
import os
import subprocess
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from tests.conformance.test_conformance import GIT_IDENTITY
from topdown.core.models import Violation
from topdown.core.report.diff_findings import HookVerdict
from topdown.core.report.events import edit_event, edit_outcome
from topdown.shell.event_log import append_event, read_events
from topdown.shell.hook import run_hook_payload

ORDER_BAD = (
    "def leaf_step(value: int) -> int:\n    return value + 1\n\n\n"
    "def orchestrate(value: int) -> int:\n    return leaf_step(value)\n"
)
ORDER_GOOD = (
    "def orchestrate(value: int) -> int:\n    return leaf_step(value)\n\n\n"
    "def leaf_step(value: int) -> int:\n    return value + 1\n"
)
DEFAULT_CONFIG = "require_tier_tags = false\n"
LOG_OFF_CONFIG = "require_tier_tags = false\n\n[hook]\nlog = false\n"
TINY_BUDGET_CONFIG = "require_tier_tags = false\n\n[hook]\nbudget_ms = 1\n"
BLOCK_FINDING = Violation(
    "a.py", 3, "CANON-01", "SOURCE-TEXT-MARKER", category="order", symbol="module:a/f"
)
WARN_FINDING = Violation("a.py", 9, "CANON-01", "warn text", category="fn-lines", level="warn")


def _record(verdict: HookVerdict, *, legacy: int = 0, block_on: str = "new") -> dict[str, object]:
    return edit_event(
        ts="2026-11-28T00:00:00+00:00",
        rel_path="a.py",
        outcome=edit_outcome(verdict),
        verdict=verdict,
        legacy=legacy,
        ms=7,
        version="0.6.0",
        block_on=block_on,
    )


class EditEventTests(unittest.TestCase):
    def test_record_carries_decision_counts_mode_and_timing(self) -> None:
        verdict = HookVerdict((BLOCK_FINDING,), (WARN_FINDING,), (), preexisting=2)
        event = _record(verdict, legacy=2, block_on="touched")
        self.assertEqual(event["event"], "edit")
        self.assertEqual(event["file"], "a.py")
        self.assertEqual(event["outcome"], "blocked")
        self.assertEqual(event["new_block"], ["CANON-01/order"])
        self.assertEqual(event["warn"], ["CANON-01/fn-lines"])
        self.assertEqual(event["legacy"], 2)
        self.assertEqual(event["block_on"], "touched")
        self.assertEqual(event["ms"], 7)
        self.assertEqual(event["topdown"], "0.6.0")
        self.assertEqual(
            event["findings"][0],
            {
                "key": "CANON-01/order",
                "path": "a.py",
                "line": 3,
                "symbol": "module:a/f",
                "level": "block",
                "new": True,
            },
        )

    def test_record_never_carries_finding_messages(self) -> None:
        event = _record(HookVerdict((BLOCK_FINDING,), (), ()))
        self.assertNotIn("SOURCE-TEXT-MARKER", json.dumps(event))

    def test_partial_verdict_names_skipped_phases(self) -> None:
        verdict = HookVerdict((), (WARN_FINDING,), (), skipped=("HEAD comparison",))
        event = _record(verdict)
        self.assertEqual(event["outcome"], "partial")
        self.assertEqual(event["skipped"], ["HEAD comparison"])

    def test_outcome_priority(self) -> None:
        self.assertEqual(edit_outcome(None), "error")
        self.assertEqual(edit_outcome(HookVerdict((), (), ())), "clean")
        self.assertEqual(edit_outcome(HookVerdict((), (WARN_FINDING,), ())), "warned")
        blocked_partial = HookVerdict((BLOCK_FINDING,), (), (), skipped=("outline",))
        self.assertEqual(edit_outcome(blocked_partial), "blocked")


class EventStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.root = Path(temp_dir.name)

    def test_append_creates_directory_and_gitignore(self) -> None:
        self.assertIsNone(append_event(self.root, {"event": "edit"}))
        ignore = self.root / ".topdown" / ".gitignore"
        self.assertEqual(ignore.read_text(encoding="utf-8"), "*\n!.gitignore\n!trust.toml\n")

    def test_append_returns_reason_instead_of_raising(self) -> None:
        (self.root / ".topdown").write_text("a file, not a directory", encoding="utf-8")
        self.assertIsNotNone(append_event(self.root, {"event": "edit"}))

    def test_read_events_missing_log_is_empty(self) -> None:
        self.assertEqual(read_events(self.root), ((), 0))

    def test_read_events_skips_bad_lines(self) -> None:
        log_dir = self.root / ".topdown"
        log_dir.mkdir()
        lines = ['{"event": "edit"}', "not json", "[1, 2]", "", '{"event": "stop"}']
        (log_dir / "events.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
        events, skipped = read_events(self.root)
        self.assertEqual(events, ({"event": "edit"}, {"event": "stop"}))
        self.assertEqual(skipped, 2)


class HookEventLogTests(unittest.TestCase):
    def setUp(self) -> None:
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.root = Path(temp_dir.name)
        ceiling = mock.patch.dict(os.environ, {"GIT_CEILING_DIRECTORIES": tempfile.gettempdir()})
        ceiling.start()
        self.addCleanup(ceiling.stop)

    def _git(self, *git_args: str) -> None:
        subprocess.run(
            ["git", *GIT_IDENTITY, *git_args], cwd=str(self.root), check=True, capture_output=True
        )

    def _repo(self, toml_text: str, head_text: str) -> Path:
        """A repo whose HEAD holds `head_text`; the caller then edits the working copy."""
        (self.root / "topdown.toml").write_text(toml_text, encoding="utf-8")
        target = self.root / "a.py"
        target.write_text(head_text, encoding="utf-8")
        self._git("init", "-q")
        self._git("add", "-A")
        self._git("commit", "-q", "-m", "base")
        return target

    def _run_hook(self, target: Path, clock: mock.Mock | None = None) -> tuple[int, str]:
        payload = json.dumps(
            {"tool_input": {"file_path": str(target)}, "hookEventName": "PostToolUse"}
        )
        err = io.StringIO()
        with contextlib.ExitStack() as stack:
            stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            stack.enter_context(contextlib.redirect_stderr(err))
            if clock is not None:
                stack.enter_context(mock.patch("topdown.shell.hook_report.monotonic", clock))
                stack.enter_context(mock.patch("topdown.shell.hook_diff.monotonic", clock))
            code = run_hook_payload(payload)
        return code, err.getvalue()

    def _events(self) -> tuple[dict[str, object], ...]:
        return read_events(self.root)[0]

    def test_hook_appends_event(self) -> None:
        target = self._repo(DEFAULT_CONFIG, ORDER_GOOD)
        target.write_text(ORDER_BAD, encoding="utf-8")
        code, err = self._run_hook(target)
        self.assertEqual(code, 2, err)
        events = self._events()
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["outcome"], "blocked")
        self.assertEqual(events[0]["file"], "a.py")
        self.assertIn("CANON-01/order", events[0]["new_block"])
        self.assertIsInstance(events[0]["ms"], int)
        self.assertIsNotNone(datetime.fromisoformat(str(events[0]["ts"])).tzinfo)

    def test_clean_edit_logs_clean(self) -> None:
        target = self._repo(DEFAULT_CONFIG, ORDER_GOOD)
        target.write_text(ORDER_GOOD + "\n# harmless\n", encoding="utf-8")
        code, err = self._run_hook(target)
        self.assertEqual(code, 0, err)
        self.assertEqual(self._events()[0]["outcome"], "clean")

    def test_gitignore_created_by_hook(self) -> None:
        target = self._repo(DEFAULT_CONFIG, ORDER_GOOD)
        target.write_text(ORDER_BAD, encoding="utf-8")
        self._run_hook(target)
        ignore = self.root / ".topdown" / ".gitignore"
        self.assertEqual(ignore.read_text(encoding="utf-8"), "*\n!.gitignore\n!trust.toml\n")

    def test_budget_partial_is_logged(self) -> None:
        target = self._repo(TINY_BUDGET_CONFIG, ORDER_GOOD)
        target.write_text(ORDER_BAD, encoding="utf-8")
        code, err = self._run_hook(target, mock.Mock(side_effect=itertools.count(0.0, 1.0)))
        self.assertEqual(code, 0, err)
        event = self._events()[0]
        self.assertEqual(event["outcome"], "partial")
        self.assertEqual(event["skipped"], ["HEAD comparison"])

    def test_log_false_writes_nothing(self) -> None:
        target = self._repo(LOG_OFF_CONFIG, ORDER_GOOD)
        target.write_text(ORDER_BAD, encoding="utf-8")
        code, err = self._run_hook(target)
        self.assertEqual(code, 2, err)
        self.assertFalse((self.root / ".topdown").exists())

    def test_log_failure_does_not_change_exit(self) -> None:
        target = self._repo(DEFAULT_CONFIG, ORDER_GOOD)
        target.write_text(ORDER_BAD, encoding="utf-8")
        with mock.patch("topdown.shell.hook_report.append_event", return_value="disk full"):
            code, err = self._run_hook(target)
        self.assertEqual(code, 2, err)
        self.assertIn("Topdown hook: event log not written (disk full).", err)

    def test_unwritable_log_keeps_exit_and_names_it(self) -> None:
        target = self._repo(DEFAULT_CONFIG, ORDER_GOOD)
        target.write_text(ORDER_BAD, encoding="utf-8")
        (self.root / ".topdown").write_text("blocks the directory", encoding="utf-8")
        code, err = self._run_hook(target)
        self.assertEqual(code, 2, err)
        self.assertIn("event log not written", err)


if __name__ == "__main__":
    unittest.main()
