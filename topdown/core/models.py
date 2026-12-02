"""Shared immutable data models for the Topdown core (no untyped escape hatches, zero I/O)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal, NamedTuple

from topdown.core.rule_table import RULE_CATEGORIES, RULE_IDS
from topdown.core.specs import LanguageSpec
from topdown.core.ts_node import TreeSitterNode

MAX_FUNCTION_LINES = 80
MAX_NESTING_DEPTH = 2
MAX_BUSINESS_DEPTH = 2
GAMING_NAME_PATTERN = re.compile(r"(?:_part\d+|_helper\d*|Part\d+|Helper\d*)$")
TEST_PATH_PATTERN = re.compile(
    r"(?:^|[/\\])(?:tests?|__tests__|specs?)(?:[/\\]|$)"
    r"|(?:^|[/\\])test_[^/\\]+\."
    r"|\.(?:test|spec)\.[^/\\]+$"
    r"|_test\.[^/\\]+$",
    re.IGNORECASE,
)

VALID_RULE_IDS: frozenset[str] = RULE_IDS
VALID_RULE_CATEGORIES: frozenset[str] = RULE_CATEGORIES

FnKey = tuple[str, int]
FnPair = tuple[FnKey, FnKey]
CallGraph = dict[FnKey, set[FnKey]]
DeclaredTags = dict[FnKey, int | None]


class OverloadSpan(NamedTuple):
    """Line span for an absorbed @overload stub or implementation anchor."""

    outer_start_line: int
    start_line: int
    end_line: int


class TypeComplexity(NamedTuple):
    """Measured inline generic nesting depth and anonymous tuple width."""

    max_depth: int
    max_tuple_width: int


class CcHotspot(NamedTuple):
    """Cognitive-complexity measurement for one function."""

    path: str
    name: str
    line: int
    complexity: int


@dataclass(frozen=True)
class Violation:
    path: str
    line: int
    rule: str
    message: str
    category: str | None = None
    confidence: Literal["structural", "review-candidate"] = "structural"
    level: Literal["block", "warn"] = "block"
    symbol: str = ""
    # The number the message prints (arity size, nesting depth, line count, cc); not identity.
    measure: int | None = field(default=None, compare=False)
    # Pre-0.11 symbol of a test-callback finding (`Enclosing#N`), kept only to read old baselines.
    legacy_symbol: str = field(default="", compare=False)


class RuleOutcome(NamedTuple):
    """Result every rule checker returns: violations plus consumed waiver lines."""

    violations: tuple[Violation, ...]
    used_directive_lines: frozenset[int]


@dataclass(frozen=True)
class RuleSpec:
    rule: str
    category: str | None = None

    @property
    def key(self) -> str:
        return f"{self.rule}/{self.category}" if self.category else self.rule


@dataclass(frozen=True)
class IgnoreDirective:
    line: int
    rules: frozenset[str]
    has_reason: bool
    is_wildcard: bool = False


@dataclass(frozen=True)
class FunctionEntry:
    name: str
    node: TreeSitterNode
    start_line: int
    end_line: int
    outer_start_line: int = 0
    overload_anchors: tuple[OverloadSpan, ...] = ()


@dataclass(frozen=True)
class ParsedSymbolRefs:
    """Per-block symbol reference facts used by dead-code and leaf-dedup rules."""

    defined: frozenset[str]
    referenced: frozenset[str]
    private_defs: tuple[tuple[str, int], ...] = ()


class LookalikeTag(NamedTuple):
    """A comment where a tier tag goes that looks like one ([T0], [L4], [l1]) but is not."""

    key: FnKey
    line: int
    text: str


@dataclass(frozen=True)
class ParsedBlock:
    file_path: str
    script_kind: Literal["instance", "module"] | None
    spec: LanguageSpec
    source_bytes: bytes
    raw_lines: tuple[str, ...]
    root_node: TreeSitterNode
    line_comment_lines: frozenset[int]
    comment_lines: frozenset[int]
    directives: dict[int, IgnoreDirective]
    top_functions: tuple[FunctionEntry, ...]
    member_functions: tuple[FunctionEntry, ...]
    call_graph: CallGraph
    declared_tags: DeclaredTags
    multi_tag_violations: tuple[Violation, ...]
    multi_tag_keys: frozenset[FnKey]
    imports: tuple[tuple[int, str], ...]
    inline_mods: tuple[str, ...]
    external_text: str
    cfg_test_lines: frozenset[int]
    lookalike_tags: tuple[LookalikeTag, ...] = ()


@dataclass(frozen=True)
class ParsedFile:
    rel_posix_path: str
    abs_path_str: str
    raw_source: str
    blocks: tuple[ParsedBlock, ...]
    parse_errors: tuple[str, ...] = ()


# [L3] Format Bracketed Rule Label
def format_rule_label(rule: str, category: str | None = None) -> str:
    return f"[{rule}/{category}]" if category else f"[{rule}]"
