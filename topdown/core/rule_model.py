"""Rule-row model: levels, honesty labels, language sets and the RuleRow record (leaf module)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

Level = Literal["block", "warn", "off"]
Label = Literal["checked", "partial", "taught"]


# Spec 11.12: C v1 runs no type-complexity or escape-bag rules; rows list who does.
TYPED_LANGUAGES: tuple[str, ...] = (
    "python",
    "typescript",
    "tsx",
    "javascript",
    "swift",
    "rust",
    "go",
)

# Languages whose annotations can carry an escape type (`any`, `Any`, `interface{}`). JavaScript has
# no type annotations, so the escape-bag and type-laundering rows leave it out.
ANNOTATED_LANGUAGES: tuple[str, ...] = (
    "python",
    "typescript",
    "tsx",
    "swift",
    "rust",
    "go",
)

# Every supported language (the spec registry: topdown/core/specs.py NAME_TO_SPEC).
ALL_LANGUAGES: tuple[str, ...] = (
    "python",
    "typescript",
    "tsx",
    "javascript",
    "rust",
    "swift",
    "go",
    "c",
    "zig",
)
# Languages whose declarations carry type nodes (canon01_types.TYPE_LANGUAGES).
TYPE_LANGUAGES: tuple[str, ...] = (
    "python",
    "typescript",
    "tsx",
    "javascript",
    "swift",
    "rust",
    "zig",
)


@dataclass(frozen=True)
class RuleRow:
    key: str
    default_level: Level
    label: Label
    summary: str
    scope: str = ""
    languages: tuple[str, ...] = ()
    promotable: bool = True
    demote_review_candidates: bool = False
    # False for a taught row: a principle that only base.md states, with no checker of its own.
    checker: bool = True

    # [L0] Rule Id Part Of The Key (Text Before The Slash)
    @property
    def rule(self) -> str:
        return self.key.partition("/")[0]

    # [L0] Category Part Of The Key (Text After The Slash; None For A Bare Rule Id)
    @property
    def category(self) -> str | None:
        _, sep, category = self.key.partition("/")
        return category if sep else None
