"""CANON-01/l0-caller: an ordinary function calling a written [L0] in its file is a warn."""

from __future__ import annotations

import unittest

from tests.unit._oracle import check_source
from topdown.core.rule_rows import CHECKED_ROWS

ENTRY_CALLS_ORDINARY = """
# [L0]
def entry():
    return ordinary()


def ordinary():
    return lower()


def lower():
    return 1
"""

ORDINARY_CALLS_L0 = """
def ordinary():
    return entry()


# [L0]
def entry():
    return 1
"""

TAGGED_CALLER = """
# [L1]
def ordinary():
    return entry()


# [L0]
def entry():
    return 1
"""

TWO_CALLEES = """
def ordinary():
    entry_a()
    entry_a()
    return entry_b()


# [L0]
def entry_a():
    return 1


# [L0]
def entry_b():
    return 1
"""

L0_CALLS_L0 = """
# [L0]
def first():
    return second()


# [L0]
def second():
    return 1
"""

MUTUAL = """
# [L0]
def ping(count):
    return pong(count)


def pong(count):
    return ping(count - 1)
"""

PY_TYPE = """
class Box:
    def ordinary(self, count):
        total = self.entry(count)
        return total + count * 2

    # [L0]
    def entry(self, count):
        scaled = count * 3
        return scaled + 1
"""


def _rows(source: str, path: str = "pkg/mod.py", toml: str | None = None) -> list:
    return [item for item in check_source(source, path, toml) if item.category == "l0-caller"]


class L0CallerTests(unittest.TestCase):
    def test_row_is_a_checked_warn_row(self) -> None:
        row = next(entry for entry in CHECKED_ROWS if entry.key == "CANON-01/l0-caller")
        self.assertEqual(row.default_level, "warn")

    def test_untagged_function_calling_an_l0_is_one_finding_at_the_caller(self) -> None:
        found = _rows(ORDINARY_CALLS_L0)
        self.assertEqual([(item.line, item.level) for item in found], [(2, "warn")])
        self.assertIn("'ordinary' calls 'entry'", found[0].message)

    def test_entry_calling_ordinary_code_is_not_a_finding(self) -> None:
        self.assertEqual(_rows(ENTRY_CALLS_ORDINARY), [])

    def test_l0_calling_l0_is_not_a_finding(self) -> None:
        self.assertEqual(_rows(L0_CALLS_L0), [])

    def test_one_finding_per_caller_callee_pair(self) -> None:
        found = _rows(TWO_CALLEES)
        self.assertEqual([item.line for item in found], [2, 2])
        self.assertEqual(len({item.message for item in found}), 2)

    def test_untagged_caller_emits_l0_caller_and_lookalike_on_l1_comment(self) -> None:
        everything = check_source(TAGGED_CALLER, "pkg/mod.py", None)
        self.assertTrue([item for item in everything if item.category == "l0-caller"])
        self.assertTrue([item for item in everything if item.category == "tag-lookalike"])

    def test_retired_require_tier_tags_still_checks_l0_caller(self) -> None:
        found = _rows(ORDINARY_CALLS_L0, toml="[thresholds]\nrequire_tier_tags = true\n")
        self.assertEqual([(item.line, item.level) for item in found], [(2, "warn")])

    def test_mutual_recursion_is_not_a_finding(self) -> None:
        self.assertEqual(_rows(MUTUAL), [])

    def test_test_files_are_not_checked(self) -> None:
        self.assertEqual(_rows(ORDINARY_CALLS_L0, "tests/test_mod.py"), [])

    def test_type_members_use_their_own_graph(self) -> None:
        found = _rows(PY_TYPE)
        self.assertEqual([item.line for item in found], [3])


if __name__ == "__main__":
    unittest.main()
