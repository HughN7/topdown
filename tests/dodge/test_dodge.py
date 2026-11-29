"""Run every dodge case: its rule key must fire, or the case is a declared expected failure."""

from __future__ import annotations

import unittest

from tests.unit._oracle import check_source
from topdown.core.rule_table import RULE_TABLE

from .cases import Case, all_cases

CASES = all_cases()


# [L0] Rule keys (RULE/category) that fire on one case's source
def fired_keys(case: Case) -> set[str]:
    found = check_source(case.source, case.path, case.toml)
    return {f"{entry.rule}/{entry.category}" for entry in found}


class DodgeSuiteTests(unittest.TestCase):
    def test_every_case_fires_or_is_a_declared_expected_failure(self) -> None:
        for case in CASES:
            with self.subTest(case=case.case_id):
                fired = case.rule_key in fired_keys(case)
                if case.expected_failure:
                    self.assertFalse(
                        fired, f"{case.case_id} now fires: drop its expected_failure marker"
                    )
                else:
                    self.assertTrue(fired, f"{case.case_id}: {case.rule_key} did not fire")

    def test_case_ids_are_unique(self) -> None:
        identifiers = [case.case_id for case in CASES]
        self.assertEqual(len(identifiers), len(set(identifiers)))

    def test_every_block_rule_has_a_case(self) -> None:
        covered = {case.rule_key for case in CASES}
        blocking = {row.key for row in RULE_TABLE if row.default_level == "block"}
        self.assertEqual(sorted(blocking - covered), [])


if __name__ == "__main__":
    unittest.main()
