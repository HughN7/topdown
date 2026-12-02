"""Wave 11 audit items: loosened configs older than the waiver window (F7) and grouped
not-covered lines (F8)."""

from __future__ import annotations

import json
import re
import subprocess
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

from tests.conformance.test_conformance import GIT_IDENTITY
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


def _data(text: str) -> str:
    """One fast-import `data` block: the UTF-8 byte length, then the text."""
    return f"data {len(text.encode())}\n{text}\n"


class OlderLooseningCapTests(OlderThanWindowRepo):
    """Older config loosenings: fully judged up to the limit, the rest named in one gap line."""

    def import_steps(self, steps: list[tuple[str, dict[str, str]]]) -> list[str]:
        """Commit each `(message, {path: text})` step on top of HEAD, in one fast-import call."""
        base = self.git("rev-parse", "HEAD")
        feed: list[str] = []
        for index, (message, files) in enumerate(steps):
            feed.append(f"commit refs/heads/main\ncommitter t <t@example.com> {index} +0000\n")
            feed.append(_data(message))
            if index == 0:
                feed.append(f"from {base}\n")
            for path, text in files.items():
                feed.append(f"M 100644 inline {path}\n" + _data(text))
            feed.append("\n")
        command = ["git", *GIT_IDENTITY, "fast-import", "--quiet"]
        subprocess.run(command, cwd=str(self.root), input="".join(feed), text=True, check=True)
        self.git("reset", "-q", "--hard")  # Why: the working tree must match HEAD, or it is judged
        return self.git("rev-list", "--reverse", f"{base}..HEAD").split()

    def window_steps(self) -> list[tuple[str, dict[str, str]]]:
        return [(f"add note {n}", {f"note_{n}.py": CLEAN}) for n in range(1, WINDOW + 1)]

    def build_loosenings(self, count: int) -> list[str]:
        """`count` loosenings, each undone by a tightening commit, then the newest-50 window.

        Returns the loosening SHAs, oldest first."""
        steps: list[tuple[str, dict[str, str]]] = []
        for index in range(count):
            steps.append((f"loosen {index}", {"topdown.toml": LOOSE_CONFIG}))
            steps.append((f"tighten {index}", {"topdown.toml": CONFIG}))
        shas = self.import_steps(steps + self.window_steps())
        return shas[0 : 2 * count : 2]

    def not_judged_gaps(self, report: dict[str, object]) -> list[NotCovered]:
        items = report["not_covered"]
        assert isinstance(items, list)
        return [
            NotCovered(item["path"], item["reason"])
            for item in items
            if "were not judged" in item["reason"]
        ]

    def judged_evidence(self, report: dict[str, object]) -> list[str]:
        return [move["evidence"] for move in self.moves_of(report, "loosened_to_pass")]

    def test_sixty_older_loosenings_judge_fifty_and_name_the_other_ten(self) -> None:
        shas = self.build_loosenings(60)
        report = self.audit_json()
        self.assertEqual(sorted(self.judged_evidence(report)), sorted(shas[10:]))
        [gap] = self.not_judged_gaps(report)
        self.assertIn("10 older commits", gap.reason)
        # Why: the skipped ones are the oldest 10; the first named is the newest of them.
        self.assertIn(f"{shas[9][:7]}, {shas[8][:7]}, {shas[7][:7]}", gap.reason)
        # The gap exits like the window-cap line: the exit code is not changed by either.
        window = [
            NotCovered(item["path"], item["reason"])
            for item in report["not_covered"]
            if "newest" in item["reason"]
        ]
        self.assertTrue(window)
        self.assertEqual(audit_exit_code(_report((gap,))), 0)
        self.assertEqual(audit_exit_code(_report(tuple(window))), 0)

    def test_exactly_fifty_older_loosenings_leave_no_gap(self) -> None:
        shas = self.build_loosenings(50)
        report = self.audit_json()
        self.assertEqual(sorted(self.judged_evidence(report)), sorted(shas))
        self.assertEqual(self.not_judged_gaps(report), [])

    def test_a_non_loosening_config_commit_costs_no_judge(self) -> None:
        # Why: a window of one makes the touch commit an older one, the path under test.
        touch = ("touch the config", {"topdown.toml": CONFIG + "# a comment, same rules\n"})
        self.import_steps([touch, ("add note", {"note.py": CLEAN})])
        judge = mock.patch.object(
            audit_moves_run, "judge_parsed", wraps=audit_moves_run.judge_parsed
        )
        limit = mock.patch.object(audit_moves_run, "LOOSENED_COMMIT_LIMIT", 1)
        with judge as spy, limit:
            report = self.audit_json()
        self.assertEqual(spy.call_count, 0)
        self.assertEqual(self.moves_of(report, "loosened_to_pass"), [])
        self.assertEqual(self.not_judged_gaps(report), [])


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
