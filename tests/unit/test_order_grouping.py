"""Text output groups CANON-01/order findings by caller; counts, JSON, exits and caps do not."""

from __future__ import annotations

import hashlib
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from topdown.core.models import Violation
from topdown.core.report.order_group import group_by_caller
from topdown.core.report.warn_select import finding_line
from topdown.core.rules.canon01_order import ORDER_MESSAGES
from topdown.core.rules.canon01_prototypes import MISSING_PROTOTYPE_MESSAGE
from topdown.shell.hook_report import per_rule_lines

CALLERS_FIRST = "callers-first"
CALLEES_FIRST = "callees-first"
LABEL = "[CANON-01/order]"

FIXTURE_A = (
    "function helperA(): number { return 1; }\n"
    "function helperB(): number { return 2; }\n"
    "function helperC(): number { return 3; }\n"
    "export function run(): number {\n"
    "  return helperA() + helperB() + helperC();\n"
    "}\n"
)
FIXTURE_B = (
    "function helperA(): number { return 1; }\n"
    "export function run(): number {\n"
    "  return helperA();\n"
    "}\n"
)
# Pinned from the pre-change text output (commit 61bc935) for FIXTURE_A and FIXTURE_B.
TEXT_STDOUT = [
    (
        "a.ts:1: [CANON-01/tier-tag] 'helperA' is missing a tier signpost comment in a multi-tier "
        "module -> add '// [L0]' (valid: [L0]..[L3]) above the function or set require_tier_tags = "
        "false in topdown.toml."
    ),
    (
        "a.ts:1: [LLM-01/single-use-tiny] 'helperA' is 1 lines with one caller ('run') -> inline "
        "it unless it names a real domain step. [warn]"
    ),
    (
        "a.ts:2: [CANON-01/tier-tag] 'helperB' is missing a tier signpost comment in a multi-tier "
        "module -> add '// [L0]' (valid: [L0]..[L3]) above the function or set require_tier_tags = "
        "false in topdown.toml."
    ),
    (
        "a.ts:2: [LLM-01/single-use-tiny] 'helperB' is 1 lines with one caller ('run') -> inline "
        "it unless it names a real domain step. [warn]"
    ),
    (
        "a.ts:3: [CANON-01/tier-tag] 'helperC' is missing a tier signpost comment in a multi-tier "
        "module -> add '// [L0]' (valid: [L0]..[L3]) above the function or set require_tier_tags = "
        "false in topdown.toml."
    ),
    (
        "a.ts:3: [LLM-01/single-use-tiny] 'helperC' is 1 lines with one caller ('run') -> inline "
        "it unless it names a real domain step. [warn]"
    ),
    (
        "a.ts:4: [CANON-01/order] 'run' calls 'helperA' defined above it (line 1) -> move "
        "'helperA' below 'run' for top-down order."
    ),
    (
        "a.ts:4: [CANON-01/order] 'run' calls 'helperB' defined above it (line 2) -> move "
        "'helperB' below 'run' for top-down order."
    ),
    (
        "a.ts:4: [CANON-01/order] 'run' calls 'helperC' defined above it (line 3) -> move "
        "'helperC' below 'run' for top-down order."
    ),
    (
        "a.ts:4: [CANON-01/tier-tag] 'run' is missing a tier signpost comment in a multi-tier "
        "module -> add '// [L0]' (valid: [L0]..[L2]) above the function or set require_tier_tags = "
        "false in topdown.toml."
    ),
    (
        "b.ts:1: [CANON-01/tier-tag] 'helperA' is missing a tier signpost comment in a multi-tier "
        "module -> add '// [L0]' (valid: [L0]..[L3]) above the function or set require_tier_tags = "
        "false in topdown.toml."
    ),
    (
        "b.ts:1: [LLM-01/single-use-tiny] 'helperA' is 1 lines with one caller ('run') -> inline "
        "it unless it names a real domain step. [warn]"
    ),
    (
        "b.ts:2: [CANON-01/order] 'run' calls 'helperA' defined above it (line 1) -> move "
        "'helperA' below 'run' for top-down order."
    ),
    (
        "b.ts:2: [CANON-01/tier-tag] 'run' is missing a tier signpost comment in a multi-tier "
        "module -> add '// [L0]' (valid: [L0]..[L2]) above the function or set require_tier_tags = "
        "false in topdown.toml."
    ),
]
# Pinned from `check --json` stdout of commit 878188d run on these two files plus the fixture's
# topdown.toml (tags required; the toml counts as 1 unsupported file), byte for byte.
JSON_SHA256 = "89c48de0398581341d6d16b0ad6b5535bfc7224d7d9714935328f76478c5cccd"
SUMMARY = (
    "topdown [tree-sitter]: 2 checked, 0 excluded, 1 unsupported (.toml), 10 blocking, 4 advisory; "
    "structural-only (behavioral/async paths unverified)"
)


def order(
    path: str,
    line: int,
    name: str,
    callee: str,
    callee_line: int,
    *,
    level: str = "block",
    direction: str = CALLERS_FIRST,
) -> Violation:
    message = ORDER_MESSAGES[direction].format(name=name, callee=callee, line=callee_line)
    return Violation(path, line, "CANON-01", message, "order", level=level)


def run_check(root: Path, *flags: str) -> subprocess.CompletedProcess[str]:
    command = [sys.executable, "-m", "topdown", "check", *flags, "."]
    return subprocess.run(command, cwd=root, capture_output=True, text=True, check=False)


class TestGroupByCaller(unittest.TestCase):
    def test_three_helpers_one_line_all_lines_kept(self) -> None:
        findings = [
            order("a.ts", 4, "run", "helperA", 1),
            order("a.ts", 4, "run", "helperB", 2),
            order("a.ts", 4, "run", "helperC", 3),
        ]
        self.assertEqual(
            group_by_caller(findings),
            [
                "block a.ts:4: [CANON-01/order] 'run' calls 3 helpers: helperA@1, helperB@2, "
                "helperC@3 -> move each helper below 'run' for top-down order."
            ],
        )

    def test_group_of_one_renders_exactly_as_today(self) -> None:
        entry = order("a.ts", 4, "run", "helperA", 1)
        self.assertEqual(group_by_caller([entry]), [finding_line(entry)])

    def test_distinct_callers_stay_separate(self) -> None:
        findings = [
            order("a.ts", 4, "run", "helperA", 1),
            order("a.ts", 4, "run", "helperB", 2),
            order("a.ts", 9, "walk", "helperA", 1),
            order("a.ts", 9, "walk", "helperB", 2),
        ]
        lines = group_by_caller(findings)
        self.assertEqual(len(lines), 2)
        self.assertTrue(lines[0].startswith("block a.ts:4: [CANON-01/order] 'run' calls 2 helpers"))
        self.assertTrue(
            lines[1].startswith("block a.ts:9: [CANON-01/order] 'walk' calls 2 helpers")
        )

    def test_same_caller_name_in_two_files_not_merged(self) -> None:
        findings = [
            order("a.ts", 4, "run", "helperA", 1),
            order("a.ts", 4, "run", "helperB", 2),
            order("b.ts", 4, "run", "helperA", 1),
        ]
        self.assertEqual(
            group_by_caller(findings),
            [
                "block a.ts:4: [CANON-01/order] 'run' calls 2 helpers: helperA@1, helperB@2 -> "
                "move each helper below 'run' for top-down order.",
                finding_line(findings[2]),
            ],
        )

    def test_same_line_different_names_not_merged(self) -> None:
        findings = [
            order("a.ts", 4, "run", "helperA", 1),
            order("a.ts", 4, "walk", "helperA", 1),
            order("a.ts", 4, "run", "helperB", 2),
        ]
        lines = group_by_caller(findings)
        self.assertEqual(
            lines[0],
            "block a.ts:4: [CANON-01/order] 'run' calls 2 helpers: helperA@1, helperB@2 "
            "-> move each helper below 'run' for top-down order.",
        )
        self.assertEqual(lines[1], finding_line(findings[1]))

    def test_callees_first_direction_groups_with_its_hint(self) -> None:
        findings = [
            order("a.ts", 1, "run", "helperA", 4, direction=CALLEES_FIRST),
            order("a.ts", 1, "run", "helperB", 5, direction=CALLEES_FIRST),
        ]
        self.assertEqual(
            group_by_caller(findings),
            [
                "block a.ts:1: [CANON-01/order] 'run' calls 2 helpers: helperA@4, helperB@5 -> "
                "move each helper above 'run' for callees-first order."
            ],
        )

    def test_blocking_and_warn_levels_not_merged(self) -> None:
        findings = [
            order("a.ts", 4, "run", "helperA", 1, level="block"),
            order("a.ts", 4, "run", "helperB", 2, level="warn"),
        ]
        self.assertEqual(group_by_caller(findings), [finding_line(entry) for entry in findings])

    def test_same_level_members_still_group_beside_other_level(self) -> None:
        findings = [
            order("a.ts", 4, "run", "helperA", 1, level="block"),
            order("a.ts", 4, "run", "helperB", 2, level="warn"),
            order("a.ts", 4, "run", "helperC", 3, level="block"),
        ]
        lines = group_by_caller(findings)
        self.assertEqual(len(lines), 2)
        self.assertTrue(lines[0].startswith("block a.ts:4: [CANON-01/order] 'run' calls 2 helpers"))
        self.assertEqual(lines[1], finding_line(findings[1]))

    def test_other_rules_untouched(self) -> None:
        other = Violation("a.ts", 2, "LLM-01", "tiny", "single-use-tiny", level="warn")
        same_line_order = order("a.ts", 2, "run", "helperA", 1)
        self.assertEqual(
            group_by_caller([other, same_line_order]),
            [finding_line(other), finding_line(same_line_order)],
        )

    def test_message_with_quotes_in_name_not_misgrouped(self) -> None:
        findings = [
            order("a.ts", 4, "x' calls 'y", "helperA", 1),
            order("a.ts", 4, "x' calls 'y", "helperB", 2),
            order("a.ts", 4, "x", "helperA", 1),
            order("a.ts", 4, "x", "helperB", 2),
        ]
        self.assertEqual(
            group_by_caller(findings),
            [
                "block a.ts:4: [CANON-01/order] 'x' calls 'y' calls 2 helpers: helperA@1, "
                "helperB@2 -> move each helper below 'x' calls 'y' for top-down order.",
                "block a.ts:4: [CANON-01/order] 'x' calls 2 helpers: helperA@1, helperB@2 -> "
                "move each helper below 'x' for top-down order.",
            ],
        )

    def test_newline_in_name_renders_alone(self) -> None:
        findings = [
            order("a.ts", 4, "a\nb", "helperA", 1),
            order("a.ts", 4, "a\nb", "helperB", 2),
        ]
        self.assertEqual(group_by_caller(findings), [finding_line(entry) for entry in findings])

    def test_unicode_name_groups(self) -> None:
        findings = [
            order("a.ts", 4, "café", "helperA", 1),
            order("a.ts", 4, "café", "helperB", 2),
        ]
        self.assertEqual(
            group_by_caller(findings),
            [
                "block a.ts:4: [CANON-01/order] 'café' calls 2 helpers: helperA@1, helperB@2 -> "
                "move each helper below 'café' for top-down order."
            ],
        )

    def test_prototype_variant_renders_alone(self) -> None:
        proto = Violation(
            "a.c",
            4,
            "CANON-01",
            MISSING_PROTOTYPE_MESSAGE.format(name="run", callee="helperA"),
            "order",
        )
        twin = replace(proto, line=5)
        self.assertEqual(group_by_caller([proto, twin]), [finding_line(proto), finding_line(twin)])


class TestHookCapStillApplies(unittest.TestCase):
    def test_hook_report_cap_still_applies(self) -> None:
        findings = [
            order("a.ts", 4, "run", "helperA", 1),
            order("a.ts", 4, "run", "helperB", 2),
            order("a.ts", 4, "run", "helperC", 3),
            order("a.ts", 4, "run", "helperD", 5),
            order("a.ts", 4, "run", "helperE", 6),
        ]
        self.assertEqual(
            per_rule_lines(findings),
            [
                "block a.ts:4: [CANON-01/order] 'run' calls 3 helpers: helperA@1, helperB@2, "
                "helperC@3 -> move each helper below 'run' for top-down order.",
                f"{LABEL} +2 more of the same",
            ],
        )


class TestCheckOutputFixture(unittest.TestCase):
    def setUp(self) -> None:
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.root = Path(temp_dir.name)
        (self.root / "a.ts").write_text(FIXTURE_A, encoding="utf-8")
        (self.root / "b.ts").write_text(FIXTURE_B, encoding="utf-8")
        (self.root / "topdown.toml").write_text(  # tags required: the fixture pins their findings
            "[thresholds]\nrequire_tier_tags = true\n", encoding="utf-8"
        )

    def test_text_output_groups_fixture_callers(self) -> None:
        result = run_check(self.root)
        grouped = [
            "a.ts:4: [CANON-01/order] 'run' calls 3 helpers: helperA@1, helperB@2, helperC@3 "
            "-> move each helper below 'run' for top-down order."
        ]
        expected = [*TEXT_STDOUT[:6], *grouped, *TEXT_STDOUT[9:]]
        self.assertEqual(result.stdout.splitlines(), expected)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr.splitlines()[-1], SUMMARY)

    def test_exit_code_and_counts_unchanged(self) -> None:
        result = run_check(self.root)
        self.assertEqual(result.returncode, 1)
        self.assertIn(SUMMARY, result.stderr.splitlines())

    def test_json_output_unchanged_byte_for_byte(self) -> None:
        result = run_check(self.root, "--json")
        self.assertEqual(hashlib.sha256(result.stdout.encode("utf-8")).hexdigest(), JSON_SHA256)
        self.assertEqual(result.returncode, 1)


if __name__ == "__main__":
    unittest.main()
