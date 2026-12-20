"""Shared row runner for the per-language imposition tables (tests/unit/test_imposition_table_*.py).

A row is one snippet, one probe and the value its original assertion expected. observe() runs the
probe the way the original helper did, and check_rows() compares it with the same assertion
(assertEqual, or assertIn for Contains), so a row asserts exactly what its test asserted.
"""

from __future__ import annotations

import unittest
from collections.abc import Callable, Iterable
from typing import Any, NamedTuple

from tests.unit._oracle import check_source, parse
from tests.unit.test_member_accessor_rules import type_members
from tests.unit.test_order_property_reads import order_findings
from topdown.core.models import Violation
from topdown.core.roles.imposed_signatures import imposition_of
from topdown.core.roles.members import (
    has_only_receiver_parameters,
    is_computed_property,
    is_ui_element_member,
    returns_ui_element,
)
from topdown.core.rules import llm01_fragments
from topdown.core.rules.canon01_size import body_code_lines
from topdown.core.rules.member_exemptions import is_short_getter

DEFAULT = "default"  # check_source(source, path): the default config, tier tags off
RULES_ONLY = "none"  # check_source(source, path, None), the config some original helpers passed
TIER_TAGS_ON = "[thresholds]\nrequire_tier_tags = true\n"

MEMBER_PROBES = frozenset(
    {
        "accessor",
        "code-lines",
        "tier-exempt",
        "role-ui-element",
        "role-returns-ui-element",
        "role-computed-property",
        "role-receiver-only",
        "single-use-flagged",
        "imposition",
    }
)
HAS_CATEGORY = {
    "has-call-depth": "call-depth",
    "has-tier-tag": "tier-tag",
    "has-nesting-max": "nesting-max",
}


class Row(NamedTuple):
    case: str
    path: str
    source: str
    probe: str
    expected: Any
    member: str = ""
    config: str = DEFAULT


class Contains(NamedTuple):
    """Expectation for assertIn: the value must be among the observed results."""

    value: Any


# [L0] Expected Message Of One Call-Depth Finding, As The Rule Words It
def call_depth_message(name: str, depth: int, chain: str) -> str:
    return (
        f"'{name}' reaches call depth {depth} ({chain}; max depth 3 "
        "in one file, [entry] does not exempt depth) "
        f"-> call these steps from '{name}' instead of chaining them."
    )


# [L0] Findings Of The Default Rule Set For One Row's Snippet, Under The Row's Config
def _violations(row: Row) -> list[Violation]:
    if row.config == RULES_ONLY:
        return check_source(row.source, row.path, None)
    return check_source(row.source, row.path)


# [L0] Line Numbers Of One CANON-03 Category, Optionally Only At One Level
def _canon03_lines(row: Row, category: str, level: str | None = None) -> list[int]:
    found = [v for v in _violations(row) if (v.rule, v.category) == ("CANON-03", category)]
    if level is not None:
        found = [v for v in found if v.level == level]
    return [v.line for v in found]


# [L0] Lines Of The Escape-Bag Findings And Then The Arity Findings For Implementation Members
def _implementation_lines(row: Row) -> list[int]:
    return _canon03_lines(row, "arity") + _canon03_lines(row, "escape-bag")


# [L0] Lines Of Tier-Tag Findings, Under The Tier-Tag Config The Tier-Tag Tests Use
def _tier_tag_lines(row: Row) -> list[int]:
    found = check_source(row.source, row.path, TIER_TAGS_ON)
    return sorted(v.line for v in found if v.category == "tier-tag")


# [L0] (Line, Category) Of The LLM-08 Findings
def _llm08(row: Row) -> list[tuple[int, str]]:
    return [(v.line, v.category) for v in _violations(row) if v.rule == "LLM-08"]


# [L0] Call-Depth Messages, Sorted By Line As The Call-Depth Tests Read Them
def _call_depth_messages(row: Row) -> list[str]:
    found = sorted(_violations(row), key=lambda v: v.line)
    return [v.message for v in found if v.category == "call-depth"]


# [L0] Whether The Snippet Has Any Call-Depth Finding
def _call_depth_present(row: Row) -> bool:
    return any(v.category == "call-depth" for v in _violations(row))


# [L0] The Parsed First Block, Its Type Members (Order Domain) Keyed By Name
def _type_members(row: Row) -> tuple[Any, dict[str, Any]]:
    block, _, members = type_members(row.source, row.path)
    return block, members


# [L0] The Parsed First Block And Its Member Functions Keyed By Name
def _member_functions(row: Row) -> tuple[Any, dict[str, Any]]:
    block = parse(row.source, row.path).blocks[0]
    return block, {entry.name: entry for entry in block.member_functions}


# [L0] Whether The Named Member Is A Short Getter (Accessor Shape)
def _accessor(row: Row) -> bool:
    block, members = _type_members(row)
    return bool(is_short_getter(block, members[row.member]))


# [L0] Code-Line Count Of The Named Member's Body
def _code_lines(row: Row) -> int:
    block, members = _type_members(row)
    return body_code_lines(block, members[row.member])


# [L0] Whether The Named Member Is Exempt: Tier Tags On, And No Missing-Tag Finding For It
def _tier_exempt(row: Row) -> bool:
    _, members = _member_functions(row)
    line = members[row.member].start_line
    found = check_source(row.source, row.path, TIER_TAGS_ON)
    return not any(
        v.category == "tier-tag" and v.line == line and "is missing a tier signpost" in v.message
        for v in found
    )


# [L0] Whether The Named Member Is A SwiftUI-Style Or Framework UI Element
def _role_ui_element(row: Row) -> bool:
    block, members = _member_functions(row)
    return bool(is_ui_element_member(block, members[row.member]))


# [L0] Whether The Named Member's Declared Return Type Is A UI Element
def _role_returns_ui_element(row: Row) -> bool:
    block, members = _member_functions(row)
    return bool(returns_ui_element(block, members[row.member]))


# [L0] Whether The Named Member Is A Computed Property
def _role_computed_property(row: Row) -> bool:
    block, members = _member_functions(row)
    return bool(is_computed_property(block, members[row.member]))


# [L0] Whether The Named Member Takes Only Its Receiver As Parameter
def _role_receiver_only(row: Row) -> bool:
    block, members = _member_functions(row)
    return bool(has_only_receiver_parameters(block, members[row.member].node))


# [L0] Whether The Named Member's Start Line Is Flagged By The Single-Use-Tiny Rule
def _single_use_flagged(row: Row) -> bool:
    block, members = _member_functions(row)
    flagged = {v.line for v in llm01_fragments.check_single_use_tiny(block).violations}
    return members[row.member].start_line in flagged


# [L0] Imposition Resolution State Of The Named Top-Level Or Member Function
def _imposition(row: Row) -> Any:
    block = parse(row.source, row.path).blocks[0]
    entries = (*block.top_functions, *block.member_functions)
    entry = next(entry for entry in entries if entry.name == row.member)
    return imposition_of(block, entry.node)


# [L0] The Probe Functions, Keyed By The Name A Row Gives In Its `probe` Field
PROBES: dict[str, Callable[[Row], Any]] = {
    "escape-bag": lambda row: _canon03_lines(row, "escape-bag"),
    "escape-bag/block": lambda row: _canon03_lines(row, "escape-bag", "block"),
    "escape-bag/warn": lambda row: _canon03_lines(row, "escape-bag", "warn"),
    "arity": lambda row: _canon03_lines(row, "arity"),
    "arity/block": lambda row: _canon03_lines(row, "arity", "block"),
    "arity/warn": lambda row: _canon03_lines(row, "arity", "warn"),
    "arity/warn-count": lambda row: len(_canon03_lines(row, "arity", "warn")),
    "implementation-lines": _implementation_lines,
    "llm-08": _llm08,
    "tier-tag": _tier_tag_lines,
    "call-depth": _call_depth_messages,
    "call-depth-present": _call_depth_present,
    "order-findings": lambda row: order_findings(row.source, row.path),
    "order-count": lambda row: len(order_findings(row.source, row.path)),
    "accessor": _accessor,
    "code-lines": _code_lines,
    "tier-exempt": _tier_exempt,
    "role-ui-element": _role_ui_element,
    "role-returns-ui-element": _role_returns_ui_element,
    "role-computed-property": _role_computed_property,
    "role-receiver-only": _role_receiver_only,
    "single-use-flagged": _single_use_flagged,
    "imposition": _imposition,
}


# [L0] What One Row Observes: A Category Flag, Or The Probe Named By The Row
def observe(row: Row) -> Any:
    if row.probe in HAS_CATEGORY:
        return HAS_CATEGORY[row.probe] in {v.category for v in _violations(row)}
    return PROBES[row.probe](row)


# [L0] The Rows That Probe Rule Findings (Not A Member's Role Or Exemption)
def finding_rows(rows: Iterable[Row]) -> list[Row]:
    return [row for row in rows if row.probe not in MEMBER_PROBES]


# [L0] The Rows That Probe A Member's Role, Exemption Or Resolution State
def member_rows(rows: Iterable[Row]) -> list[Row]:
    return [row for row in rows if row.probe in MEMBER_PROBES]


# [L0] Run Each Row As A Subtest With The Assertion Its Original Test Made
def check_rows(test: unittest.TestCase, rows: Iterable[Row]) -> None:
    for row in rows:
        with test.subTest(case=row.case):
            observed = observe(row)
            if isinstance(row.expected, Contains):
                test.assertIn(row.expected.value, observed)
            else:
                test.assertEqual(observed, row.expected)
