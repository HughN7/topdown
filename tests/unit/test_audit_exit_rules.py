"""Lane 3b: audit exit rules. Skipped older loosenings exit 2; the event log only adds an exit 2.

An ignored file with an old modification time is pre-existing, unless `.topdown/events.jsonl`
holds an edit event for it after the since commit. A missing, corrupt, forged or huge log gives the
modification-time result unchanged.
"""

from __future__ import annotations

import json
import time
import unittest
from unittest import mock

from tests.unit.test_audit_cmd import CONFIG, LOOSE_CONFIG, AuditCase
from tests.unit.test_audit_loose_age import BAD, DAY_SECONDS, LooseFileCase
from topdown.core.report.events import EDIT_EVENT
from topdown.shell import audit_moves_run, audit_scope

LOG = ".topdown/events.jsonl"


class OlderLooseningTests(AuditCase):
    def _history(self, empty_commits: int) -> str:
        since = self.base()
        for config in (LOOSE_CONFIG, CONFIG, LOOSE_CONFIG, CONFIG):
            self.write("topdown.toml", config)
            self.git("commit", "-q", "-am", "toggle")
        for _ in range(empty_commits):
            self.git("commit", "-q", "--allow-empty", "-m", "empty")
        return since

    def test_older_loosening_gap_exits_2(self) -> None:
        since = self._history(2)
        with (
            mock.patch.object(audit_moves_run, "LOOSENED_COMMIT_LIMIT", 2),
            mock.patch.object(audit_moves_run, "OLDER_LOOSENING_LIMIT", 1),
        ):
            code, out, _ = self.audit(since)
        self.assertEqual(code, 2, out)
        self.assertIn("older commits that loosened topdown.toml", out)

    def test_older_loosenings_within_the_limit_add_no_gap(self) -> None:
        since = self._history(2)
        with mock.patch.object(audit_moves_run, "LOOSENED_COMMIT_LIMIT", 2):
            code, out, _ = self.audit(since)
        self.assertEqual(code, 0, out)  # Why: the final config equals the one at since
        self.assertNotIn("were not judged", out)

    def test_plain_over_50_commits_line_exits_0(self) -> None:
        since = self.base()
        for _ in range(3):
            self.git("commit", "-q", "--allow-empty", "-m", "empty")
        with mock.patch.object(audit_moves_run, "LOOSENED_COMMIT_LIMIT", 2):
            code, out, _ = self.audit(since)
        self.assertEqual(code, 0, out)
        self.assertIn("judged only the newest 2 of 3 commits", out)


class EventLogTests(LooseFileCase):
    def _backdated(self) -> tuple[str, int]:
        self.write("gen/old.py", BAD)
        self.age("gen/old.py", time.time() - 2 * DAY_SECONDS)
        since = self.base()
        return since, self.since_time(since)

    def _log(self, *lines: object) -> None:
        body = "".join(
            (line if isinstance(line, str) else json.dumps(line)) + "\n" for line in lines
        )
        self.write(LOG, body)

    def _event(self, stamp: int, file: str = "gen/old.py", **extra: object) -> dict[str, object]:
        iso = time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(stamp))
        return {"ts": iso, "event": EDIT_EVENT, "file": file, **extra}

    def test_backdated_ignored_file_with_event_after_since_exits_2(self) -> None:
        since, stamp = self._backdated()
        self._log(self._event(stamp + 60))
        code, report = self.audit_report(since)
        self.assertEqual(code, 2)
        self.assertEqual([block["path"] for block in report["blocks"]], ["gen/old.py"])

    def test_backdated_ignored_file_without_event_exits_0_and_is_named(self) -> None:
        since, _ = self._backdated()
        code, out, _ = self.audit(since)
        self.assertEqual(code, 0, out)
        self.assertIn("gen/old.py", out)
        self.assertIn("judged as pre-existing by modification time (1 block)", out)

    def test_event_before_since_or_for_another_file_changes_nothing(self) -> None:
        since, stamp = self._backdated()
        self._log(self._event(stamp - 60), self._event(stamp + 60, file="gen/other.py"))
        code, out, _ = self.audit(since)
        self.assertEqual(code, 0, out)

    def test_missing_or_forged_event_log_gives_todays_result(self) -> None:
        since, stamp = self._backdated()
        later = self._event(stamp + 60)
        forged = (
            ["{not json", "[1, 2]", "null", ""],
            [{**later, "ts": 5}, {**later, "ts": "never"}, {**later, "ts": "9999999-01-01"}],
            [{**later, "file": ["gen/old.py"]}, {**later, "event": "stop"}, {"file": "x"}],
            [{**later, "ts": "2000-01-01T00:00:00"}],
        )
        for lines in forged:
            with self.subTest(lines=lines):
                self._log(*lines)
                code, out, _ = self.audit(since)
                self.assertEqual(code, 0, out)
        (self.root / LOG).unlink()
        self.assertEqual(self.audit(since)[0], 0)

    def test_unreadable_or_huge_event_log_never_crashes_or_clears(self) -> None:
        since, stamp = self._backdated()
        self._log(self._event(stamp + 60))
        with mock.patch.object(audit_scope, "EVENT_LOG_LIMIT_BYTES", 10):
            self.assertEqual(self.audit(since)[0], 0)
        with mock.patch.object(audit_scope, "read_events", side_effect=OSError("denied")):
            self.assertEqual(self.audit(since)[0], 0)

    def test_event_log_never_clears_a_new_block(self) -> None:
        since = self.base()
        self.write("gen/bad.py", BAD)
        self.age("gen/bad.py", self.since_time(since) + 60)
        self._log(self._event(0, file="gen/bad.py"), "{broken")
        code, out, _ = self.audit(since)
        self.assertEqual(code, 2, out)
        self.assertIn("gen/bad.py", out)


if __name__ == "__main__":
    unittest.main()
