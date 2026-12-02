"""Twin checks: an exempt source stays quiet, and one change to it makes the rule fire."""

from __future__ import annotations

import unittest
from collections.abc import Callable, Sequence
from typing import TypeVar

from tests.unit._oracle import check_source

Finding = TypeVar("Finding")


# [L0] (Line, "RULE/category") For Every Finding Of One Rule The Oracle Reports On A Source
def rule_findings(source: str, path: str, rule: str) -> list[tuple[int, str]]:
    return [
        (v.line, f"{v.rule}/{v.category}") for v in check_source(source, path) if v.rule == rule
    ]


# [L0] The One-Change Twin Reports `expected`, And The Exempt Variant Reports Nothing
def assert_exempt(
    test: unittest.TestCase,
    flagged: Callable[[str], Sequence[Finding]],
    source_that_fires: str,
    exempt_variant: str,
    *,
    expected: Finding,
) -> None:
    test.assertIn(expected, flagged(source_that_fires), "the one-change twin must fire")
    test.assertEqual(flagged(exempt_variant), [], "the exempt variant must stay quiet")
