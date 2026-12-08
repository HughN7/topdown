"""Checked rule rows for the optional [entry] tag: callers and lookalikes (both warn)."""

from __future__ import annotations

from topdown.core.rule_model import ALL_LANGUAGES, RuleRow

TAG_ROWS: tuple[RuleRow, ...] = (
    RuleRow(
        "CANON-01/l0-caller",
        "warn",
        "checked",
        "An untagged function calls a written [entry] (or legacy [L0]) in the same file; an "
        "[entry] is an entry point or is called only by [entry]s.",
        languages=ALL_LANGUAGES,
    ),
    RuleRow(
        "CANON-01/tag-lookalike",
        "warn",
        "checked",
        "A comment where a tag goes that looks like one ([L1], [T0], [Entry]) but is not; "
        "use [entry] or no tag.",
        languages=ALL_LANGUAGES,
    ),
)
