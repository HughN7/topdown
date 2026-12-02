"""CANON-01/tag-lookalike: advice for a comment where a tier tag goes that is not a tag (warn)."""

from __future__ import annotations

from topdown.core.config import TopdownConfig
from topdown.core.models import ParsedBlock, Violation

LOOKALIKE_MESSAGE = "'{text}' is not a tier tag -> use [L0] or no tag."
LOOKALIKE_FOLD = " '{text}' is not a tier tag; the valid tags are [L0], [L1], [L2], [L3]."


# [L0] One Finding Per Lookalike Comment; Silent When Tags Are Required (Folded Elsewhere)
def lookalike_violations(block: ParsedBlock, config: TopdownConfig) -> list[Violation]:
    if config.thresholds.require_tier_tags:
        return []
    return [
        Violation(
            block.file_path,
            tag.line,
            "CANON-01",
            LOOKALIKE_MESSAGE.format(text=tag.text),
            "tag-lookalike",
        )
        for tag in block.lookalike_tags
    ]
