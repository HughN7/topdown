"""Wave 11 audit items: loosened configs older than the waiver window (F7) and grouped
not-covered lines (F8)."""

from __future__ import annotations

import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO

from tests.unit._gitrepo import GitRepoCase
from topdown.shell import audit_moves_run
from topdown.shell.audit_cmd import run_audit

CONFIG = '[rules]\n"CANON-03/arity" = "block"\n'
LOOSE_CONFIG = '[rules]\n"CANON-03/arity" = "warn"\n'
CLEAN = (
    "# [L0] Add Two Numbers\ndef add(first: int, second: int) -> int:\n    return first + second\n"
)
BAD = (
    "# [L0] Many Arguments\n"
    "def many(first: int, second: int, third: int, fourth: int, fifth: int) -> int:\n"
    "    return first + second + third + fourth + fifth\n"
)
WAIVED_BAD = (
    "# [L0] Many Arguments\n"
    '# topdown-ignore(CANON-03, reason="kept so the audit sees a waiver")\n'
    "def many(first: int, second: int, third: int, fourth: int, fifth: int) -> int:\n"
    "    return first + second + third + fourth + fifth\n"
)
WINDOW = audit_moves_run.LOOSENED_COMMIT_LIMIT
COMMITS_AFTER_BASE = 66
# The 7th of 66 commits is the 60th newest, so it sits outside the newest-50 waiver window.
OLDER_THAN_WINDOW = 7


class OlderThanWindowRepo(GitRepoCase):
    def setUp(self) -> None:
        super().setUp()
        self.write("topdown.toml", CONFIG)
        self.write("bad.py", BAD)
        self.since = self.commit_all("base")

    def build_history(self, change: dict[str, str]) -> str:
        """Add 66 commits; the one at `OLDER_THAN_WINDOW` writes `change`, the rest are clean."""
        self.clean_commits(1, OLDER_THAN_WINDOW - 1)
        for rel, text in change.items():
            self.write(rel, text)
        special_sha = self.commit_all("the older change")
        self.clean_commits(OLDER_THAN_WINDOW + 1, COMMITS_AFTER_BASE)
        return special_sha

    def clean_commits(self, first: int, last: int) -> None:
        for index in range(first, last + 1):
            self.write(f"note_{index}.py", CLEAN)
            self.commit_all(f"add note {index}")

    def audit_json(self) -> dict[str, object]:
        out = StringIO()
        with redirect_stdout(out), redirect_stderr(StringIO()):
            run_audit(self.since, self.root, True)
        report: dict[str, object] = json.loads(out.getvalue())
        return report

    def moves_of(self, report: dict[str, object], kind: str) -> list[dict[str, str]]:
        moves = report["moves"]
        assert isinstance(moves, list)
        return [move for move in moves if move["kind"] == kind]

    def window_reasons(self, report: dict[str, object]) -> list[str]:
        items = report["not_covered"]
        assert isinstance(items, list)
        return [item["reason"] for item in items if "newest" in item["reason"]]


class LoosenedOlderThanWindowTests(OlderThanWindowRepo):
    def test_loosening_older_than_the_window_is_still_found(self) -> None:
        loosen_sha = self.build_history({"topdown.toml": LOOSE_CONFIG})
        self.assertEqual(WINDOW, 50)
        report = self.audit_json()
        moves = self.moves_of(report, "loosened_to_pass")
        self.assertEqual([move["evidence"] for move in moves], [loosen_sha])
        self.assertTrue(
            any("newest 50 of 66 commits" in text for text in self.window_reasons(report))
        )

    def test_waiver_older_than_the_window_is_still_not_judged_per_commit(self) -> None:
        # Why: the since..HEAD comparison still names the waiver; only the per-commit scan is capped
        self.build_history({"bad.py": WAIVED_BAD})
        report = self.audit_json()
        self.assertEqual(self.moves_of(report, "loosened_to_pass"), [])
        self.assertTrue(
            any("newest 50 of 66 commits" in text for text in self.window_reasons(report))
        )


if __name__ == "__main__":
    unittest.main()
