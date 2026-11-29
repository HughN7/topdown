"""Label drift guard (Task 2.6): rule keys and labels in the docs must match RULE_TABLE.

Covers core/base.md (strict: every key labelled, bare IDs must not span labels), the language
packs, the zone profiles and the skills. Taught rows and the partial LLM-01 row have checker=False,
so they are not in ROWS_BY_KEY; this module indexes RULE_TABLE, which holds every row.
"""

from __future__ import annotations

import re
import unittest
from collections.abc import Iterator
from pathlib import Path

from topdown.core.rule_model import RuleRow
from topdown.core.rule_table import RULE_TABLE

ROOT_DIR = Path(__file__).resolve().parents[2]
BASE_DOC = ROOT_DIR / "core" / "base.md"
# A rule key as the docs write it: `CANON-05/nesting-max`, or a bare rule id such as `CANON-04`.
KEY_PATTERN = re.compile(r"\b(?:CANON|LLM)-\d{2}(?:/[a-z0-9-]+)?")
# The label bracket sits right after its key, optionally past the key's closing backtick.
LABEL_PATTERN = re.compile(r"`?\s*\[((?:checked|partial|taught)[^\]]*)\]")
# A bare id with several labels reports its strongest one (checked > partial > taught).
LABEL_RANK = {"checked": 0, "partial": 1, "taught": 2}
# Wording that the current code no longer supports. Each pattern was checked against the docs:
# "cognitive complexity" is the current measure, and `cyclomatic_complexity:` in swift.md is
# SwiftLint's own config key, so the cyclomatic pattern only matches the prose word.
STALE_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b15 functions\b", re.IGNORECASE), "the 15-function module ceiling is deleted"),
    (re.compile(r"\b450 code lines\b", re.IGNORECASE), "module size is a file band, not 450 lines"),
    (re.compile(r"cyclomatic(?!_)", re.IGNORECASE), "topdown measures cognitive complexity"),
    (
        re.compile(r"(?:\bmax|more than|over|>)\s*`?3`?\s+positional", re.IGNORECASE),
        "the arity limit is 4 positional (DEFAULT_MAX_ARITY)",
    ),
    (
        re.compile(r"nesting depth (?:<=|max(?:imum)?\s+)?2\b", re.IGNORECASE),
        "nesting is a taught aim of 2; the checker warns at 3 and blocks at 4",
    ),
)


def row_tag(row: RuleRow) -> str:
    """The bracket text `topdown rules --table` prints for a row, e.g. `partial: scope`."""
    return f"{row.label}: {row.scope}" if row.scope else row.label


def rows_for_key(key: str) -> tuple[RuleRow, ...]:
    if "/" in key:
        return tuple(row for row in RULE_TABLE if row.key == key)
    return tuple(row for row in RULE_TABLE if row.rule == key)


def strongest_label(rows: tuple[RuleRow, ...]) -> str:
    return min((row.label for row in rows), key=LABEL_RANK.__getitem__)


def pack_docs() -> dict[str, list[Path]]:
    return {
        "languages": sorted((ROOT_DIR / "languages").glob("*.md")),
        "zones": sorted((ROOT_DIR / "zones").glob("*.md")),
        "skills": sorted((ROOT_DIR / "skills").glob("**/*.md")),
    }


def read_lines(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8").splitlines()


def key_matches(path: Path) -> Iterator[tuple[int, str, re.Match[str]]]:
    for number, line in enumerate(read_lines(path), 1):
        for match in KEY_PATTERN.finditer(line):
            yield number, line, match


def bare_problem(rows: tuple[RuleRow, ...], tag: str, *, strict: bool) -> str | None:
    labels = {row.label for row in rows}
    if strict and len(labels) > 1:
        return f"is ambiguous across {sorted(labels)}; write its RULE/category key"
    expected = strongest_label(rows)
    if tag.partition(":")[0] == expected:
        return None
    return f"is labelled [{tag}] but its strongest label is [{expected}]"


def key_problem(line: str, match: re.Match[str], *, strict: bool) -> str | None:
    key = match.group(0)
    rows = rows_for_key(key)
    if not rows:
        return "is not a rule key in RULE_TABLE"
    label_match = LABEL_PATTERN.match(line, match.end())
    if label_match is None:
        return "has no label" if strict else None
    tag = label_match.group(1)
    if "/" not in key:
        return bare_problem(rows, tag, strict=strict)
    expected = row_tag(rows[0])
    if tag == expected:
        return None
    return f"is labelled [{tag}] but the table says [{expected}]"


def label_problems(path: Path, *, strict: bool) -> list[str]:
    problems: list[str] = []
    for number, line, match in key_matches(path):
        problem = key_problem(line, match, strict=strict)
        if problem:
            problems.append(f"{path.name}:{number}: {match.group(0)} {problem}")
    return problems


def stale_problems(path: Path) -> list[str]:
    problems: list[str] = []
    for number, line in enumerate(read_lines(path), 1):
        problems.extend(
            f"{path.name}:{number}: {reason} (matched {pattern.pattern!r})"
            for pattern, reason in STALE_PATTERNS
            if pattern.search(line)
        )
    return problems


class TestDocLabelDrift(unittest.TestCase):
    def test_rule_table_keys_are_unique(self) -> None:
        keys = [row.key for row in RULE_TABLE]
        self.assertEqual(len(keys), len(set(keys)), msg="duplicate keys in RULE_TABLE")

    def test_base_md_ids_carry_table_label(self) -> None:
        self.assertTrue(list(key_matches(BASE_DOC)), msg="core/base.md has no rule keys")
        self.assertEqual(label_problems(BASE_DOC, strict=True), [])

    def test_packs_and_skills_name_only_known_keys(self) -> None:
        groups = pack_docs()
        for name, paths in groups.items():
            self.assertTrue(paths, msg=f"expected {name} docs")
        problems = [
            problem
            for paths in groups.values()
            for path in paths
            for problem in label_problems(path, strict=False)
        ]
        self.assertEqual(problems, [])

    def test_no_stale_limits(self) -> None:
        docs = [BASE_DOC, *(path for paths in pack_docs().values() for path in paths)]
        problems = [problem for path in docs for problem in stale_problems(path)]
        self.assertEqual(problems, [])


if __name__ == "__main__":
    unittest.main()
