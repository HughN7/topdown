"""Role IMPOSED_SIGNATURE: a function whose signature something other than the author dictates.

Shared by CANON-03/arity and CANON-03/escape-bag, so both rules agree on which signatures the
author cannot change. Grammar node names appear only in the data tables and the predicates below.

A function is imposed when it carries an override modifier, when its container names a supertype
(Rust trait impl, Swift extension conformance, TypeScript `implements`), when its name is used as
a value in its own file (CALLBACK_REFERENCE, see `callbacks.py`), or when a contract form fixes it
(Swift `@objc` and framework subclasses, Go `//go:linkname`, Zig `export`/`callconv`, Python
overrides of a same-file base and `raise NotImplementedError` stubs; see `imposed_contracts.py`),
or when it is a function-table member (SIGNATURE_FAMILY: at least three functions in this file
share its parameter list, names and types alike).
A conformance imposes only the
member names its supertype declares. Matching is by name, so an overload of a declared name is also
exempt. A supertype declared in another file cannot be resolved here, so every member of that
container stays exempt; this is a known gap, not a proof of intent.

STDLIB_MANDATED_METHODS is the escape-bag counterpart: methods whose names a standard library
interface mandates (Go `As(any) bool`, TypeScript `toJSON`). Data, checked by its own predicate.
"""

from __future__ import annotations

import functools
from collections.abc import Callable
from typing import NamedTuple

from topdown.core.ir.c_declarators import c_function_parts
from topdown.core.ir.nodes import node_text
from topdown.core.ir.symbols import extract_node_name
from topdown.core.ir.zig_nodes import zig_parameters
from topdown.core.models import ParsedBlock
from topdown.core.roles.callbacks import is_callback_reference
from topdown.core.roles.imposed_contracts import is_contract_imposed, nearest_ancestor
from topdown.core.roles.lane1 import SIGNATURE_FAMILY_MIN_SIZE
from topdown.core.ts_node import TreeSitterNode

SWIFT_OVERRIDE = "override"
TS_OVERRIDE_MODIFIER = "override_modifier"
TYPESCRIPT_LANGUAGES = frozenset({"typescript", "tsx"})
TYPESCRIPT_CLASSES = frozenset({"class_declaration", "abstract_class_declaration", "class"})
SWIFT_PROTOCOL_PROPERTY = "protocol_property_declaration"


class SupertypeGrammar(NamedTuple):
    """Where one grammar declares supertypes in a file, and which body members name a member."""

    declaration_types: frozenset[str]
    member_types: frozenset[str]
    parent_references: Callable[[TreeSitterNode], list[TreeSitterNode]]


class ImposingContainer(NamedTuple):
    """Member-container node types, the supertype references each one names, and how they resolve.

    `supertypes` None means every member of the container is imposed without a name check: rustc
    rejects a trait impl item the trait does not declare, so each member is a trait member.
    """

    node_types: frozenset[str]
    references: Callable[[TreeSitterNode], list[TreeSitterNode]]
    supertypes: SupertypeGrammar | None


# [L0] Whether A Function Is Imposed: An Override, A Supertype Conformance, Or A Value Reference
def is_imposed_signature(block: ParsedBlock, fn_node: TreeSitterNode) -> bool:
    if _has_override(block, fn_node) or is_callback_reference(block, fn_node):
        return True
    if is_contract_imposed(block, fn_node) or is_signature_family(block, fn_node):
        return True
    imposing = IMPOSING_CONTAINERS.get(block.spec.name)
    if imposing is None:
        return False
    container = nearest_ancestor(fn_node, imposing.node_types)
    if container is None:
        return False
    references = imposing.references(container)
    if not references:
        return False
    if imposing.supertypes is None:
        return True
    names = _names_declared_by(block, references, imposing.supertypes)
    return names is None or _member_name(block, fn_node) in names


# [L0] Whether A Method's Name Is One A Standard Library Interface Mandates (Escape-Bag Exemption)
def is_stdlib_mandated(block: ParsedBlock, fn_node: TreeSitterNode) -> bool:
    mandated = STDLIB_MANDATED_METHODS.get(block.spec.name)
    if mandated is None or fn_node.type not in mandated.member_types:
        return False
    if mandated.container_types and nearest_ancestor(fn_node, mandated.container_types) is None:
        return False
    return extract_node_name(fn_node, block.source_bytes) in mandated.names


# [L1] Whether A Function Is A Function-Table Member (Role SIGNATURE_FAMILY): Its Parameter List Is
# Shared, Names And Types Alike, By At Least SIGNATURE_FAMILY_MIN_SIZE Functions In This File
def is_signature_family(block: ParsedBlock, fn_node: TreeSitterNode) -> bool:
    functions = tuple(entry.node for entry in (*block.top_functions, *block.member_functions))
    sizes = _family_sizes(functions, block.source_bytes)
    return sizes.get(_parameter_key(block.source_bytes, fn_node), 0) >= SIGNATURE_FAMILY_MIN_SIZE


# One file's family sizes are built once per function list: the rules ask for each function in turn.
# Holding the last tuple keeps only that file's nodes alive; a new file parses to new nodes.
@functools.lru_cache(maxsize=1)
# [L2] How Many Of One File's Functions Share Each Parameter List
def _family_sizes(
    functions: tuple[TreeSitterNode, ...], source_bytes: bytes
) -> dict[tuple[str, ...], int]:
    sizes: dict[tuple[str, ...], int] = {}
    for fn_node in functions:
        key = _parameter_key(source_bytes, fn_node)
        sizes[key] = sizes.get(key, 0) + 1
    return sizes


# [L3] A Function's Parameter List As Whitespace-Free Text, One Entry Per Parameter
def _parameter_key(source_bytes: bytes, fn_node: TreeSitterNode) -> tuple[str, ...]:
    container = (
        fn_node.child_by_field_name("parameters")
        or c_function_parts(fn_node)[1]
        or zig_parameters(fn_node)
    )
    if container is None:
        params = [kid for kid in fn_node.named_children if kid.type == "parameter"]
    else:
        params = [kid for kid in container.named_children if not kid.type.endswith("comment")]
    return tuple("".join(node_text(source_bytes, kid).split()) for kid in params)


# [L1] Member Carries An `override` Modifier: Swift On Its Modifiers Node, TypeScript As A Child
def _has_override(block: ParsedBlock, fn_node: TreeSitterNode) -> bool:
    if block.spec.name == "swift":
        return any(
            node_text(block.source_bytes, kid) == SWIFT_OVERRIDE
            for modifiers in fn_node.named_children
            if modifiers.type == "modifiers"
            for kid in modifiers.named_children
            if kid.type == "member_modifier"
        )
    if block.spec.name in TYPESCRIPT_LANGUAGES:
        return any(kid.type == TS_OVERRIDE_MODIFIER for kid in fn_node.named_children)
    return False


# [L2] Rust `impl Trait for T` Names A Trait; An Inherent `impl T` Does Not
def _rust_references(container: TreeSitterNode) -> list[TreeSitterNode]:
    trait = container.child_by_field_name("trait")
    return [] if trait is None else [trait]


# [L2] Swift `extension T: P` Names Its Protocols (A Type Or Extension Without Inheritance: None)
def _swift_references(container: TreeSitterNode) -> list[TreeSitterNode]:
    kind = container.child_by_field_name("declaration_kind")
    if kind is None or kind.type != "extension":
        return []
    return _inheritance_specifiers(container)


# [L2] TypeScript `class C implements I, J`: Each Type Named By A class_heritage implements_clause
def _typescript_references(container: TreeSitterNode) -> list[TreeSitterNode]:
    return [
        part
        for heritage in container.named_children
        if heritage.type == "class_heritage"
        for clause in heritage.named_children
        if clause.type == "implements_clause"
        for part in clause.named_children
    ]


# [L3] Swift Protocol Parents (`protocol P: Q`) And Extension Protocols Share One Node Type
def _inheritance_specifiers(node: TreeSitterNode) -> list[TreeSitterNode]:
    return [kid for kid in node.named_children if kid.type == "inheritance_specifier"]


# [L2] TypeScript Interface Parents (`interface I extends J, K`)
def _typescript_parents(declaration: TreeSitterNode) -> list[TreeSitterNode]:
    return [
        kid
        for clause in declaration.named_children
        if clause.type == "extends_type_clause"
        for kid in clause.named_children
    ]


# Per-grammar supertype declarations: TypeScript interfaces and Swift protocols (data, not logic).
TYPESCRIPT_SUPERTYPES = SupertypeGrammar(
    declaration_types=frozenset({"interface_declaration"}),
    member_types=frozenset({"method_signature", "property_signature"}),
    parent_references=_typescript_parents,
)
SWIFT_SUPERTYPES = SupertypeGrammar(
    declaration_types=frozenset({"protocol_declaration"}),
    member_types=frozenset(
        {"protocol_function_declaration", "init_declaration", SWIFT_PROTOCOL_PROPERTY}
    ),
    parent_references=_inheritance_specifiers,
)


# [L1] Names Of The Members The Named Supertypes Declare In This File, Following Their Parents.
# None When Any Named Supertype (Or Parent) Is Not Declared In This File, So It Cannot Be Resolved.
def _names_declared_by(
    block: ParsedBlock, references: list[TreeSitterNode], grammar: SupertypeGrammar
) -> frozenset[str] | None:
    declarations = _declarations_by_name(block, grammar.declaration_types)
    names: set[str] = set()
    seen: set[str] = set()
    pending = [_reference_name(block, ref) for ref in references]
    while pending:
        name = pending.pop()
        if name in seen:
            continue
        seen.add(name)
        found = declarations.get(name)
        if not found:
            return None
        for declaration in found:
            names.update(_declared_names(block, declaration, grammar))
            parents = grammar.parent_references(declaration)
            pending.extend(_reference_name(block, parent) for parent in parents)
    return frozenset(names)


# [L2] Every Declaration In The File Keyed By Name (TypeScript Merges Same-Named Interfaces)
def _declarations_by_name(
    block: ParsedBlock, declaration_types: frozenset[str]
) -> dict[str, tuple[TreeSitterNode, ...]]:
    return _file_declarations(block.root_node, block.source_bytes, declaration_types)


# One file's index is built once: the rules call this for every member of an imposing container.
# Holding the last root node keeps only that tree alive; a new file parses to a new root.
@functools.lru_cache(maxsize=1)
# [L3] Walk Of One File's Tree For Declarations Of The Given Types, Keyed By Their Names
def _file_declarations(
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
    return {name: tuple(nodes) for name, nodes in found.items()}


# [L2] Names Of The Member Declarations Directly In A Declaration's Body (Nested Types Not Entered)
def _declared_names(
    block: ParsedBlock, declaration: TreeSitterNode, grammar: SupertypeGrammar
) -> list[str]:
    body = declaration.child_by_field_name("body")
    if body is None:
        return []
    names = [
        _member_name(block, member)
        for member in body.named_children
        if member.type in grammar.member_types
    ]
    return [name for name in names if name is not None]


# [L3] Name A Member Declares: A Swift Protocol Property Keeps Its Identifier Inside A Pattern
def _member_name(block: ParsedBlock, member: TreeSitterNode) -> str | None:
    if member.type == SWIFT_PROTOCOL_PROPERTY:
        pattern = member.child_by_field_name("name")
        identifiers = [] if pattern is None else pattern.named_children
        identifier = next((kid for kid in identifiers if kid.type == "simple_identifier"), None)
        return None if identifier is None else node_text(block.source_bytes, identifier)
    return extract_node_name(member, block.source_bytes)


# [L2] Bare Name A Supertype Reference Spells (`ns.Store<T>` Gives Store)
def _reference_name(block: ParsedBlock, reference: TreeSitterNode) -> str:
    text = node_text(block.source_bytes, reference)
    return text.split("<", 1)[0].rsplit(".", 1)[-1].strip()


# Per-grammar member containers that impose their members' signatures (data, not logic).
IMPOSING_CONTAINERS: dict[str, ImposingContainer] = {
    "rust": ImposingContainer(frozenset({"impl_item"}), _rust_references, None),
    "swift": ImposingContainer(
        frozenset({"class_declaration"}), _swift_references, SWIFT_SUPERTYPES
    ),
    "typescript": ImposingContainer(
        TYPESCRIPT_CLASSES, _typescript_references, TYPESCRIPT_SUPERTYPES
    ),
    "tsx": ImposingContainer(TYPESCRIPT_CLASSES, _typescript_references, TYPESCRIPT_SUPERTYPES),
}


class MandatedMethods(NamedTuple):
    """Method declarations whose names a standard library interface mandates, for one grammar.

    `container_types` empty: the member declaration is itself the method (Go, TypeScript classes).
    Otherwise the member must sit inside one of these containers (Swift methods live in classes).
    """

    member_types: frozenset[str]
    container_types: frozenset[str]
    names: frozenset[str]


# Per-grammar stdlib-mandated method names (data, not logic). Escape-bag only: the signature is the
# interface's, so a parameter typed `any` there is the interface's choice, not the author's.
STDLIB_MANDATED_METHODS: dict[str, MandatedMethods] = {
    "go": MandatedMethods(
        frozenset({"method_declaration"}),
        frozenset(),
        frozenset(
            {
                "As",
                "Is",
                "Format",
                "MarshalJSON",
                "UnmarshalJSON",
                "MarshalText",
                "UnmarshalText",
                "Scan",
                "Value",
                "Error",
                "String",
            }
        ),
    ),
    "typescript": MandatedMethods(
        frozenset({"method_definition"}), frozenset(), frozenset({"toJSON"})
    ),
    "tsx": MandatedMethods(frozenset({"method_definition"}), frozenset(), frozenset({"toJSON"})),
    "swift": MandatedMethods(
        frozenset({"function_declaration"}),
        frozenset({"class_declaration"}),
        frozenset({"application"}),
    ),
}
