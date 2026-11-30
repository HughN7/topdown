"""Skeleton index: duplicate partners found from cached rows without parsing every file."""

from __future__ import annotations

import unittest

from tests.unit._oracle import parse
from topdown.core.config import load_config_from_toml
from topdown.core.rules.llm08_crossfile import duplicate_function_outcome
from topdown.core.rules.llm08_index import partner_paths, skeleton_rows

SIX_STATEMENTS = (
    "def {name}({arg}):\n    first = {arg} + 1\n    second = first * 2\n"
    "    third = second - 3\n    fourth = third + first\n    fifth = fourth - second\n"
    "    return fifth\n"
)
DUP_a = SIX_STATEMENTS.format(name="first_fn", arg="value")
DUP_b = SIX_STATEMENTS.format(name="second_fn", arg="amount")
CLEAN = "def f(a: int) -> int:\n    return a\n"


class SkeletonIndexTests(unittest.TestCase):
    def test_row_name_line_and_shared_digest(self) -> None:
        rows_a = skeleton_rows(parse(DUP_a, "a.py"))
        rows_b = skeleton_rows(parse(DUP_b, "b.py"))
        self.assertEqual(len(rows_a), 1)
        self.assertEqual((rows_a[0].name, rows_a[0].line), ("first_fn", 1))
        self.assertEqual(rows_a[0].digest, rows_b[0].digest)

    def test_partner_paths(self) -> None:
        rows_a = skeleton_rows(parse(DUP_a, "a.py"))
        rows_b = skeleton_rows(parse(DUP_b, "b.py"))
        rows_clean = skeleton_rows(parse(CLEAN, "c.py"))
        others = {"b.py": rows_b, "c.py": rows_clean}
        self.assertEqual(partner_paths({"a.py": rows_a}, others), frozenset({"b.py"}))
        self.assertEqual(partner_paths({"a.py": rows_clean}, others), frozenset())

    def test_partial_run_matches_full_run(self) -> None:
        cfg = load_config_from_toml("require_tier_tags = false\n", "")[0]
        pa, pb, pc = parse(DUP_a, "a.py"), parse(DUP_b, "b.py"), parse(CLEAN, "c.py")
        partners = partner_paths(
            {"a.py": skeleton_rows(pa)},
            {"b.py": skeleton_rows(pb), "c.py": skeleton_rows(pc)},
        )
        subset = [pa, *[p for p in (pb, pc) if p.rel_posix_path in partners]]
        full = duplicate_function_outcome([pa, pb, pc], cfg).violations
        part = duplicate_function_outcome(subset, cfg).violations
        self.assertEqual(full, part)
        self.assertTrue(full)


if __name__ == "__main__":
    unittest.main()
