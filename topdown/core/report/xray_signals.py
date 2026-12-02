"""X-Ray scope signal extraction: awaits, error sites, and unknown/dynamic edges."""

from __future__ import annotations

from typing import NamedTuple

from topdown.core.specs import LanguageSpec
from topdown.core.ts_node import TreeSitterNode

_JS_TIMERS = frozenset(
    {
        "setTimeout",
        "setInterval",
        "requestAnimationFrame",
        "$effect",
        "$effect.pre",
        "onMount",
        "onDestroy",
        "addEventListener",
    }
)
_JS_TRY = {"try_statement": "try", "catch_clause": "catch", "finally_clause": "finally"}
AWAIT_NODE_TYPES: dict[str, str] = {
    "python": "await",
    "typescript": "await_expression",
    "tsx": "await_expression",
    "javascript": "await_expression",
    "rust": "await_expression",
    "swift": "await_expression",
}
ERROR_NODE_KINDS: dict[str, dict[str, str]] = {
    "python": {
        "try_statement": "try",
        "except_clause": "except",
        "except_group_clause": "except",
        "finally_clause": "finally",
    },
    "typescript": _JS_TRY,
    "tsx": _JS_TRY,
    "javascript": _JS_TRY,
    "rust": {"try_expression": "?"},
    "swift": {"do_statement": "do", "catch_block": "catch", "try_expression": "try"},
    "go": {"defer_statement": "defer"},
}
ERROR_CALL_KINDS: dict[tuple[str, str], str] = {
    ("swift", "defer"): "defer",
    ("go", "recover"): "recover",
}
DYNAMIC_CALL_NAMES: dict[str, frozenset[str]] = {
    "python": frozenset({"__import__", "importlib.import_module", "getattr"}),
}
FRAMEWORK_CALL_NAMES: dict[str, frozenset[str]] = {
    "typescript": _JS_TIMERS,
    "tsx": _JS_TIMERS,
    "javascript": _JS_TIMERS,
    "rust": frozenset({"tokio::spawn"}),
    "swift": frozenset({"Task", "Task.detached"}),
}
JS_TS_LANGS = frozenset({"typescript", "tsx", "javascript"})
JS_FRAMEWORK_SUFFIXES = (
    ".setTimeout",
    ".setInterval",
    ".requestAnimationFrame",
    ".addEventListener",
    ".on",
)
NAMED_DEF_SCOPES = frozenset(
    {
        "class_definition",
        "class_declaration",
        "struct_item",
        "impl_item",
        "enum_item",
        "mod_item",
        "protocol_declaration",
    }
)


class XraySignals(NamedTuple):
    """Extracted await lines, error sites, and unknown edges for one AST scope."""

    await_lines: list[int]
    error_sites: list[dict[str, object]]
    unknown_edges: list[dict[str, object]]


class Signal(NamedTuple):
    """One classified node: bucket kind, 1-based line, label, and detail text."""

    bucket: str
    line: int
    label: str
    detail: str


# [L0] Collect Awaits, Error Sites, And Unknown Edges For One Scope
def collect_scope_signals(
    root_node: TreeSitterNode,
    source_bytes: bytes,
    *,
    spec: LanguageSpec,
    stop_types: frozenset[str] = frozenset(),
    skip_keys: frozenset[tuple[int, int, str]] = frozenset(),
) -> XraySignals:
    await_lines: set[int] = set()
    error_sites: list[dict[str, object]] = []
    unknown_edges: list[dict[str, object]] = []
    stack = [root_node]
    while stack:
        node = stack.pop()
        node_key = (node.start_byte, node.end_byte, node.type)
        if node is not root_node and (node.type in stop_types or node_key in skip_keys):
            continue
        stack.extend(reversed(node.named_children))
        signal = _classify(node, source_bytes, spec)
        if signal is None:
            continue
        if signal.bucket == "await":
            await_lines.add(signal.line)
        elif signal.bucket == "error":
            error_sites.append({"line": signal.line, "kind": signal.label})
        else:
            unknown_edges.append(
                {"line": signal.line, "kind": signal.label, "detail": signal.detail}
            )
    return XraySignals(
        sorted(await_lines),
        sorted(error_sites, key=lambda site: (int(str(site["line"])), str(site["kind"]))),
        sorted(
            unknown_edges,
            key=lambda edge: (int(str(edge["line"])), str(edge["kind"]), str(edge["detail"])),
        ),
    )


# [L1] Classify One Node Into An X-Ray Signal
def _classify(node: TreeSitterNode, source_bytes: bytes, spec: LanguageSpec) -> Signal | None:
    line = node.start_point[0] + 1
    if node.type == AWAIT_NODE_TYPES.get(spec.name, ""):
        return Signal("await", line, "", "")
    err_kind = ERROR_NODE_KINDS.get(spec.name, {}).get(node.type)
    if err_kind is not None:
        return Signal("error", line, err_kind, "")
    if spec.name == "go" and node.type == "go_statement":
        return Signal("unknown", line, "concurrent-spawn", "go routine")
    callee = _callee_of(node, spec)
    if callee is None:
        return None
    return _classify_call(spec, callee, _node_text(callee, source_bytes), line=line)


# [L0] (Line, Callee Text) Of Every Call In One Scope, Nested Definitions Skipped
def collect_call_sites(
    root_node: TreeSitterNode,
    source_bytes: bytes,
    *,
    spec: LanguageSpec,
    stop_types: frozenset[str] = frozenset(),
) -> list[tuple[int, str]]:
    sites: list[tuple[int, str]] = []
    stack = [root_node]
    while stack:
        node = stack.pop()
        if node is not root_node and node.type in stop_types:
            continue
        stack.extend(reversed(node.named_children))
        callee = _callee_of(node, spec)
        if callee is not None:
            sites.append((node.start_point[0] + 1, _node_text(callee, source_bytes)))
    return sorted(sites)


# [L2] Classify One Call Expression By Callee
def _classify_call(
    spec: LanguageSpec, callee: TreeSitterNode, text: str, *, line: int
) -> Signal | None:
    is_js_ts = spec.name in JS_TS_LANGS
    if is_js_ts and callee.type == "import":
        return Signal("unknown", line, "dynamic-edge", "import")
    if is_js_ts and callee.type == "subscript_expression":
        return Signal("unknown", line, "dynamic-edge", text)
    call_err = ERROR_CALL_KINDS.get((spec.name, text))
    if call_err is not None:
        return Signal("error", line, call_err, "")
    if text in DYNAMIC_CALL_NAMES.get(spec.name, frozenset()):
        return Signal("unknown", line, "dynamic-edge", text)
    if text in FRAMEWORK_CALL_NAMES.get(spec.name, frozenset()) or (
        is_js_ts and text.endswith(JS_FRAMEWORK_SUFFIXES)
    ):
        return Signal("unknown", line, "framework-or-timer-edge", text)
    return None


# [L3] The Callee Node Of A Call Expression (None For Any Other Node)
def _callee_of(node: TreeSitterNode, spec: LanguageSpec) -> TreeSitterNode | None:
    if node.type not in spec.call_nodes:
        return None
    return node.child_by_field_name("function") or (
        node.named_children[0] if node.named_children else None
    )


# [L3] Whitespace-Normalised Source Text Of One Node
def _node_text(node: TreeSitterNode, source_bytes: bytes) -> str:
    return " ".join(
        source_bytes[node.start_byte : node.end_byte].decode("utf-8", errors="replace").split()
    )
