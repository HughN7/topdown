"""Checked rule rows for the optional tier tag: [L0] callers and tag lookalikes (both warn)."""

from __future__ import annotations

from topdown.core.rule_model import ALL_LANGUAGES, RuleRow

TAG_ROWS: tuple[RuleRow, ...] = (
    RuleRow(
        "CANON-01/l0-caller",
        "warn",
        "checked",
        "An untagged function calls a written [L0] in the same file; an [L0] is an entry point "
        "or is called only by [L0]s. Tagged callers are reported by tier-tag.",
        languages=ALL_LANGUAGES,
    ),
    RuleRow(
        "CANON-01/tag-lookalike",
        "warn",
        "checked",
        "A comment where a tier tag goes that looks like one ([T0], [L4], [l1]) but is not; "
        "use [L0] or no tag.",
        languages=ALL_LANGUAGES,
    ),
)
