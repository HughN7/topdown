"""CANON-01/order: one direction per project (order = "callers-first" default, or
"callees-first") within each ordering domain.

A domain is the free functions of a file, or one type's members: a Python/TS/JS class body, a
Swift type plus its same-file extensions, or every inherent Rust `impl` block of one type.
Trait/protocol-impl blocks, lifecycle heads (`lifecycle_names`, and Rust `-> Self` associated
functions with no receiver), test items (their members are left out of the domain, so a real test
container such as an XCTestCase class, a `@Suite` type or a `#[cfg(test)]` mod is exempt whole),
every method domain of a test-path file, same-name overloads (one unit, so a call from one
overload to another is not an order edge), and edges inside a call cycle are exempt, and edges
between domains are not enforced (spec 7.0.4). Reads of Swift computed properties and tiny
zero-argument accessors create no edge (R4, member_exemptions.py). Top-level executable
statements create no edges.
"""

from __future__ import annotations

from typing import NamedTuple

from topdown.core.config import TopdownConfig
from topdown.core.config_order import OrderDirection
from topdown.core.ir.zig_nodes import zig_container_name
from topdown.core.lang_adapters import adapter_for
from topdown.core.models import CallGraph, FnKey, FunctionEntry, ParsedBlock, Violation
from topdown.core.rules.canon01_prototypes import missing_prototype_violations
from topdown.core.rules.member_exemptions import is_property_read_exempt
from topdown.core.testing_scope import is_test_item, is_test_path
from topdown.core.ts_node import TreeSitterNode

FREE_DOMAIN = "<module>"
SELF_RECEIVERS = frozenset({b"self", b"cls", b"this", b"Self"})
CALL_TYPES = frozenset({"call", "call_expression"})
RECEIVER_MEMBER_FIELDS = (
    ("object", "attribute"),
    ("object", "property"),
    ("value", "field"),
    ("path", "name"),
    ("target", "suffix"),
    ("object", "member"),
)
OWNER_TYPES = frozenset(
    {
        "class_definition",
        "class_declaration",
        "abstract_class_declaration",
        "class",
        "impl_item",
        "trait_item",
        "mod_item",
        "protocol_declaration",
        "struct_declaration",
        "enum_declaration",
        "union_declaration",
        "opaque_declaration",
    }
)
EXEMPT_OWNER_TYPES = frozenset({"trait_item", "mod_item", "protocol_declaration"})
SWIFT_NON_READ_PARENTS = frozenset(
    {
        "value_argument_label",
        "navigation_suffix",
        "pattern",
        "function_declaration",
        "property_declaration",
        "parameter",
    }
)


SWIFT_OPERATOR_EXPRESSIONS = frozenset(
    {
        "additive_expression",
        "multiplicative_expression",
        "infix_expression",
        "nil_coalescing_expression",
        "comparison_expression",
        "equality_expression",
        "conjunction_expression",
        "disjunction_expression",
        "range_expression",
    }
)


class OrderDomain(NamedTuple):
    """One ordering domain: a name and its members in file order."""

    name: str
    members: tuple[FunctionEntry, ...]


class OrderTally(NamedTuple):
    """Order edges whose callee starts after its caller, and those whose callee starts before."""

    callee_below: int
    callee_above: int


class OrderFrame(NamedTuple):
    """One ordering domain's member start lines, and the project's order direction."""

    lines: dict[FnKey, int]
    direction: OrderDirection


ORDER_MESSAGES: dict[OrderDirection, str] = {
    "callers-first": (
        "'{name}' calls '{callee}' defined above it (line {line}) "
        "-> move '{callee}' below '{name}' for top-down order."
    ),
    "callees-first": (
        "'{name}' calls '{callee}' defined below it (line {line}) "
        "-> move '{callee}' above '{name}' for callees-first order."
    ),
}


# [L0] CANON-01/order violations across every domain, in the project's order direction
def order_violations(block: ParsedBlock, config: TopdownConfig) -> list[Violation]:
    found: list[Violation] = []
    test_file = is_test_path(block.file_path, config)
    for domain in order_domains(block):
        if test_file and domain.name != FREE_DOMAIN:
            continue
        edges = _drop_cycle_edges(
            drop_property_reads(member_call_edges(block, domain), block, domain)
        )
        lines = {(entry.name, entry.start_line): entry.start_line for entry in domain.members}
        frame = OrderFrame(lines, config.order)
        for entry in domain.members:
            found.extend(_late_callees(block, entry, edges, frame))
            found.extend(
                missing_prototype_violations(block, entry, edges, frame.lines)
                if frame.direction == "callers-first"
                else []
            )
    return found


# [L0] Count Every Edge Order Would Judge, By Which Side Of Its Caller The Callee Starts
def order_edge_tally(block: ParsedBlock, config: TopdownConfig) -> OrderTally:
    if is_test_path(block.file_path, config):
        return OrderTally(0, 0)
    below = above = 0
    for domain in order_domains(block):
        edges = _drop_cycle_edges(
            drop_property_reads(member_call_edges(block, domain), block, domain)
        )
        part = _domain_tally(domain, edges)
        below += part.callee_below
        above += part.callee_above
    return OrderTally(below, above)


# [L2] One Domain's Judged Edges Split By Callee Position; Same-Name (Overload) Edges Skipped
def _domain_tally(domain: OrderDomain, edges: CallGraph) -> OrderTally:
    below = total = 0
    for entry in domain.members:
        callees = edges.get((entry.name, entry.start_line), set())
        other = [callee for callee in callees if callee[0] != entry.name]
        below += sum(1 for callee in other if callee[1] > entry.start_line)
        total += len(other)
    return OrderTally(below, total - below)


# [L1] Every Ordering Domain In A Block: Free Functions First, Then One Per Type
def order_domains(block: ParsedBlock) -> tuple[OrderDomain, ...]:
    free = OrderDomain(FREE_DOMAIN, tuple(block.top_functions))
    grouped: dict[tuple[str, int], list[FunctionEntry]] = {}
    for entry in block.member_functions:
        key = _domain_key(block, entry)
        if key is not None and not is_test_item(block, entry):
            grouped.setdefault(key, []).append(entry)
    typed = [OrderDomain(key[0], tuple(members)) for key, members in grouped.items()]
    return (free, *typed)


# [L1] Edges From Each Member Body To Other Members Of The Same Domain
def member_call_edges(block: ParsedBlock, domain: OrderDomain) -> CallGraph:
    if domain.name == FREE_DOMAIN:
        return block.call_graph
    keys_by_name: dict[str, list[FnKey]] = {}
    for member in domain.members:
        keys_by_name.setdefault(member.name, []).append((member.name, member.start_line))
    computed = {member.name for member in domain.members if member.node.type == "computed_property"}
    edges: CallGraph = {}
    for member in domain.members:
        called, read = _reference_names(member.node, block.spec.name)
        own: FnKey = (member.name, member.start_line)
        resolved: set[FnKey] = set()
        for name in called | (read & computed):
            resolved.update(key for key in keys_by_name.get(name, ()) if key != own)
        edges[own] = resolved
    return edges


# [L1] Drop Edges To R4-Exempt Members (Property Reads, Tiny Accessors) From A Type Domain
def drop_property_reads(edges: CallGraph, block: ParsedBlock, domain: OrderDomain) -> CallGraph:
    if domain.name == FREE_DOMAIN:
        return edges
    exempt = {
        (member.name, member.start_line)
        for member in domain.members
        if is_property_read_exempt(block, member)
    }
    return {caller: callees - exempt for caller, callees in edges.items()}


# [L2] Domain Key (Type Name, Identity) Of A Member, Or None When Its Order Is Exempt
def _domain_key(block: ParsedBlock, entry: FunctionEntry) -> tuple[str, int] | None:
    adapter = adapter_for(block.spec.name)
    if entry.name in adapter.lifecycle_names or _is_rust_constructor(block, entry):
        return None
    owner = _owner_node(entry.node)
    if owner is None or _owner_is_exempt(owner):
        return None
    name = _owner_name(block.source_bytes, owner)
    if name is None:
        return None
    if block.spec.name in {"rust", "swift"}:
        return (name, 0)
    return (name, owner.start_byte)


# [L3] Rust Associated Function Returning `Self` With No Receiver (A Constructor Head)
def _is_rust_constructor(block: ParsedBlock, entry: FunctionEntry) -> bool:
    if block.spec.name != "rust":
        return False
    return_type = entry.node.child_by_field_name("return_type")
    parameters = entry.node.child_by_field_name("parameters")
    if return_type is None or parameters is None or return_type.text != b"Self":
        return False
    for child in parameters.named_children:
        pattern = child.child_by_field_name("pattern")
        if child.type == "self_parameter" or (pattern is not None and pattern.type == "self"):
            return False
    return True


# [L1] Drop Edges Inside A Call Cycle: Recursion And Mutual Recursion Create No Order Findings
def _drop_cycle_edges(edges: CallGraph) -> CallGraph:
    reach = {key: _reachable(key, edges) for key in edges}
    kept: CallGraph = {}
    for caller, callees in edges.items():
        kept[caller] = {callee for callee in callees if caller not in reach.get(callee, set())}
    return kept


# [L2] Every Key Reachable From A Start Key Over One Or More Call Edges
def _reachable(start: FnKey, edges: CallGraph) -> set[FnKey]:
    seen: set[FnKey] = set()
    frontier = [start]
    while frontier:
        fresh = edges.get(frontier.pop(), set()) - seen
        seen |= fresh
        frontier.extend(fresh)
    return seen


# [L2] Names A Member Body Calls, And Names It Reads (Swift Computed-Property Candidates)
def _reference_names(node: TreeSitterNode, language: str) -> tuple[set[str], set[str]]:
    called: set[str] = set()
    read: set[str] = set()
    stack = [node]
    while stack:
        current = stack.pop()
        stack.extend(current.named_children)
        callee = _callee_node(current, language)
        if callee is not None:
            called.update(
                filter(None, [_callee_member_name(callee), _zig_bare_callee(callee, language)])
            )
        if language == "swift":
            read.update(filter(None, [_bare_read_name(current), _self_suffix_name(current)]))
    return called, read


# [L2] One Function's Callees On The Wrong Side For The Order Direction; Overloads Are One Unit
def _late_callees(
    block: ParsedBlock, entry: FunctionEntry, edges: CallGraph, frame: OrderFrame
) -> list[Violation]:
    key: FnKey = (entry.name, entry.start_line)
    return [
        _order_violation(block.file_path, entry.name, entry.start_line, callee=callee, frame=frame)
        for callee in sorted(edges.get(key, set()))
        if callee != key and callee[0] != entry.name and _is_late(frame, callee, entry.start_line)
    ]


# [L3] Whether A Callee Is Above Its Caller (Callers-First) Or Below It (Callees-First)
def _is_late(frame: OrderFrame, callee: FnKey, caller_line: int) -> bool:
    if frame.direction == "callers-first":
        return frame.lines[callee] < caller_line
    return frame.lines[callee] > caller_line


# [L3] Nearest Enclosing Type-Like Node Of A Member
def _owner_node(node: TreeSitterNode) -> TreeSitterNode | None:
    current = node.parent
    while current is not None and current.type not in OWNER_TYPES:
        current = current.parent
    return current


# [L3] Owners Whose Member Order Is Exempt: Trait/Protocol Impls, Trait Defs, Inline Modules
def _owner_is_exempt(owner: TreeSitterNode) -> bool:
    if owner.type in EXEMPT_OWNER_TYPES:
        return True
    if owner.type == "impl_item":
        return owner.child_by_field_name("trait") is not None
    kind = owner.child_by_field_name("declaration_kind")
    if owner.type == "class_declaration" and kind is not None and kind.type == "extension":
        return any(child.type == "inheritance_specifier" for child in owner.named_children)
    return False


# [L3] Type Name Of An Owner Node, Generics Stripped (None When Anonymous)
def _owner_name(source_bytes: bytes, owner: TreeSitterNode) -> str | None:
    name_node = owner.child_by_field_name("type" if owner.type == "impl_item" else "name")
    if name_node is None and owner.type.endswith("_declaration"):
        name_node = zig_container_name(owner)
    if name_node is None:
        return None
    text = source_bytes[name_node.start_byte : name_node.end_byte].decode("utf-8", "replace")
    return text.split("<", 1)[0].strip()


# [L3] Message For A Callee On The Wrong Side Of Its Caller In The Project's Order Direction
def _order_violation(
    path: str, name: str, line: int, *, callee: FnKey, frame: OrderFrame
) -> Violation:
    message = ORDER_MESSAGES[frame.direction].format(
        name=name, callee=callee[0], line=frame.lines[callee]
    )
    return Violation(path, line, "CANON-01", message, "order")


# [L3] Callee Node Of A Call Node (Swift: First Named Child, Descending Operators), Else None
def _callee_node(node: TreeSitterNode, language: str) -> TreeSitterNode | None:
    if node.type not in CALL_TYPES:
        return None
    if language == "swift":
        callee = node.named_children[0] if node.named_children else None
        while callee is not None and callee.type in SWIFT_OPERATOR_EXPRESSIONS:
            # swift grammar: `a + f(x)` is a call of `a + f`; the last operand is the callee
            callee = callee.named_children[-1] if callee.named_children else None
        return callee
    return node.child_by_field_name("function")


# [L3] Own-Type Member Name A Callee Expression Names (Bare Swift Identifier, Or On A Self Receiver)
def _callee_member_name(callee: TreeSitterNode) -> str | None:
    if callee.type == "simple_identifier":
        return (callee.text or b"").decode("utf-8", "replace")
    for receiver_field, member_field in RECEIVER_MEMBER_FIELDS:
        receiver = callee.child_by_field_name(receiver_field)
        member = callee.child_by_field_name(member_field)
        if receiver is not None and member is not None and receiver.text in SELF_RECEIVERS:
            inner = member.child_by_field_name("suffix") or member
            return (inner.text or b"").decode("utf-8", "replace")
    return None


# [L3] Zig Bare Call (`helper()`): A Sibling Declaration Of The Enclosing Container
def _zig_bare_callee(callee: TreeSitterNode, language: str) -> str | None:
    if language != "zig" or callee.type != "identifier":
        return None
    return (callee.text or b"").decode("utf-8", "replace")


# [L3] Text Of A Swift Identifier Used As A Bare Value Read (Not Label, Suffix, Pattern Or Decl)
def _bare_read_name(node: TreeSitterNode) -> str | None:
    if node.type != "simple_identifier" or node.parent is None:
        return None
    if node.parent.type in SWIFT_NON_READ_PARENTS:
        return None
    return (node.text or b"").decode("utf-8", "replace")


# [L3] Name After `self.` In A Swift navigation_expression, Else None
def _self_suffix_name(node: TreeSitterNode) -> str | None:
    target = node.child_by_field_name("target")
    suffix = node.child_by_field_name("suffix")
    if node.type != "navigation_expression" or target is None or suffix is None:
        return None
    inner = suffix.child_by_field_name("suffix") or suffix
    return (inner.text or b"").decode("utf-8", "replace") if target.text in SELF_RECEIVERS else None
