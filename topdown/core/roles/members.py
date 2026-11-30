"""Role data for class and impl members: UI-element builders, Swift computed properties, receivers.

Per-language spellings are data here; the predicates below read them. Every table is keyed by all
nine supported languages (tests/unit/test_roles_completeness.py), with an empty set where the
construct is absent. returns_ui_element is the one UI-element predicate in the codebase; the
single-use helper check imports it from here, and so will closure nesting (M2.9).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from types import MappingProxyType

from topdown.core.models import FunctionEntry, ParsedBlock
from topdown.core.roles.fragments import RECEIVER_NAMES, UI_ELEMENT_RETURN_TYPES
from topdown.core.roles.parameters import parameter_nodes
from topdown.core.ts_node import TreeSitterNode

_NONE: frozenset[str] = frozenset()
_RENDER = frozenset({"render"})

# Role UI_ELEMENT_MEMBER_NAMES: member names that build UI by convention, whatever they return.
UI_ELEMENT_MEMBER_NAMES: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        "python": _NONE,
        "typescript": _RENDER,
        "tsx": _RENDER,
        "javascript": _RENDER,
        "rust": _RENDER,
        "go": _NONE,
        "swift": frozenset({"body"}),
        "c": _NONE,
        "zig": _NONE,
    }
)

# Role COMPUTED_PROPERTY_NODES: function-like nodes that are a property read, not a call (Swift).
# A Swift computed property's declared type sits on its enclosing property_declaration.
COMPUTED_PROPERTY_NODES: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        "python": _NONE,
        "typescript": _NONE,
        "tsx": _NONE,
        "javascript": _NONE,
        "rust": _NONE,
        "go": _NONE,
        "swift": frozenset({"computed_property"}),
        "c": _NONE,
        "zig": _NONE,
    }
)

# Role RECEIVER_PARAMETER_NODES: parameter nodes that are the receiver itself (Rust self forms).
RECEIVER_PARAMETER_NODES: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        "python": _NONE,
        "typescript": _NONE,
        "tsx": _NONE,
        "javascript": _NONE,
        "rust": frozenset({"self_parameter"}),
        "go": _NONE,
        "swift": _NONE,
        "c": _NONE,
        "zig": _NONE,
    }
)

# Role REQUIREMENT_NODES: bodiless signatures a protocol or trait requires (judged where chosen).
REQUIREMENT_NODES: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        "python": _NONE,
        "typescript": _NONE,
        "tsx": _NONE,
        "javascript": _NONE,
        "rust": frozenset({"function_signature_item"}),
        "go": _NONE,
        "swift": frozenset({"protocol_function_declaration"}),
        "c": _NONE,
        "zig": _NONE,
    }
)

# Role REQUIREMENT_OWNERS: the body (trait or protocol) that makes a declaration a requirement.
REQUIREMENT_OWNERS: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        "python": _NONE,
        "typescript": _NONE,
        "tsx": _NONE,
        "javascript": _NONE,
        "rust": frozenset({"trait_item"}),
        "go": _NONE,
        "swift": frozenset({"protocol_declaration"}),
        "c": _NONE,
        "zig": _NONE,
    }
)

# Role PROPERTY_READ_LANGUAGES: the languages whose property reads are members of the R4 scope.
PROPERTY_READ_LANGUAGES: frozenset[str] = frozenset({"swift", "rust"})

# Role NO_VALUE_RETURN_TYPES: declared return types that hand nothing back (void functions).
NO_VALUE_RETURN_TYPES: frozenset[str] = frozenset({"", "()", "void", "Void", "None"})

# Role MUTABLE_RECEIVER: a mutable-borrow receiver (Rust `&mut self`) or Swift `mutating`.
MUTABLE_RECEIVER = re.compile(r"&\s*mut\s+self\b|\bmutating\b")


# [L0] A Member That Builds UI: A Conventional Render Name, Or A UI-Element Declared Return Type
def is_ui_element_member(block: ParsedBlock, entry: FunctionEntry) -> bool:
    names = UI_ELEMENT_MEMBER_NAMES[block.spec.name]
    return entry.name in names or returns_ui_element(block, entry)


# [L1] The One UI-Element Predicate: Whether The Declared Return Type Is A UI Element Type
def returns_ui_element(block: ParsedBlock, entry: FunctionEntry) -> bool:
    header = _declared_header(block, entry)
    if header is None:
        return False
    tail = header.rsplit(")", 1)[-1]
    return any(
        re.search(rf"[:>]\s*{re.escape(name)}(?!\w)", tail)
        for name in UI_ELEMENT_RETURN_TYPES[block.spec.name]
    )


# [L2] The Declared Header: Text From The Function Start (Or Its Property Declaration) To Its Body
def _declared_header(block: ParsedBlock, entry: FunctionEntry) -> str | None:
    if entry.node.type in COMPUTED_PROPERTY_NODES[block.spec.name]:
        parent = entry.node.parent
        if parent is None:
            return None
        return _text_between(block, parent.start_byte, entry.node.start_byte)
    body = entry.node.child_by_field_name("body")
    if body is None:
        return None
    return _text_between(block, entry.node.start_byte, body.start_byte)


# [L3] Whether The Function Is A Swift Computed Property (a property read, not a call)
def is_computed_property(block: ParsedBlock, entry: FunctionEntry) -> bool:
    return entry.node.type in COMPUTED_PROPERTY_NODES[block.spec.name]


# [L1] Whether Every Parameter Of The Function Is Its Receiver (self, cls, this, &self)
def has_only_receiver_parameters(block: ParsedBlock, fn_node: TreeSitterNode) -> bool:
    return all(_is_receiver(block, node) for node in parameter_nodes(fn_node))


# [L2] A Receiver Parameter: A Receiver Node Type, Or A Bare Receiver Name Before Any Annotation
def _is_receiver(block: ParsedBlock, node: TreeSitterNode) -> bool:
    if node.type in RECEIVER_PARAMETER_NODES[block.spec.name]:
        return True
    name = _text_between(block, node.start_byte, node.end_byte).split(":", 1)[0].strip()
    return name in RECEIVER_NAMES[block.spec.name]


# [L1] The Declared Return Type Text Of A Function (`-> T`, `: T`), Or None If Undeclared
def declared_return_type(fn_node: TreeSitterNode) -> str | None:
    for field in ("return_type", "result"):
        node = fn_node.child_by_field_name(field)
        if node is not None:
            return re.sub(r"^(->|:)\s*", "", node.text.decode("utf-8", "replace")).strip()
    return None


# [L1] Whether A Body Returns A Value By A `return` That Carries One (Nested Functions Excluded)
def has_value_return(block: ParsedBlock, fn_node: TreeSitterNode) -> bool:
    body = fn_node.child_by_field_name("body")
    if body is None:
        return False
    stack = list(body.children)
    while stack:
        current = stack.pop()
        if current.type in block.spec.function_nodes:
            continue
        if current.named_children and any(kid.type == "return" for kid in current.children):
            return True
        stack.extend(current.children)
    return False


# [L1] Whether A Function Takes Its Receiver Mutably (Rust `&mut self`, Swift `mutating`)
def has_mutable_receiver(block: ParsedBlock, fn_node: TreeSitterNode) -> bool:
    body = fn_node.child_by_field_name("body")
    end = fn_node.end_byte if body is None else body.start_byte
    return MUTABLE_RECEIVER.search(_text_between(block, fn_node.start_byte, end)) is not None


# [L1] Whether A Function Writes Into A Field Of Its Receiver (`self.n = v`, `this.a[i] += v`)
def writes_receiver(block: ParsedBlock, fn_node: TreeSitterNode) -> bool:
    names = RECEIVER_NAMES[block.spec.name]
    if not names:
        return False
    alternatives = "|".join(re.escape(name) for name in sorted(names))
    pattern = (
        rf"\b(?:{alternatives})\s*(?:\.|->)\s*(?:\w|\.|\[[^\]]*\])*\s*"
        r"(?:\?\?|<<|>>|[-+*/%&|^])?=(?![=>])"
    )
    text = _text_between(block, fn_node.start_byte, fn_node.end_byte)
    return re.search(pattern, text) is not None


# [L3] Decoded Source Text Between Two Byte Offsets Of One Block
def _text_between(block: ParsedBlock, start: int, end: int) -> str:
    return block.source_bytes[start:end].decode("utf-8", "replace")
