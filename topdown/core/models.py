"""Shared immutable data models for the Topdown core (no untyped escape hatches, zero I/O)."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal, NamedTuple, Protocol

from topdown.core.specs import LanguageSpec

MAX_FUNCTION_LINES = 80
MAX_NESTING_DEPTH = 2
MAX_BUSINESS_DEPTH = 2
MAX_MODULE_CODE_LINES = 450
MAX_MODULE_FUNCTIONS = 15
GAMING_NAME_PATTERN = re.compile(r"(?:_part\d+|_helper\d*|Part\d+|Helper\d*)$")
TEST_PATH_PATTERN = re.compile(
    r"(?:^|[/\\])(?:tests?|__tests__|specs?)(?:[/\\]|$)"
    r"|(?:^|[/\\])test_[^/\\]+\."
    r"|\.(?:test|spec)\.[^/\\]+$"
    r"|_test\.[^/\\]+$",
    re.IGNORECASE,
)

VALID_RULE_IDS: frozenset[str] = frozenset(
    {
        "CANON-01",
        "CANON-02",
        "CANON-03",
        "CANON-05",
        "CANON-08",
        "LLM-02",
        "LLM-03",
        "LLM-05",
        "LLM-06",
        "LLM-07",
        "LLM-08",
    }
)
VALID_RULE_CATEGORIES: frozenset[str] = frozenset(
    {
        "CANON-02/io-import",
        "CANON-02/shell-import",
        "CANON-02/unmapped-dir",
        "CANON-03/arity",
        "CANON-03/state-candidate",
        "CANON-03/tuple-width",
        "CANON-03/generic-depth",
        "CANON-03/type-laundering",
        "CANON-03/escape-bag",
        "CANON-05/nesting-depth",
        "CANON-05/nested-fn",
        "CANON-05/nested-ternary",
        "CANON-08/missing-reason",
        "CANON-08/stale-waiver",
        "LLM-02/empty-catch",
        "LLM-02/panic-unwrap",
        "LLM-02/default-fallback",
        "LLM-03/vague-name",
        "LLM-03/single-char",
        "LLM-05/gaming-name",
        "LLM-05/line-packing",
        "LLM-06/unlinked-todo",
        "LLM-06/dead-private",
        "LLM-07/test-branching",
        "LLM-08/duplicate-leaf",
    }
)

FnKey = tuple[str, int]
FnPair = tuple[FnKey, FnKey]
CallGraph = dict[FnKey, set[FnKey]]
DeclaredTags = dict[FnKey, int | None]
Point = tuple[int, int]


class TreeSitterNode(Protocol):
    """Structural type for tree-sitter CST nodes so core code stays fully typed."""

    @property
    def type(self) -> str: ...
    @property
    def start_byte(self) -> int: ...
    @property
    def end_byte(self) -> int: ...
    @property
    def start_point(self) -> Point: ...
    @property
    def end_point(self) -> Point: ...
    @property
    def children(self) -> Sequence[TreeSitterNode]: ...
    @property
    def named_children(self) -> Sequence[TreeSitterNode]: ...
    @property
    def text(self) -> bytes | None: ...
    @property
    def is_named(self) -> bool: ...
    @property
    def is_error(self) -> bool: ...
    @property
    def is_missing(self) -> bool: ...
    @property
    def has_error(self) -> bool: ...
    @property
    def parent(self) -> TreeSitterNode | None: ...

    def child_by_field_name(self, name: str) -> TreeSitterNode | None: ...

    def field_name_for_child(self, child_index: int) -> str | None: ...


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
    """Cyclomatic-complexity measurement for one function."""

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
