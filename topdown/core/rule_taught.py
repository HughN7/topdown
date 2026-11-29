"""Taught rule rows: principles with no checker, labelled [taught] (LLM-01 is [partial]).

These rows are table data only. They never enter RULE_IDS, RULE_CATEGORIES or ROWS_BY_KEY, so
CANON-04, CANON-06 and LLM-04 are rejected as [rules] keys. LLM-01 stays a rule id through its
checked categories (LLM-01/trampoline, LLM-01/single-use-tiny), not through this row.
"""

from __future__ import annotations

from topdown.core.rule_model import RuleRow

TAUGHT_ROWS: tuple[RuleRow, ...] = (
    RuleRow(
        key="CANON-04",
        default_level="off",
        label="taught",
        summary="Zero implicit mutation: accept explicit inputs and return new values; never "
        "mutate a passed-in argument in place.",
        checker=False,
    ),
    RuleRow(
        key="CANON-06",
        default_level="off",
        label="taught",
        summary="Self-documenting naming: positive booleans only (is_valid, never not_valid); "
        "compound conditions as named predicates; units in numeric names (_cents, _ms).",
        checker=False,
    ),
    RuleRow(
        key="LLM-01",
        default_level="off",
        label="partial",
        summary="No hollow trampoline wrappers: no pass-through functions and no single-use "
        "wrapper classes or helper factories; prefer flat local code.",
        scope="trampoline and single-use-tiny functions only; wrapper classes and factories are "
        "not checked",
        checker=False,
    ),
    RuleRow(
        key="LLM-04",
        default_level="off",
        label="taught",
        summary="No single-use DTO bloat: use the language's named or keyword parameters, not "
        "one-off parameter wrapper types.",
        checker=False,
    ),
)
