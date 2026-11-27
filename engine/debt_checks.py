"""High-signal AST debt checks and cyclomatic complexity measurement."""

from __future__ import annotations

import ast
import math
import re
from typing import Any, NamedTuple

from tree_sitter_language_pack import get_parser

from engine.ast_collect import collect_block_functions, collect_member_containers, collect_top_functions
from engine.models import CallGraph, FunctionEntry, TEST_PATH_PATTERN, Violation
from engine.specs import LanguageSpec, is_svelte_path, spec_for_language, spec_for_path
from engine.svelte import extract_svelte_scripts

CC_BRANCH_NODES = frozenset({
    "if_statement",
    "elif_clause",
    "ternary_expression",
    "conditional_expression",
    "if_expression",
    "for_statement",
    "for_in_statement",
    "while_statement",
    "do_statement",
    "for_expression",
    "while_expression",
    "loop_expression",
    "except_clause",
    "catch_clause",
    "catch_block",
    "match_arm",
    "case_clause",
    "switch_case",
    "expression_case",
    "type_case",
    "switch_entry",
    "boolean_operator",
    "conjunction_expression",
    "disjunction_expression",
})
SHORT_CIRCUIT_OPS = frozenset({b"&&", b"||"})
CAST_NODE_TYPES = frozenset({"as_expression", "type_assertion"})
CAST_TARGET_TYPES = frozenset({"predefined_type", "type_identifier", "identifier"})
LAUNDERED_TYPE_NAMES = frozenset({b"unknown", b"any"})
TODO_MARKER_PATTERN = re.compile(r"\b(?:TODO|FIXME)\b")
TODO_LINK_PATTERN = re.compile(r"(?:#\d+|[A-Z][A-Z0-9]{1,9}-\d+|https?://|gh-\d+|issue\s*#?\d+)")
IDENT_USAGE_NODES = frozenset({
    "identifier",
    "simple_identifier",
    "shorthand_property_identifier",
    "shorthand_property_identifier_pattern",
})
MAX_CC_HOTSPOT = 10


class CcHotspot(NamedTuple):
    """Function-level cyclomatic complexity hotspot (CC > 10)."""

    path: str
    name: str
    line: int
    cc: int
    sloc: int
    mass: float


class SpanRange(NamedTuple):
    """Inclusive start/end byte or line span."""

    start: int
    end: int


class DeclSpans(NamedTuple):
    """Byte and overload line spans grouped by function name."""

    byte_spans: dict[str, list[SpanRange]]
    overload_spans: dict[str, list[SpanRange]]


class DeadPrivateContext(NamedTuple):
    """Context inputs for single-file dead-private function detection."""

    spec: LanguageSpec
    file_path: str
    call_graph: CallGraph
    external_text: str = ""


# [L0] Collect File CC Hotspots
def collect_file_cc_hotspots(source: str, file_path: str) -> tuple[tuple[CcHotspot, ...], float]:
    """Measure per-function cyclomatic complexity hotspots (CC > 10) and total complexity mass."""
    if not is_svelte_path(file_path):
        spec = spec_for_path(file_path)
        if spec is None:
            return (), 0.0
        file_hotspots, file_mass = measure_spec_cc_hotspots(source.encode("utf-8"), file_path, spec)
        return tuple(file_hotspots), file_mass

    hotspots: list[CcHotspot] = []
    total_mass = 0.0
    for block in extract_svelte_scripts(source, file_path):
        block_spec = spec_for_language(block.lang)
        if block_spec is None:
            continue
        block_hotspots, block_mass = measure_spec_cc_hotspots(
            block.padded_source.encode("utf-8"), file_path, block_spec
        )
        hotspots.extend(block_hotspots)
        total_mass += block_mass
    hotspots.sort(key=lambda item: (item.line, item.name))
    return tuple(hotspots), round(total_mass, 2)


# topdown-ignore(CANON-03/arity, reason="matches Wave 5 check_debt_rules API contract")
# [L0] Check High-Signal Debt Rules
def check_debt_rules(
    root_node: Any,
    source_bytes: bytes,
    top_functions: list[FunctionEntry],
    *,
    spec: LanguageSpec,
    file_path: str,
    call_graph: CallGraph,
    external_text: str = "",
) -> list[Violation]:
    """Run CANON-03/type-laundering, LLM-06/unlinked-todo, and LLM-06/dead-private checks."""
    dead_ctx = DeadPrivateContext(
        spec=spec,
        file_path=file_path,
        call_graph=call_graph,
        external_text=external_text,
    )
    return (
        check_type_laundering(root_node, source_bytes, spec=spec, file_path=file_path)
        + check_unlinked_todos(root_node, source_bytes, spec=spec, file_path=file_path)
        + check_dead_privates(root_node, source_bytes, top_functions, ctx=dead_ctx)
    )


# [L1] Measure Spec CC Hotspots
def measure_spec_cc_hotspots(
    source_bytes: bytes,
    file_path: str,
    spec: LanguageSpec,
) -> tuple[list[CcHotspot], float]:
    tree = get_parser(spec.name).parse(source_bytes)
    top_functions = collect_top_functions(tree.root_node, source_bytes, spec)
    member_functions = [
        fn_entry
        for children in collect_member_containers(tree.root_node, spec)
        for fn_entry in collect_block_functions(children, source_bytes, spec=spec)
    ]
    all_functions = sorted(top_functions + member_functions, key=lambda entry: (entry.start_line, entry.name))
    hotspots: list[CcHotspot] = []
    total_mass = 0.0
    for entry in all_functions:
        cc, sloc, mass = measure_function_complexity(entry.node, source_bytes, spec)
        total_mass += mass
        if cc > MAX_CC_HOTSPOT:
            hotspots.append(
                CcHotspot(
                    path=file_path,
                    name=entry.name,
                    line=entry.start_line,
                    cc=cc,
                    sloc=sloc,
                    mass=mass,
                )
            )
    return hotspots, round(total_mass, 2)


# [L1] Check TS/TSX Chained Type Laundering
def check_type_laundering(
    root_node: Any,
    source_bytes: bytes,
    *,
    spec: LanguageSpec,
    file_path: str,
) -> list[Violation]:
    if spec.name not in {"typescript", "tsx"}:
        return []
    violations: list[Violation] = []
    suppressed_inner: set[SpanRange] = set()
    for node in collect_nodes_by_type(root_node, CAST_NODE_TYPES):
        span = SpanRange(int(node.start_byte), int(node.end_byte))
        if span in suppressed_inner:
            continue
        inner_cast = unwrap_laundered_cast(node, source_bytes)
        if inner_cast is None:
            continue
        suppressed_inner.add(SpanRange(int(inner_cast.start_byte), int(inner_cast.end_byte)))
        violations.append(
            Violation(
                file_path,
                int(node.start_point[0]) + 1,
                "CANON-03",
                "Chained type cast via 'unknown'/'any' launders static type safety -> validate or decode at the boundary instead.",
                category="type-laundering",
                confidence="structural",
            )
        )
    return violations


# [L1] Check Unlinked Todo/Fixme Comments
def check_unlinked_todos(
    root_node: Any,
    source_bytes: bytes,
    *,
    spec: LanguageSpec,
    file_path: str,
) -> list[Violation]:
    if TEST_PATH_PATTERN.search(file_path):
        return []
    violations: list[Violation] = []
    for comment_node in collect_nodes_by_type(root_node, spec.comment_nodes):
        text = source_bytes[comment_node.start_byte : comment_node.end_byte].decode("utf-8", errors="replace")
        base_line = int(comment_node.start_point[0]) + 1
        violations.extend(scan_comment_todo_lines(text, base_line, file_path))
    return violations


# [L1] Check Dead Private Top-Level Functions
def check_dead_privates(
    root_node: Any,
    source_bytes: bytes,
    top_functions: list[FunctionEntry],
    *,
    ctx: DeadPrivateContext,
) -> list[Violation]:
    if not top_functions or ctx.spec.name == "go" or TEST_PATH_PATTERN.search(ctx.file_path):
        return []
    exported_all = extract_python_all_exports(root_node, source_bytes) if ctx.spec.name == "python" else frozenset()
    candidates = [
        entry
        for entry in top_functions
        if is_private_function(entry, spec=ctx.spec, exported_all=exported_all)
    ]
    if not candidates:
        return []

    candidate_names = {entry.name for entry in candidates}
    spans = build_decl_spans(top_functions, candidate_names)
    used_names = {callee[0] for callees in ctx.call_graph.values() for callee in callees if callee[0] in candidate_names}
    for ident_node in collect_nodes_by_type(root_node, IDENT_USAGE_NODES):
        name = source_bytes[ident_node.start_byte : ident_node.end_byte].decode("utf-8", errors="replace")
        if name not in candidate_names or name in used_names:
            continue
        if not is_in_decl_spans(ident_node, spans.byte_spans.get(name, ()), spans.overload_spans.get(name, ())):
            used_names.add(name)

    if ctx.external_text:
        used_names.update(
            name for name in candidate_names - used_names if re.search(rf"\b{re.escape(name)}\b", ctx.external_text)
        )

    return [
        Violation(
            ctx.file_path,
            entry.start_line,
            "LLM-06",
            f"Private helper '{entry.name}' appears unused in this module -> delete it or reference it directly.",
            category="dead-private",
            confidence="structural",
        )
        for entry in candidates
        if entry.name not in used_names
    ]


# [L2] Determine Private Function Eligibility
def is_private_function(
    entry: FunctionEntry,
    *,
    spec: LanguageSpec,
    exported_all: frozenset[str],
) -> bool:
    if spec.name == "python":
        is_dunder = entry.name.startswith("__") and entry.name.endswith("__")
        is_decorated = entry.outer_start_line != entry.start_line or (
            entry.node.parent is not None and entry.node.parent.type == "decorated_definition"
        )
        return (
            entry.name.startswith("_")
            and not is_dunder
            and not is_decorated
            and not entry.overload_anchors
            and entry.name not in exported_all
        )
    if spec.name in {"typescript", "tsx", "javascript"}:
        ancestors: list[str] = []
        cur = entry.node.parent
        while cur is not None and cur.type != "program":
            ancestors.append(cur.type)
            cur = cur.parent
        return "export_statement" not in ancestors
    if spec.name == "rust":
        if entry.name == "main" or any(ch.type == "visibility_modifier" for ch in entry.node.children):
            return False
        return not has_rust_attribute(entry.node, spec.comment_nodes)
    if spec.name == "swift":
        mod_node = next((ch for ch in entry.node.named_children if ch.type == "modifiers"), None)
        return mod_node is not None and any(
            mod.type == "visibility_modifier" and mod.text in {b"private", b"fileprivate"}
            for mod in mod_node.named_children
        )
    return False


# [L3] Measure Function Cyclomatic Complexity
def measure_function_complexity(fn_node: Any, source_bytes: bytes, spec: LanguageSpec) -> tuple[int, int, float]:
    """Compute cyclomatic complexity, source lines, and complexity mass for one function AST node."""
    cc = 1
    stack: list[Any] = list(reversed(fn_node.named_children))
    while stack:
        node = stack.pop()
        if node.type in spec.function_nodes:
            continue
        stack.extend(reversed(node.named_children))
        if node.type in CC_BRANCH_NODES:
            cc += 1
            continue
        op_node = node.child_by_field_name("operator") if node.type == "binary_expression" else None
        if op_node is not None and source_bytes[op_node.start_byte : op_node.end_byte] in SHORT_CIRCUIT_OPS:
            cc += 1
    sloc = max(1, (int(fn_node.end_point[0]) - int(fn_node.start_point[0])) + 1)
    return cc, sloc, round(cc * math.sqrt(sloc), 2)


# [L3] Unwrap Laundered Intermediate Cast
def unwrap_laundered_cast(cast_node: Any, source_bytes: bytes) -> Any | None:
    if cast_node.type == "as_expression":
        operand = cast_node.named_children[0] if cast_node.named_children else None
    else:
        operand = cast_node.named_children[1] if len(cast_node.named_children) >= 2 else None
    while operand is not None and operand.type == "parenthesized_expression":
        operand = operand.named_children[0] if operand.named_children else None
    if operand is None or operand.type not in CAST_NODE_TYPES:
        return None
    if operand.type == "as_expression":
        target = operand.named_children[1] if len(operand.named_children) >= 2 else None
    else:
        args = operand.named_children[0] if operand.named_children else None
        target = args.named_children[0] if args is not None and args.type == "type_arguments" and args.named_children else None
    if target is None or target.type not in CAST_TARGET_TYPES:
        return None
    if source_bytes[target.start_byte : target.end_byte] in LAUNDERED_TYPE_NAMES:
        return operand
    return None


# [L3] Scan Comment Text Lines For Unlinked Markers
def scan_comment_todo_lines(text: str, base_line: int, file_path: str) -> list[Violation]:
    violations: list[Violation] = []
    for offset, raw_line in enumerate(text.splitlines()):
        if TODO_MARKER_PATTERN.search(raw_line) and not TODO_LINK_PATTERN.search(raw_line):
            violations.append(
                Violation(
                    file_path,
                    base_line + offset,
                    "LLM-06",
                    "Unlinked TODO/FIXME comment -> resolve it or link an issue/ticket reference (#123, PROJ-42, or URL).",
                    category="unlinked-todo",
                    confidence="structural",
                )
            )
    return violations


# [L3] Extract Python Module __all__ String Exports
def extract_python_all_exports(root_node: Any, source_bytes: bytes) -> frozenset[str]:
    exports: set[str] = set()
    top_stmts = [
        child.named_children[0]
        if child.type == "expression_statement" and child.named_children
        else child
        for child in root_node.named_children
    ]
    stack: list[Any] = [
        stmt.child_by_field_name("right")
        for stmt in top_stmts
        if stmt.type in {"assignment", "augmented_assignment"}
        and (left := stmt.child_by_field_name("left")) is not None
        and source_bytes[left.start_byte : left.end_byte] == b"__all__"
        and stmt.child_by_field_name("right") is not None
    ]
    while stack:
        node = stack.pop()
        stack.extend(reversed(node.named_children))
        if node.type != "string":
            continue
        raw = source_bytes[node.start_byte : node.end_byte].decode("utf-8", errors="replace")
        try:
            val = ast.literal_eval(raw)
        except (ValueError, SyntaxError):
            val = None
        if isinstance(val, str):
            exports.add(val)
    return frozenset(exports)


# [L3] Check Preceding Rust Attribute Item
def has_rust_attribute(fn_node: Any, comment_nodes: frozenset[str]) -> bool:
    prev = fn_node.prev_named_sibling
    while prev is not None and prev.type in comment_nodes:
        prev = prev.prev_named_sibling
    return prev is not None and prev.type == "attribute_item"


# [L3] Collect AST Nodes By Type
def collect_nodes_by_type(root_node: Any, node_types: frozenset[str]) -> list[Any]:
    found: list[Any] = []
    stack: list[Any] = [root_node]
    while stack:
        node = stack.pop()
        if node.type in node_types:
            found.append(node)
        stack.extend(reversed(node.named_children))
    return found


# [L3] Build Declaration Spans For Candidate Names
def build_decl_spans(top_functions: list[FunctionEntry], candidate_names: set[str]) -> DeclSpans:
    byte_spans: dict[str, list[SpanRange]] = {}
    overload_spans: dict[str, list[SpanRange]] = {}
    for entry in top_functions:
        if entry.name not in candidate_names:
            continue
        span_node = (
            entry.node.parent
            if entry.node.type == "arrow_function"
            and entry.node.parent is not None
            and entry.node.parent.type == "variable_declarator"
            else entry.node
        )
        byte_spans.setdefault(entry.name, []).append(SpanRange(int(span_node.start_byte), int(span_node.end_byte)))
        if entry.overload_anchors:
            overload_spans.setdefault(entry.name, []).extend(
                SpanRange(anchor.outer_start_line, anchor.end_line) for anchor in entry.overload_anchors
            )
    return DeclSpans(byte_spans=byte_spans, overload_spans=overload_spans)


# [L3] Check Identifier Node Against Declaration Spans
def is_in_decl_spans(
    ident_node: Any,
    byte_spans: tuple[SpanRange, ...] | list[SpanRange],
    overload_spans: tuple[SpanRange, ...] | list[SpanRange],
) -> bool:
    start_b = int(ident_node.start_byte)
    end_b = int(ident_node.end_byte)
    if any(span.start <= start_b and end_b <= span.end for span in byte_spans):
        return True
    ident_line = int(ident_node.start_point[0]) + 1
    return any(span.start <= ident_line <= span.end for span in overload_spans)
