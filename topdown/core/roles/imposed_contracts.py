"""Role IMPOSED_SIGNATURE, contract forms: a framework, linker, ABI or same-file base fixes it.

Each predicate reads one grammar's declaration form; CONTRACT_CHECKS dispatches per language. The
spellings a predicate matches (framework prefixes, the linkname directive, ABI keywords, stub
exception names) are data in `contract_forms.py`. A function matching one of these forms is not the
author's signature to change, so CANON-03/arity and CANON-03/escape-bag exempt it.

Rust `extern "C"` and `#[no_mangle]` functions have the C ABI, so their signatures are fixed too.
Same-file base classes are resolved in this file only (Python, TypeScript, TSX, JavaScript): a base
class imported from another module is not seen, so its overrides stay checked (a known gap, the
same as a supertype declared in another file).
"""

from __future__ import annotations

import functools
from collections.abc import Callable
from typing import Protocol, cast

from topdown.core.ir.nodes import node_text
from topdown.core.ir.symbols import extract_node_name
from topdown.core.models import ParsedBlock
from topdown.core.roles import contract_forms
from topdown.core.roles.contract_forms import (
    GO_LINKNAME_DIRECTIVE,
    PYTHON_STUB_EXCEPTIONS,
    RUST_ATTRIBUTE_ITEM,
    RUST_C_ABI_SPELLINGS,
    RUST_EXTERN_KEYWORD,
    RUST_EXTERN_MODIFIER,
    RUST_FUNCTION_MODIFIERS,
    RUST_NO_MANGLE_ATTRIBUTES,
    SWIFT_FRAMEWORK_PREFIXES,
    SWIFT_INTERFACE_BUILDER_ATTRIBUTES,
    SWIFT_OBJC_ATTRIBUTE,
    ZIG_CALLING_CONVENTION_NODE,
    ZIG_EXPORT_KEYWORD,
    BaseClassForm,
)
from topdown.core.roles.parameters import parameter_nodes
from topdown.core.ts_node import TreeSitterNode

SWIFT_CLASS = "class_declaration"
Check = Callable[[ParsedBlock, TreeSitterNode], bool]


class _SiblingNode(TreeSitterNode, Protocol):
    """Node protocol extension exposing the previous named sibling (Go comment runs)."""

    @property
    def prev_named_sibling(self) -> _SiblingNode | None: ...


# [L0] Whether A Function Is Imposed By A Contract Form Of Its Language
def is_contract_imposed(block: ParsedBlock, fn_node: TreeSitterNode) -> bool:
    return any(check(block, fn_node) for check in CONTRACT_CHECKS.get(block.spec.name, ()))


# [L0] Whether A Function Only Looks Imposed: The Evidence Is A Guess, So Its Findings Are Demoted
def is_contract_unresolved(block: ParsedBlock, fn_node: TreeSitterNode) -> bool:
    return any(check(block, fn_node) for check in UNRESOLVED_CHECKS.get(block.spec.name, ()))


# [L1] Swift Method Carrying `@objc`: Its Signature Is The Objective-C Runtime's
def _is_objc_method(block: ParsedBlock, fn_node: TreeSitterNode) -> bool:
    return _has_swift_attribute(block, fn_node, frozenset({SWIFT_OBJC_ATTRIBUTE}))


# [L1] Swift Method Carrying `@IBAction` Or `@IBSegueAction`: Interface Builder Fixes Its Signature
def _is_interface_builder_action(block: ParsedBlock, fn_node: TreeSitterNode) -> bool:
    return _has_swift_attribute(block, fn_node, SWIFT_INTERFACE_BUILDER_ATTRIBUTES)


# [L2] Whether A Swift Method Lists One Of The Named Attributes Among Its Modifiers
def _has_swift_attribute(
    block: ParsedBlock, fn_node: TreeSitterNode, names: frozenset[str]
) -> bool:
    return any(
        _attribute_in_modifiers(block, kid, names)
        for kid in fn_node.named_children
        if kid.type == "modifiers"
    )


# [L3] Whether A Swift modifiers Node Carries One Of The Named Attributes (`@objc(name:)` is objc)
def _attribute_in_modifiers(
    block: ParsedBlock, modifiers: TreeSitterNode, names: frozenset[str]
) -> bool:
    for attr in modifiers.named_children:
        if attr.type != "attribute":
            continue
        attr_name = node_text(block.source_bytes, attr).lstrip("@").split("(", 1)[0].strip()
        if attr_name in names:
            return True
    return False


# [L0] Method Of A Swift Class Whose Inheritance Names An Apple Framework Type, Directly Or Through
# An Extension Of That Class Declared In This File
def _is_framework_subclass_method(block: ParsedBlock, fn_node: TreeSitterNode) -> bool:
    container = nearest_ancestor(fn_node, frozenset({SWIFT_CLASS}))
    if container is None:
        return False
    if _declaration_kind(container) == "extension":
        return _extends_framework_class(block, container)
    return _declaration_kind(container) == "class" and _has_framework_inheritance(block, container)


# [L1] Whether An Extension Names A Same-File Class Whose Inheritance Names A Framework Type
def _extends_framework_class(block: ParsedBlock, extension: TreeSitterNode) -> bool:
    extended = next((kid for kid in extension.named_children if kid.type == "user_type"), None)
    if extended is None:
        return False
    name = node_text(block.source_bytes, extended).rsplit(".", 1)[-1].strip()
    classes = declarations_by_name(block.root_node, block.source_bytes, frozenset({SWIFT_CLASS}))
    return any(
        _declaration_kind(decl) == "class" and _has_framework_inheritance(block, decl)
        for decl in classes.get(name, ())
    )


# [L2] Whether A Class Declaration's Inheritance Names An Apple Framework Type
def _has_framework_inheritance(block: ParsedBlock, container: TreeSitterNode) -> bool:
    return any(
        _names_framework_type(block, spec)
        for spec in container.named_children
        if spec.type == "inheritance_specifier"
    )


# [L2] Closest Ancestor Whose Type Is In The Given Set (Impl, Class, Extension Bodies Included)
def nearest_ancestor(node: TreeSitterNode, node_types: frozenset[str]) -> TreeSitterNode | None:
    current = node.parent
    while current is not None and current.type not in node_types:
        current = current.parent
    return current


# [L3] Declaration Keyword Of A Swift Class-Like Node (`class`, `struct`, `extension`)
def _declaration_kind(container: TreeSitterNode) -> str | None:
    kind = container.child_by_field_name("declaration_kind")
    return None if kind is None else kind.type


# [L3] Whether An Inheritance Specifier's Last Path Component Is A Framework-Prefixed Type Name
def _names_framework_type(block: ParsedBlock, spec: TreeSitterNode) -> bool:
    name = node_text(block.source_bytes, spec).rsplit(".", 1)[-1].strip()
    return any(
        name.startswith(prefix) and name[len(prefix) : len(prefix) + 1].isupper()
        for prefix in SWIFT_FRAMEWORK_PREFIXES
    )


# [L1] Go Function Preceded By A `//go:linkname` Directive In Its Contiguous Comment Run
def _is_linknamed(block: ParsedBlock, fn_node: TreeSitterNode) -> bool:
    sibling = cast(_SiblingNode, fn_node).prev_named_sibling
    while sibling is not None and sibling.type == "comment":
        if node_text(block.source_bytes, sibling).startswith(GO_LINKNAME_DIRECTIVE):
            return True
        sibling = sibling.prev_named_sibling
    return False


# [L1] Zig `export` Function (A C-ABI Symbol) Or One With An Explicit `callconv(...)` Clause
def _is_abi_function(block: ParsedBlock, fn_node: TreeSitterNode) -> bool:
    return any(
        kid.type in {ZIG_EXPORT_KEYWORD, ZIG_CALLING_CONVENTION_NODE} for kid in fn_node.children
    )


# [L1] Rust Function With A C ABI: an `extern` modifier with no ABI string or `"C"`, or a
# `#[no_mangle]` attribute above it. Either fixes the symbol that C callers bind to.
def _is_c_abi_rust_function(block: ParsedBlock, fn_node: TreeSitterNode) -> bool:
    return _has_c_extern_modifier(block, fn_node) or _has_no_mangle_attribute(block, fn_node)


# [L2] Whether A Rust Function's Modifiers Include An `extern` With The C ABI (Bare Or `"C"`)
def _has_c_extern_modifier(block: ParsedBlock, fn_node: TreeSitterNode) -> bool:
    for modifiers in fn_node.named_children:
        if modifiers.type == RUST_FUNCTION_MODIFIERS and _has_c_extern(block, modifiers):
            return True
    return False


# [L3] Whether One Rust modifiers Node Holds An `extern` With The C ABI (bare, or `"C"`)
def _has_c_extern(block: ParsedBlock, modifiers: TreeSitterNode) -> bool:
    for modifier in modifiers.named_children:
        if modifier.type != RUST_EXTERN_MODIFIER:
            continue
        # The ABI spelling after `extern`: "" for a bare `extern`, `"C"` when quoted.
        abi = node_text(block.source_bytes, modifier).removeprefix(RUST_EXTERN_KEYWORD).strip()
        if abi in RUST_C_ABI_SPELLINGS:
            return True
    return False


# [L2] Whether A Rust Function Has `#[no_mangle]` Above It, Past Other Attributes And Comments
def _has_no_mangle_attribute(block: ParsedBlock, fn_node: TreeSitterNode) -> bool:
    sibling = cast(_SiblingNode, fn_node).prev_named_sibling
    while sibling is not None and (
        sibling.type == RUST_ATTRIBUTE_ITEM or sibling.type in block.spec.comment_nodes
    ):
        if "".join(node_text(block.source_bytes, sibling).split()) in RUST_NO_MANGLE_ATTRIBUTES:
            return True
        sibling = sibling.prev_named_sibling
    return False


# [L0] Method Overriding A Same-File Base Method Without Widening Its Parameter List (P4), in
# Python, TypeScript, TSX and JavaScript. A constructor is never an override (`never_overrides`).
def _overrides_same_file_base(block: ParsedBlock, fn_node: TreeSitterNode) -> bool:
    form = contract_forms.BASE_CLASS_FORMS.get(block.spec.name)
    owner = _method_owner(block, fn_node)
    if form is None or owner is None:
        return False
    name = extract_node_name(fn_node, block.source_bytes)
    if name in form.never_overrides:
        return False
    base_counts = _inherited_param_counts(block, form, _base_names(block, form, owner), name)
    own = len(parameter_nodes(fn_node))
    return any(own <= count for count in base_counts)


# [L1] Parameter Counts Of Every Same-Named Method On A Same-File Base Or Any Base Behind Them
def _inherited_param_counts(
    block: ParsedBlock, form: BaseClassForm, pending: list[str], name: str | None
) -> list[int]:
    classes = declarations_by_name(block.root_node, block.source_bytes, form.class_types)
    counts: list[int] = []
    seen: set[str] = set()
    while pending:
        base = pending.pop()
        if base in seen:
            continue
        seen.add(base)
        for decl in classes.get(base, ()):
            counts.extend(
                len(parameter_nodes(method))
                for method in _methods_of(form, decl)
                if extract_node_name(method, block.source_bytes) == name
            )
            pending.extend(_base_names(block, form, decl))
    return counts


# [L1] Python Abstract Method: Its Body Is Only `raise NotImplementedError` (Docstring Allowed)
def _is_abstract_stub(block: ParsedBlock, fn_node: TreeSitterNode) -> bool:
    if _method_owner(block, fn_node) is None:
        return False
    statements = _body_statements(block, fn_node)
    if len(statements) != 1 or statements[0].type != "raise_statement":
        return False
    return _raised_name(block, statements[0]) in PYTHON_STUB_EXCEPTIONS


# [L2] The Class A Method Is Defined In (A Wrapper Such As A Decorator Is Skipped); None For A Free
# Function, Or For A Grammar Without A Same-File Base Form
def _method_owner(block: ParsedBlock, fn_node: TreeSitterNode) -> TreeSitterNode | None:
    form = contract_forms.BASE_CLASS_FORMS.get(block.spec.name)
    holder = fn_node.parent
    if form is None or holder is None:
        return None
    if holder.type in form.wrapper_types:
        holder = holder.parent
    if holder is None or holder.type not in form.body_types or holder.parent is None:
        return None
    return holder.parent if holder.parent.type in form.class_types else None


# [L2] Bare Identifier Base Names Of A Class (`Base` yes; `mod.Base`, type arguments, keywords no)
def _base_names(block: ParsedBlock, form: BaseClassForm, class_node: TreeSitterNode) -> list[str]:
    names: list[str] = []
    for heritage in class_node.named_children:
        if heritage.type in form.heritage_types:
            names.extend(
                node_text(block.source_bytes, part)
                for part in _heritage_parts(heritage, form)
                if part.type == "identifier"
            )
    return names


# [L3] The Parts Of One Heritage Node That Name Bases: its own children, or the children of its
# clauses when the grammar wraps them (TypeScript `extends_clause`, which leaves `implements` out)
def _heritage_parts(heritage: TreeSitterNode, form: BaseClassForm) -> list[TreeSitterNode]:
    if not form.base_clause_types:
        return list(heritage.named_children)
    parts: list[TreeSitterNode] = []
    for clause in heritage.named_children:
        if clause.type in form.base_clause_types:
            parts.extend(clause.named_children)
    return parts


# [L2] Methods Defined Directly In A Class Body (Wrapped Members Such As Decorated Ones Included)
def _methods_of(form: BaseClassForm, class_node: TreeSitterNode) -> list[TreeSitterNode]:
    body = class_node.child_by_field_name("body")
    if body is None:
        return []
    functions = [_definition_of(member, form) for member in body.named_children]
    return [fn for fn in functions if fn is not None and fn.type in form.method_types]


# [L3] The Definition A Class-Body Statement Wraps (A Wrapper Such As A Decorator Is Unwrapped)
def _definition_of(member: TreeSitterNode, form: BaseClassForm) -> TreeSitterNode | None:
    if member.type in form.wrapper_types:
        return member.child_by_field_name("definition")
    return member


# [L2] Statements Of A Function Body Without Comments Or A Leading Docstring
def _body_statements(block: ParsedBlock, fn_node: TreeSitterNode) -> list[TreeSitterNode]:
    body = fn_node.child_by_field_name("body")
    if body is None:
        return []
    statements = [kid for kid in body.named_children if kid.type not in block.spec.comment_nodes]
    if statements and _is_docstring(statements[0]):
        return statements[1:]
    return statements


# [L3] A Docstring Statement: An Expression Statement That Holds Only A String Literal
def _is_docstring(stmt: TreeSitterNode) -> bool:
    return (
        stmt.type == "expression_statement"
        and len(stmt.named_children) == 1
        and stmt.named_children[0].type == "string"
    )


# [L3] Name A `raise` Statement Raises (`raise X` and `raise X(...)` both give X)
def _raised_name(block: ParsedBlock, raise_node: TreeSitterNode) -> str | None:
    raised = next(iter(raise_node.named_children), None)
    if raised is not None and raised.type == "call":
        raised = raised.child_by_field_name("function")
    if raised is None or raised.type != "identifier":
        return None
    return node_text(block.source_bytes, raised)


# One file's index is built once per declaration-type set: the rules ask for each member in turn,
# and a Swift file asks for two sets (classes and protocols) in turn. Holding the last two root
# nodes keeps only the current file's tree alive; a new file parses to a new root.
@functools.lru_cache(maxsize=2)
# [L2] Declarations Of The Given Node Types In One File Keyed By Name (Same-Named Ones Are All Kept)
def declarations_by_name(
    root_node: TreeSitterNode, source_bytes: bytes, declaration_types: frozenset[str]
) -> dict[str, tuple[TreeSitterNode, ...]]:
    found: dict[str, list[TreeSitterNode]] = {}
    pending = [root_node]
    while pending:
        node = pending.pop()
        pending.extend(node.named_children)
        name = node.child_by_field_name("name") if node.type in declaration_types else None
        if name is not None:
            found.setdefault(node_text(source_bytes, name), []).append(node)
    return {key: tuple(nodes) for key, nodes in found.items()}


# Per-language contract forms (data, not logic): the predicates each grammar's functions face.
CONTRACT_CHECKS: dict[str, tuple[Check, ...]] = {
    "swift": (_is_objc_method, _is_interface_builder_action),
    "go": (_is_linknamed,),
    "zig": (_is_abi_function,),
    "rust": (_is_c_abi_rust_function,),
    "python": (_overrides_same_file_base, _is_abstract_stub),
    "typescript": (_overrides_same_file_base,),
    "tsx": (_overrides_same_file_base,),
    "javascript": (_overrides_same_file_base,),
}


# Contract forms that are only a naming guess (a framework prefix cannot prove the supertype).
UNRESOLVED_CHECKS: dict[str, tuple[Check, ...]] = {
    "swift": (_is_framework_subclass_method,),
}
