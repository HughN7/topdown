"""CANON-01/tag-lookalike: advice for a comment where a tag goes that is not [entry] (warn)."""

from __future__ import annotations

from topdown.core.models import ParsedBlock, Violation

LOOKALIKE_MESSAGE = "'{text}' is not a valid tag -> use [entry] or no tag."


# One Finding Per Lookalike Comment
def lookalike_violations(block: ParsedBlock) -> list[Violation]:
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
