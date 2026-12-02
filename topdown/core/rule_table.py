"""Single rule table: lookups over the checked and taught rows, and `rules --table` lines (leaf).

The row record is in rule_model.py, the checked rows in rule_rows.py and the taught rows in
rule_taught.py. This module keeps the public names the engine imports from rule_table.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence

from topdown.core.lang_adapters import ADAPTERS, LanguageAdapter
from topdown.core.rule_model import (
    ALL_LANGUAGES,
    ANNOTATED_LANGUAGES,
    TYPE_LANGUAGES,
    TYPED_LANGUAGES,
    Label,
    Level,
    RuleRow,
)
from topdown.core.rule_rows import CHECKED_ROWS
from topdown.core.rule_taught import TAUGHT_ROWS

__all__ = [
    "ALL_LANGUAGES",
    "ANNOTATED_LANGUAGES",
    "CHECKED_ROWS",
    "Label",
    "Level",
    "ROWS_BY_KEY",
    "RULE_CATEGORIES",
    "RULE_IDS",
    "RULE_TABLE",
    "RuleRow",
    "TAUGHT_ROWS",
    "TYPED_LANGUAGES",
    "TYPE_LANGUAGES",
    "default_level",
    "format_rule_line",
    "rule_row_dicts",
]

RULE_TABLE: tuple[RuleRow, ...] = (*CHECKED_ROWS, *TAUGHT_ROWS)
# Only rows with a checker are registry keys: config keys, RULE_IDS and levels derive from these.
ROWS_BY_KEY: dict[str, RuleRow] = {row.key: row for row in RULE_TABLE if row.checker}
RULE_IDS: frozenset[str] = frozenset({row.rule for row in ROWS_BY_KEY.values()})
RULE_CATEGORIES: frozenset[str] = frozenset(ROWS_BY_KEY)


# [L0] Default Level For A Rule Key (Unknown Keys And Bare Rule Ids Fall Back To block)
def default_level(key: str) -> Level:
    row = ROWS_BY_KEY.get(key)
    return "block" if row is None else row.default_level


# [L2] One `topdown rules --table` Line: Key, Default Level, Label (With Scope), Summary, Then Any
# Language Whose Default Differs (`  {rust: off}`)
def format_rule_line(row: RuleRow, adapters: Mapping[str, LanguageAdapter] = ADAPTERS) -> str:
    tag = f"{row.label}: {row.scope}" if row.scope else row.label
    line = f"{row.key}  {row.default_level}  [{tag}]  {row.summary}"
    differing = [
        f"{name}: {adapter.default_rule_levels[row.key]}"
        for name, adapter in adapters.items()
        if adapter.default_rule_levels.get(row.key, row.default_level) != row.default_level
    ]
    return f"{line}  {{{', '.join(differing)}}}" if differing else line


# [L2] Rule Rows As Plain Dicts (the `topdown rules --table --json` shape)
def rule_row_dicts(rows: Sequence[RuleRow]) -> list[dict[str, object]]:
    return [dataclasses.asdict(row) for row in rows]
