"""Wave 11 audit items: loosened configs older than the waiver window (F7) and grouped
not-covered lines (F8)."""

from __future__ import annotations

import json
import re
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path

from tests.unit._gitrepo import GitRepoCase
from topdown.core.audit.models import (
    NO_EXTENSION_LABEL,
    AuditReport,
    NotCovered,
    audit_exit_code,
    unsupported_reason,
)
from topdown.core.audit.render import RESULT_CLEAN, group_not_covered, render_json, render_text
from topdown.shell import audit_moves_run
from topdown.shell.audit_cmd import run_audit
from topdown.shell.discovery import describe_file_extension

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


SINCE = "0123456789abcdef0123456789abcdef01234567"
GAP = NotCovered("vendor/lib.rs", "Rust macro bodies are only partly checked")
OLDER_GAP = NotCovered("(audit)", "judged only the newest 50 of 66 commits for waivers")
COUNT_LINE = re.compile(r"^(\d+) unsupported ")


def _unsupported(path: str) -> NotCovered:
    return NotCovered(path, unsupported_reason(describe_file_extension(Path(path))))


def _report(entries: tuple[NotCovered, ...]) -> AuditReport:
    return AuditReport(SINCE, (), 0, (), entries, 7)


class GroupedNotCoveredTests(unittest.TestCase):
    def test_unsupported_files_are_grouped_per_extension(self) -> None:
        entries = tuple(
            [_unsupported(f"docs/p{number}.md") for number in range(300)]
            + [_unsupported(f"img/p{number}.png") for number in range(62)]
        )
        self.assertEqual(
            group_not_covered(entries), ["300 unsupported .md files", "62 unsupported .png files"]
        )

    def test_real_gaps_are_listed_by_path_before_grouped_lines(self) -> None:
        entries = (_unsupported("a.md"), GAP, OLDER_GAP)
        self.assertEqual(
            group_not_covered(entries),
            [
                f"{OLDER_GAP.path}: {OLDER_GAP.reason}",
                f"{GAP.path}: {GAP.reason}",
                "1 unsupported .md file",
            ],
        )

    def test_group_is_deterministic_and_counts_every_entry(self) -> None:
        entries = tuple(
            [_unsupported(f"a/{number}.md") for number in range(5)]
            + [_unsupported(f"b/{number}.gif") for number in range(3)]
            + [_unsupported("Makefile"), GAP]
        )
        lines = group_not_covered(entries)
        self.assertEqual(lines, group_not_covered(tuple(reversed(entries))))
        counts = [int(COUNT_LINE.match(line).group(1)) for line in lines if COUNT_LINE.match(line)]
        self.assertEqual(sum(counts), len(entries) - 1)

    def test_odd_names_group_under_their_real_extension_or_none(self) -> None:
        entries = (
            _unsupported("Makefile"),
            _unsupported(".dotfile"),
            _unsupported("a.tar.gz"),
            _unsupported("types.d.ts"),
        )
        self.assertEqual(
            group_not_covered(entries),
            [
                "2 unsupported files with no extension",
                "1 unsupported .d.ts file",
                "1 unsupported .gz file",
            ],
        )

    def test_a_no_extension_label_matches_the_shell_describer(self) -> None:
        self.assertEqual(describe_file_extension(Path("Makefile")), NO_EXTENSION_LABEL)

    def test_unsupported_reason_text_is_unchanged(self) -> None:
        self.assertEqual(unsupported_reason(".md"), "not a supported source file (.md)")

    def test_exit_code_and_json_are_unchanged_by_grouping(self) -> None:
        only_unsupported = _report(tuple(_unsupported(f"docs/p{number}.md") for number in range(3)))
        self.assertEqual(audit_exit_code(only_unsupported), 0)
        self.assertTrue(render_text(only_unsupported).endswith(RESULT_CLEAN))
        mixed = _report((*only_unsupported.not_covered, GAP))
        self.assertEqual(
            render_json(mixed)["not_covered"],
            [{"path": item.path, "reason": item.reason} for item in sorted(mixed.not_covered)],
        )


if __name__ == "__main__":
    unittest.main()
