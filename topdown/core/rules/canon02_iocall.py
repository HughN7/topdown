"""CANON-02/io-call: a call to an I/O name inside a pure directory, after import aliases resolve."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator

from topdown.core.config import TopdownConfig
from topdown.core.ir.nodes import node_text
from topdown.core.lang_adapters import adapter_for
from topdown.core.models import ParsedBlock, RuleOutcome, RuleSpec, Violation
from topdown.core.roles.io_calls import (
    ARGUMENT_NODES,
    MACRO_CALL_NODES,
    NEW_CALL_NODES,
    NO_ARGUMENT_ONLY_NAMES,
    PROPERTY_READ_NODES,
)
from topdown.core.rules.rule_types import BlockRule
from topdown.core.ts_node import TreeSitterNode

RULE = "CANON-02"
CATEGORY = "io-call"
MESSAGE = "I/O call '{callee}' in pure module -> pass the value or a callable in from the shell."
NEW_DATE_CALLEE = "new Date"
CALLEE_FIELDS = ("function", "macro")
# One import binding: the local name, then its qualified spelling and its leaf (last) segment.
Binding = tuple[str, tuple[str, str]]
LEAF_SEPARATORS = re.compile(r"::|[./]")
FROM_PATTERN = re.compile(r"^from\s+([\w.]+)\s+import\s+(.+)$")
IMPORT_PATTERN = re.compile(r"^import\s+(.+)$")
JS_SOURCE_PATTERN = re.compile(r"""from\s+["']([^"']+)["']""")
JS_NAMED_PATTERN = re.compile(r"\{([^}]*)\}")
JS_NAMESPACE_PATTERN = re.compile(r"\*\s*as\s+(\w+)")
RUST_GROUP_PATTERN = re.compile(r"^(?:pub\s+)?use\s+([\w:]+)::\{([^}]*)\}")
RUST_USE_PATTERN = re.compile(r"^(?:pub\s+)?use\s+(.+?);?$")
GO_SPEC_PATTERN = re.compile(r'^(?:(\w+)\s+)?"([^"]+)"$')


# [L0] CANON-02/io-call: I/O Calls In One Block When Its File Lies Under pure_dirs
def check_io_calls(block: ParsedBlock, config: TopdownConfig) -> RuleOutcome:
    if not _under_pure_dirs(block.file_path, config.boundaries.pure_dirs):
        return RuleOutcome((), frozenset())
    entries = adapter_for(block.spec.name).io_calls
    aliases = _alias_map(block)
    return RuleOutcome(tuple(_block_violations(block, entries, aliases)), frozenset())


# [L1] Violations For Every Call-Like Node Of One Block Whose I/O Name Matches
def _block_violations(
    block: ParsedBlock, entries: tuple[str, ...], aliases: dict[str, tuple[str, str]]
) -> list[Violation]:
    found: list[Violation] = []
    for node in _call_nodes(block):
        callee = _matched_callee(block, node, entries, aliases)
        if callee is not None:
            message = MESSAGE.format(callee=callee)
            line = node.start_point[0] + 1
            found.append(Violation(block.file_path, line, RULE, message, CATEGORY))
    return found


# [L2] The Spelling That Makes A Call-Like Node An I/O Call, Or None When It Is Not One
def _matched_callee(
    block: ParsedBlock,
    node: TreeSitterNode,
    entries: tuple[str, ...],
    aliases: dict[str, tuple[str, str]],
) -> str | None:
    if node.type in NEW_CALL_NODES.get(block.spec.name, frozenset()):
        return _new_date_callee(block, node)
    if node.type in PROPERTY_READ_NODES.get(block.spec.name, frozenset()):
        written = "".join(node_text(block.source_bytes, node).split())
        return written if written in entries else None
    callee_node = _callee_node(node)
    if callee_node is None:
        return None
    written = "".join(node_text(block.source_bytes, callee_node).split())
    if "(" in written:  # the receiver is itself a call: that inner call is the I/O site
        return None
    callee = next(
        (spelling for spelling in _candidates(written, aliases) if _is_io_name(spelling, entries)),
        None,
    )
    if callee in NO_ARGUMENT_ONLY_NAMES.get(block.spec.name, frozenset()) and _has_arguments(
        block, node
    ):
        return None
    return callee


# [L3] Whether A Call Passes Any Argument (Only The No-Argument Form Of Some Names Is I/O)
def _has_arguments(block: ParsedBlock, node: TreeSitterNode) -> bool:
    kinds = ARGUMENT_NODES.get(block.spec.name, frozenset())
    holders: list[TreeSitterNode] = []
    for suffix in node.named_children:
        holders.extend((suffix, *suffix.named_children))
    return any(child.type in kinds and child.named_child_count for child in holders)


# [L3] `new Date()` With No Arguments Reads The Clock; Any Argument Makes It A Pure Value
def _new_date_callee(block: ParsedBlock, node: TreeSitterNode) -> str | None:
    constructor = node.child_by_field_name("constructor")
    if constructor is None or node_text(block.source_bytes, constructor) != "Date":
        return None
    arguments = node.child_by_field_name("arguments")
    if arguments is not None and arguments.named_child_count:
        return None
    return NEW_DATE_CALLEE


# [L2] Every Named Node That Is A Call, A Macro Call Or A `new` Expression In The Language
def _call_nodes(block: ParsedBlock) -> list[TreeSitterNode]:
    language = block.spec.name
    kinds = (
        block.spec.call_nodes
        | MACRO_CALL_NODES.get(language, frozenset())
        | NEW_CALL_NODES.get(language, frozenset())
        | PROPERTY_READ_NODES.get(language, frozenset())
    )
    return [node for node in _named_nodes(block.root_node) if node.type in kinds]


# [L2] Local Import Names Of One Block, Each Mapped To Its (Qualified, Leaf) Spellings
def _alias_map(block: ParsedBlock) -> dict[str, tuple[str, str]]:
    reader = BINDING_READERS.get(block.spec.name)
    if reader is None:
        return {}
    import_kinds = block.spec.import_nodes
    found: list[Binding] = []
    for node in _named_nodes(block.root_node):
        if node.type in import_kinds:
            found.extend(reader(node_text(block.source_bytes, node)))
    return dict(found)


# [L2] Python `from m import n as a` And `import m as a` Bindings (Plain `import m` Needs None)
def _python_bindings(text: str) -> list[Binding]:
    flat = " ".join(text.replace("(", " ").replace(")", " ").split())
    from_match = FROM_PATTERN.match(flat)
    if from_match is not None:
        return [_binding(part, from_match.group(1), ".") for part in _parts(from_match.group(2))]
    import_match = IMPORT_PATTERN.match(flat)
    if import_match is None:
        return []
    return [_binding(part, "", ".") for part in _parts(import_match.group(1)) if " as " in part]


# [L2] TS/TSX/JS `import { a as b } from "m"` And `import * as ns from "m"` Bindings
def _js_bindings(text: str) -> list[Binding]:
    flat = " ".join(text.split())
    source_match = JS_SOURCE_PATTERN.search(flat)
    if not flat.startswith("import") or source_match is None:
        return []
    module = source_match.group(1)
    found: list[Binding] = []
    for group in JS_NAMED_PATTERN.findall(flat):
        found.extend(_binding(part, module, ".") for part in _parts(group))
    namespace = JS_NAMESPACE_PATTERN.search(flat)
    if namespace is not None:
        found.append(_binding(f"{module} as {namespace.group(1)}", "", "."))
    return found


# [L2] Rust `use a::b;`, `use a::b as c;` And `use a::{b, c as d};` Bindings
def _rust_bindings(text: str) -> list[Binding]:
    flat = " ".join(text.split())
    group_match = RUST_GROUP_PATTERN.match(flat)
    if group_match is not None:
        return [_binding(part, group_match.group(1), "::") for part in _parts(group_match.group(2))]
    use_match = RUST_USE_PATTERN.match(flat)
    return [] if use_match is None else [_binding(use_match.group(1), "", "::")]


# [L2] Go `alias "path"` Import Binding (A Plain Import Binds Its Own Leaf, So Needs None)
def _go_bindings(text: str) -> list[Binding]:
    spec_match = GO_SPEC_PATTERN.match(" ".join(text.split()))
    if spec_match is None or spec_match.group(1) is None:
        return []
    return [_binding(f"{spec_match.group(2)} as {spec_match.group(1)}", "", "/")]


# [L3] One `name [as alias]` Import Part Under An Optional Module, As A Binding
def _binding(part: str, module: str, separator: str) -> Binding:
    name, _, alias = part.partition(" as ")
    name = name.strip()
    leaf = LEAF_SEPARATORS.split(name)[-1]
    qualified = f"{module}{separator}{name}" if module else name
    return (alias.strip() or leaf, (qualified, leaf))


# [L3] Comma-Separated Parts Of An Import List, Stripped And Without Empty Entries
def _parts(text: str) -> list[str]:
    return [part.strip() for part in text.split(",") if part.strip()]


# [L3] Named Node Of A Language Module Of The Parse Tree, Walked Iteratively
def _named_nodes(root: TreeSitterNode) -> Iterator[TreeSitterNode]:
    stack = [root]
    while stack:
        node = stack.pop()
        yield node
        stack.extend(node.named_children)


# [L3] The Spellings A Written Callee Can Take: As Written, And Its Head Expanded Via An Import
def _candidates(written: str, aliases: dict[str, tuple[str, str]]) -> tuple[str, ...]:
    head, *tail = re.split(r"(?=[.:])", written, maxsplit=1)
    if head not in aliases:
        return (written,)
    qualified, leaf = aliases[head]
    rest = "".join(tail)
    return (written, f"{qualified}{rest}", f"{leaf}{rest}")


# [L3] Whether A Spelling Names An Entry: Exactly, Or Under A `prefix.*` / `prefix::*` Glob
def _is_io_name(spelling: str, entries: tuple[str, ...]) -> bool:
    return any(
        spelling == entry or (entry.endswith("*") and spelling.startswith(entry[:-1]))
        for entry in entries
    )


# [L3] The Expression A Call Invokes: Its `function` Or `macro` Field, Else Its First Child
def _callee_node(node: TreeSitterNode) -> TreeSitterNode | None:
    for field in CALLEE_FIELDS:
        callee = node.child_by_field_name(field)
        if callee is not None:
            return callee
    return node.named_children[0] if node.named_child_count else None


# [L3] Path Equals Or Lies Under One Of The Declared Pure Directories
def _under_pure_dirs(file_path: str, pure_dirs: tuple[str, ...]) -> bool:
    return any(
        bool(prefix) and (file_path == prefix or file_path.startswith(f"{prefix}/"))
        for prefix in pure_dirs
    )


# [L3] io-call Can Fire Only When pure_dirs Is Declared
def _io_call_active(config: TopdownConfig) -> bool:
    return bool(config.boundaries.pure_dirs)


BINDING_READERS: dict[str, Callable[[str], list[Binding]]] = {
    "python": _python_bindings,
    "typescript": _js_bindings,
    "tsx": _js_bindings,
    "javascript": _js_bindings,
    "rust": _rust_bindings,
    "go": _go_bindings,
}
BLOCK_RULES: tuple[BlockRule, ...] = (
    BlockRule(RuleSpec(RULE, CATEGORY), check_io_calls, _io_call_active),
)
