"""LLM-08: duplicate leaf primitives (same alpha-renamed skeleton as an earlier leaf helper)."""

from __future__ import annotations

import hashlib

from topdown.core.ir.nodes import node_text
from topdown.core.models import (
    FnKey,
    FunctionEntry,
    ParsedBlock,
    RuleOutcome,
    RuleSpec,
    Violation,
)
from topdown.core.roles.imposed_contracts import is_contract_imposed
from topdown.core.roles.imposed_signatures import Imposition, imposition_of
from topdown.core.rules.canon01_order import OrderDomain, member_call_edges, order_domains
from topdown.core.rules.llm08_skeleton import Signature, normalize_leaf_skeleton
from topdown.core.rules.rule_types import PlainBlockRule
from topdown.core.specs import LanguageSpec
from topdown.core.ts_node import TreeSitterNode

MIN_LEAF_BODY_LINES = 6
MIN_STATEMENTS = 6
BRACE_ONLY = frozenset({"{", "}", "};"})
STATEMENT_WRAPPERS = frozenset({"statements", "statement_list"})
SEPARATOR_SHAPES = {"positional_separator": "/", "keyword_separator": "*"}
DUPLICATE_LEAF_MESSAGE = (
    "Function '{name}' duplicates leaf helper '{first_name}' (line {first_line}); "
    "reuse the existing helper instead of adding a duplicate."
)


# [L0] LLM-08/duplicate-leaf: A 6+ Line Non-Entry Leaf Whose Skeleton Matches An Earlier One
def check_duplicate_leaves(block: ParsedBlock) -> RuleOutcome:
    seen: dict[tuple[object, ...], FnKey] = {}
    found: list[Violation] = []
    for entry in leaf_candidates(block):
        key: FnKey = (entry.name, entry.start_line)
        if _is_swift_requirement(block, entry):
            continue
        if count_leaf_body_lines(entry.node, block) < MIN_LEAF_BODY_LINES:
            continue
        sig = extract_signature(entry.node, block.source_bytes, block.spec)
        skeleton = normalize_leaf_skeleton(entry.node, block.source_bytes, block.spec, sig=sig)
        if not skeleton:
            continue
        first = seen.get(skeleton)
        if first is None:
            seen[skeleton] = key
        else:
            found.append(_duplicate(block.file_path, entry, first))
    return RuleOutcome(tuple(found), frozenset())


# [L1] Top-Level Functions And Type Members With No Out-Edge, In Source Order
def leaf_candidates(block: ParsedBlock) -> tuple[FunctionEntry, ...]:
    found: list[FunctionEntry] = []
    for domain in order_domains(block):
        found.extend(_domain_leaves(block, domain))
    return tuple(sorted(found, key=lambda entry: entry.start_line))


# [L0] Hash Of A Function's Alpha-Renamed Shape; None Below The Statement Floor Or Without A Body
def function_skeleton_hash(block: ParsedBlock, entry: FunctionEntry) -> str | None:
    sig = extract_signature(entry.node, block.source_bytes, block.spec)
    stmts = sig.body_stmts
    wrapped = len(stmts) == 1 and stmts[0].type in STATEMENT_WRAPPERS
    if (len(stmts[0].named_children) if wrapped else len(stmts)) < MIN_STATEMENTS:
        return None
    skeleton = normalize_leaf_skeleton(entry.node, block.source_bytes, block.spec, sig=sig)
    if not skeleton:
        return None
    return hashlib.sha256(repr(skeleton).encode("utf-8")).hexdigest()


# [L1] Count Substantive Body Lines (No Blanks, Comments, Braces, Docstring)
def count_leaf_body_lines(fn_node: TreeSitterNode, block: ParsedBlock) -> int:
    stmts = _body_statements(fn_node, block.spec)
    if not stmts:
        return 0
    first_line = stmts[0].start_point[0] + 1
    last_line = stmts[-1].end_point[0] + 1
    return sum(
        1
        for line_no in range(first_line, last_line + 1)
        if 1 <= line_no <= len(block.raw_lines)
        and (trimmed := block.raw_lines[line_no - 1].strip())
        and line_no not in block.comment_lines
        and trimmed not in BRACE_ONLY
    )


# [L1] Async Flag, Parameter Shapes, (Target, Default) Pairs, And Docstring-Free Body Statements
def extract_signature(
    fn_node: TreeSitterNode, source_bytes: bytes, spec: LanguageSpec
) -> Signature:
    shape: list[str] = []
    ops: list[tuple[TreeSitterNode, TreeSitterNode | None]] = []
    for param, external_default in _raw_params(fn_node, spec):
        if param.type in SEPARATOR_SHAPES:
            shape.append(SEPARATOR_SHAPES[param.type])
            continue
        tag = _shape_tag(param, source_bytes)
        default = (
            external_default
            or param.child_by_field_name("value")
            or param.child_by_field_name("right")
        )
        targets = _param_targets(param, spec)
        shape.extend([tag] * len(targets))
        ops.extend((target, default) for target in targets)
    body = fn_node.child_by_field_name("body")
    stmts = _strip_docstring(_non_comment_children(body, spec), spec)
    return Signature(_is_async(fn_node), tuple(shape), tuple(ops), tuple(stmts))


# [L1] Swift Method Whose Signature A Conformance Imposes (Not An Override Or A Contract Form)
def _is_swift_requirement(block: ParsedBlock, entry: FunctionEntry) -> bool:
    if block.spec.name != "swift":
        return False
    if is_contract_imposed(block, entry.node) or _is_swift_override(block, entry):
        return False
    return imposition_of(block, entry.node) is Imposition.IMPOSED


# [L2] Whether A Swift Method Carries The `override` Modifier (Signature Set By A Superclass)
def _is_swift_override(block: ParsedBlock, entry: FunctionEntry) -> bool:
    return any(
        kid.type == "member_modifier" and node_text(block.source_bytes, kid) == "override"
        for kid in _swift_modifier_kids(entry.node)
    )


# [L3] Children Of Every Swift `modifiers` Node Of A Member, In Source Order
def _swift_modifier_kids(fn_node: TreeSitterNode) -> list[TreeSitterNode]:
    kids: list[TreeSitterNode] = []
    for modifiers in fn_node.named_children:
        if modifiers.type == "modifiers":
            kids.extend(modifiers.named_children)
    return kids


# [L2] Statement Nodes Of A Function Body Without Comments Or Python Docstring
def _body_statements(fn_node: TreeSitterNode, spec: LanguageSpec) -> list[TreeSitterNode]:
    body = fn_node.child_by_field_name("body")
    stmts = _non_comment_children(body, spec)
    if len(stmts) == 1 and stmts[0].type in STATEMENT_WRAPPERS:
        stmts = _non_comment_children(stmts[0], spec)
    return _strip_docstring(stmts, spec)


# [L2] Parameter Nodes (With Swift External Defaults) In Declaration Order
def _raw_params(
    fn_node: TreeSitterNode, spec: LanguageSpec
) -> list[tuple[TreeSitterNode, TreeSitterNode | None]]:
    if spec.name == "swift":
        return _swift_params(fn_node)
    single = fn_node.child_by_field_name("parameter")
    if single is not None:
        return [(single, None)]
    box = fn_node.child_by_field_name("parameters")
    if box is None:
        return []
    return [(child, None) for child in box.children if child.type in spec.param_nodes]


# [L2] Variable Names Bound By One Parameter (Go Groups Several Names Per Declaration)
def _param_targets(param: TreeSitterNode, spec: LanguageSpec) -> list[TreeSitterNode]:
    names = _go_names(param) if spec.name == "go" else []
    if len(names) > 1:
        return names
    fallback = (
        param.named_children[0]
        if param.type == "typed_parameter" and param.named_children
        else param
    )
    target = (
        param.child_by_field_name("pattern")
        or param.child_by_field_name("left")
        or param.child_by_field_name("name")
        or fallback
    )
    return [target]


# [L3] Domain Members With No Out-Edge Other Than A Self-Edge And No Entry Tag
def _domain_leaves(block: ParsedBlock, domain: OrderDomain) -> list[FunctionEntry]:
    edges = member_call_edges(block, domain)
    leaves: list[FunctionEntry] = []
    for entry in domain.members:
        key: FnKey = (entry.name, entry.start_line)
        if not edges.get(key, set()) - {key} and block.declared_tags.get(key) != 0:
            leaves.append(entry)
    return leaves


# [L3] Duplicate-Leaf Violation Pointing At The First Occurrence
def _duplicate(path: str, entry: FunctionEntry, first: FnKey) -> Violation:
    message = DUPLICATE_LEAF_MESSAGE.format(
        name=entry.name, first_name=first[0], first_line=first[1]
    )
    return Violation(path, entry.start_line, "LLM-08", message, category="duplicate-leaf")


# [L3] Non-Comment Named Children Of An Optional Node
def _non_comment_children(node: TreeSitterNode | None, spec: LanguageSpec) -> list[TreeSitterNode]:
    if node is None:
        return []
    return [child for child in node.named_children if child.type not in spec.comment_nodes]


# [L3] Drop A Leading Python Docstring Statement
def _strip_docstring(stmts: list[TreeSitterNode], spec: LanguageSpec) -> list[TreeSitterNode]:
    if spec.name != "python" or not stmts:
        return stmts
    first = stmts[0]
    is_expr_doc = (
        first.type == "expression_statement"
        and len(first.named_children) == 1
        and first.named_children[0].type == "string"
    )
    return stmts[1:] if first.type == "string" or is_expr_doc else stmts


# [L3] Whether The Function Is Declared async
def _is_async(fn_node: TreeSitterNode) -> bool:
    for child in fn_node.children:
        if child.type == "async":
            return True
        if child.type != "function_modifiers":
            continue
        if any(mod.type == "async" for mod in child.children):
            return True
    return False


# [L3] Swift Parameters Paired With The default_value Child That Follows Each
def _swift_params(fn_node: TreeSitterNode) -> list[tuple[TreeSitterNode, TreeSitterNode | None]]:
    items = [
        (fn_node.field_name_for_child(idx), child)
        for idx, child in enumerate(fn_node.children)
        if child.type == "parameter" or fn_node.field_name_for_child(idx) == "default_value"
    ]
    params: list[tuple[TreeSitterNode, TreeSitterNode | None]] = []
    for pos, (_, child) in enumerate(items):
        if child.type != "parameter":
            continue
        follows = pos + 1 < len(items) and items[pos + 1][0] == "default_value"
        params.append((child, items[pos + 1][1] if follows else None))
    return params


# [L3] Splat / Rest / Self / Optional / External-Name Marker For A Parameter
def _shape_tag(param: TreeSitterNode, source_bytes: bytes) -> str:
    kinds = {child.type for child in param.children} | {param.type}
    tag = ""
    if "dictionary_splat_pattern" in kinds:
        tag = "**"
    elif "list_splat_pattern" in kinds:
        tag = "*"
    elif kinds & {"rest_pattern", "variadic_parameter_declaration", "..."}:
        tag = "..."
    elif param.type == "self_parameter":
        tag = "self"
    elif param.type == "optional_parameter":
        tag = "?"
    external = param.child_by_field_name("external_name")
    if external is None:
        return tag
    name = source_bytes[external.start_byte : external.end_byte].decode("utf-8", errors="replace")
    return f"{name}:{tag}"


# [L3] Name Children Of A Go Parameter Declaration
def _go_names(param: TreeSitterNode) -> list[TreeSitterNode]:
    return [
        child
        for idx, child in enumerate(param.children)
        if param.field_name_for_child(idx) == "name"
    ]


BLOCK_RULES: tuple[PlainBlockRule, ...] = (
    PlainBlockRule(RuleSpec("LLM-08", "duplicate-leaf"), check_duplicate_leaves),
)
