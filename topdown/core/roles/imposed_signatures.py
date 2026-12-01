"""Role IMPOSED_SIGNATURE: a function whose signature something other than the author dictates.

Shared by CANON-03/arity and CANON-03/escape-bag, so both rules agree on which signatures the
author cannot change. Grammar node names appear only in the data tables and the predicates below.

A function is imposed when it carries an override modifier, when its container names a supertype
(Rust trait impl, Swift extension conformance, TypeScript `implements`), or when a contract form
fixes it (Swift `@objc`, `@IBAction`, `@IBSegueAction` and framework subclasses, Go
`//go:linkname`, Zig `export`/`callconv`, Rust `extern "C"`/`#[no_mangle]`, Python, TypeScript and
JavaScript overrides of a same-file base, and Python `raise NotImplementedError` stubs; see
`imposed_contracts.py`).

A function-table member (SIGNATURE_FAMILY: at least three sibling functions of one container share
its parameter list, names and types alike, and at least one of them is a CALLBACK_REFERENCE) is
only UNRESOLVED: the reference need not point at the function being excused, so it is a guess.

A conformance imposes only the member names its supertype declares. A supertype declared in this
file matches by name (Swift by full signature: `f(a:)`, not `f(b:)`). A well-known Swift
standard-library protocol declared in no file here (`Sendable`, `Hashable`, ...) declares only the
signatures in SWIFT_STDLIB_REQUIREMENTS, matched by full name (`hash(into:)`, not `hash`), so when
every out-of-file supertype is one of those, the other members are not imposed. An enum's raw type
(`enum E: String`) is one of those with no requirements. A supertype declared in another file
cannot be resolved here (nor can a Swift superclass known only by its framework prefix): that is a
guess, so the function is UNRESOLVED, not exempt, and its findings are demoted to warn (P3).

A name used as a value in its own file (CALLBACK_REFERENCE, see `callbacks.py`) is likewise a
guess: a registry's callback type is not checked here, so the function is UNRESOLVED and demotes
to warn.

STDLIB_MANDATED_METHODS is the escape-bag counterpart: methods whose names a standard library
interface mandates (Go `As(any) bool`, TypeScript `toJSON`, Python protocol dunders such as
`__eq__`). Data, checked by its own predicate.
"""

from __future__ import annotations

import enum
from collections.abc import Callable, Mapping
from typing import NamedTuple

from topdown.core.ir.nodes import node_text
from topdown.core.ir.symbols import extract_node_name
from topdown.core.models import ParsedBlock
from topdown.core.roles.callbacks import is_callback_reference
from topdown.core.roles.imposed_contracts import (
    declarations_by_name,
    is_contract_imposed,
    is_contract_unresolved,
    nearest_ancestor,
)
from topdown.core.roles.parameters import parameter_nodes
from topdown.core.ts_node import TreeSitterNode

SWIFT_OVERRIDE = "override"
TS_OVERRIDE_MODIFIER = "override_modifier"
TYPESCRIPT_LANGUAGES = frozenset({"typescript", "tsx"})
TYPESCRIPT_CLASSES = frozenset({"class_declaration", "abstract_class_declaration", "class"})
SWIFT_PROTOCOL_PROPERTY = "protocol_property_declaration"
SWIFT_HIDDEN_VISIBILITY = frozenset({"private", "fileprivate"})
# Wrappers a grammar puts around a function declaration without making a new container
TRANSPARENT_WRAPPERS = frozenset({"decorated_definition", "export_statement", "export_declaration"})
# Role SIGNATURE_FAMILY: this many or more functions in one file sharing an identical parameter
# list are a function table, so the shared signature is the table's, not the author's.
SIGNATURE_FAMILY_MIN_SIZE = 3


FamilyIndex = dict[tuple[tuple[object, ...], tuple[str, ...]], tuple[int, bool]]


class SupertypeGrammar(NamedTuple):
    """Where one grammar declares supertypes in a file, and which body members name a member.

    `stdlib_requirements`: the names each well-known standard-library supertype requires, used for a
    supertype this file does not declare (empty for a grammar with none).
    `signature_keys`: a same-file member is matched by full signature (`f(a:)`), not bare name.
    """

    declaration_types: frozenset[str]
    member_types: frozenset[str]
    parent_references: Callable[[TreeSitterNode], list[TreeSitterNode]]
    stdlib_requirements: Mapping[str, frozenset[str]]
    signature_keys: bool = False


class ImposingContainer(NamedTuple):
    """Member-container node types, the supertype references each one names, and how they resolve.

    `supertypes` None means every member of the container is imposed without a name check: rustc
    rejects a trait impl item the trait does not declare, so each member is a trait member.
    """

    node_types: frozenset[str]
    references: Callable[[TreeSitterNode], list[TreeSitterNode]]
    supertypes: SupertypeGrammar | None


class Imposition(enum.Enum):
    """How firmly something other than the author fixes a signature."""

    NONE = "none"
    IMPOSED = "imposed"
    UNRESOLVED = "unresolved"


# [L0] How A Function's Signature Is Imposed: Proven (Exempt), Only Guessed (Demote), Or Not At All
def imposition_of(block: ParsedBlock, fn_node: TreeSitterNode) -> Imposition:
    if _has_override(block, fn_node) or is_contract_imposed(block, fn_node):
        return Imposition.IMPOSED
    imposition = _container_imposition(block, fn_node)
    if imposition is Imposition.NONE and (
        is_contract_unresolved(block, fn_node)
        or is_callback_reference(block, fn_node)
        or is_signature_family(block, fn_node)
    ):
        return Imposition.UNRESOLVED
    return imposition


# [L1] What The Function's Container Imposes: A Trait Impl Or Resolved Supertype Proves It; An
# Unresolvable Supertype (Declared In Another File) Only Guesses It
def _container_imposition(block: ParsedBlock, fn_node: TreeSitterNode) -> Imposition:
    imposing = IMPOSING_CONTAINERS.get(block.spec.name)
    container = None if imposing is None else nearest_ancestor(fn_node, imposing.node_types)
    if imposing is None or container is None or _is_file_private_swift(block, fn_node):
        return Imposition.NONE
    references = imposing.references(container)
    if not references:
        return Imposition.NONE
    if imposing.supertypes is None:
        return Imposition.IMPOSED
    names = _names_declared_by(block, references, imposing.supertypes)
    if names is None:
        return Imposition.UNRESOLVED
    keys = (_member_name(block, fn_node), _signature_key(block, fn_node))
    return Imposition.IMPOSED if any(key in names for key in keys) else Imposition.NONE


# [L0] Whether A Method's Name Is One A Standard Library Interface Mandates (Escape-Bag Exemption)
def is_stdlib_mandated(block: ParsedBlock, fn_node: TreeSitterNode) -> bool:
    mandated = STDLIB_MANDATED_METHODS.get(block.spec.name)
    if mandated is None or fn_node.type not in mandated.member_types:
        return False
    if mandated.container_types and nearest_ancestor(fn_node, mandated.container_types) is None:
        return False
    return extract_node_name(fn_node, block.source_bytes) in mandated.names


# [L1] Whether A Function Is A Function-Table Member (Role SIGNATURE_FAMILY): It shares its
# parameter list, names and types alike, with at least SIGNATURE_FAMILY_MIN_SIZE siblings of its
# container, and one of those siblings is a CALLBACK_REFERENCE (table evidence)
def is_signature_family(block: ParsedBlock, fn_node: TreeSitterNode) -> bool:
    size, referenced = _family_index(block).get(
        _family_key(block.source_bytes, fn_node), (0, False)
    )
    return size >= SIGNATURE_FAMILY_MIN_SIZE and referenced


# The last file's index is kept by tree identity (a tuple of every function would be re-hashed on
# every call, which is quadratic). A new file parses to a new root, so the slot is replaced.
_FAMILY_SLOT: list[tuple[TreeSitterNode, FamilyIndex]] = []


# [L2] (Container, Parameter List) -> (Sibling Count, Any Sibling A Callback Reference); Once A File
def _family_index(block: ParsedBlock) -> FamilyIndex:
    if _FAMILY_SLOT and _FAMILY_SLOT[0][0] is block.root_node:
        return _FAMILY_SLOT[0][1]
    index: FamilyIndex = {}
    for entry in (*block.top_functions, *block.member_functions):
        key = _family_key(block.source_bytes, entry.node)
        size, referenced = index.get(key, (0, False))
        referenced = referenced or is_callback_reference(block, entry.node)
        index[key] = (size + 1, referenced)
    _FAMILY_SLOT[:] = [(block.root_node, index)]
    return index


# [L3] A Function's Container (Decorator And Export Wrappers Skipped) And Its Parameter List As
# Whitespace-Free Text, One Entry Per Parameter
def _family_key(
    source_bytes: bytes, fn_node: TreeSitterNode
) -> tuple[tuple[object, ...], tuple[str, ...]]:
    holder = fn_node.parent
    while holder is not None and holder.type in TRANSPARENT_WRAPPERS and holder.parent is not None:
        holder = holder.parent
    container = () if holder is None else (holder.type, holder.start_byte, holder.end_byte)
    params = tuple(
        "".join(node_text(source_bytes, kid).split()) for kid in parameter_nodes(fn_node)
    )
    return container, params


# [L2] Member Carries An `override` Modifier: Swift On Its Modifiers Node, TypeScript As A Child
def _has_override(block: ParsedBlock, fn_node: TreeSitterNode) -> bool:
    if block.spec.name == "swift":
        return any(
            node_text(block.source_bytes, kid) == SWIFT_OVERRIDE
            for kid in _swift_modifier_kids(fn_node)
            if kid.type == "member_modifier"
        )
    if block.spec.name in TYPESCRIPT_LANGUAGES:
        return any(kid.type == TS_OVERRIDE_MODIFIER for kid in fn_node.named_children)
    return False


# [L2] A Swift `private`/`fileprivate` Member Cannot Satisfy A Protocol Requirement, So It Is Never
# Imposed By A Conformance (An Inherent Rust `impl` Names No Trait and already resolves to NONE)
def _is_file_private_swift(block: ParsedBlock, fn_node: TreeSitterNode) -> bool:
    if block.spec.name != "swift":
        return False
    return any(
        kid.type == "visibility_modifier"
        and node_text(block.source_bytes, kid) in SWIFT_HIDDEN_VISIBILITY
        for kid in _swift_modifier_kids(fn_node)
    )


# [L3] Children Of Every Swift `modifiers` Node Of A Member, In Source Order
def _swift_modifier_kids(fn_node: TreeSitterNode) -> list[TreeSitterNode]:
    kids: list[TreeSitterNode] = []
    for modifiers in fn_node.named_children:
        if modifiers.type == "modifiers":
            kids.extend(modifiers.named_children)
    return kids


# [L2] Rust `impl Trait for T` Names A Trait; An Inherent `impl T` Does Not
def _rust_references(container: TreeSitterNode) -> list[TreeSitterNode]:
    trait = container.child_by_field_name("trait")
    return [] if trait is None else [trait]


# [L2] Swift `struct/class/enum/actor/extension T: P` Names Its Protocols Or Base (None Without)
def _swift_references(container: TreeSitterNode) -> list[TreeSitterNode]:
    return _inheritance_specifiers(container)


# [L2] TypeScript `class C implements I, J`: Each Type Named By A class_heritage implements_clause
def _typescript_references(container: TreeSitterNode) -> list[TreeSitterNode]:
    parts: list[TreeSitterNode] = []
    for heritage in container.named_children:
        if heritage.type == "class_heritage":
            parts.extend(_implements_parts(heritage))
    return parts


# [L3] The Children Of Each implements_clause Inside One class_heritage Node
def _implements_parts(heritage: TreeSitterNode) -> list[TreeSitterNode]:
    parts: list[TreeSitterNode] = []
    for clause in heritage.named_children:
        if clause.type == "implements_clause":
            parts.extend(clause.named_children)
    return parts


# [L3] Swift Protocol Parents (`protocol P: Q`) And Extension Protocols Share One Node Type
def _inheritance_specifiers(node: TreeSitterNode) -> list[TreeSitterNode]:
    return [kid for kid in node.named_children if kid.type == "inheritance_specifier"]


# [L2] TypeScript Interface Parents (`interface I extends J, K`)
def _typescript_parents(declaration: TreeSitterNode) -> list[TreeSitterNode]:
    parents: list[TreeSitterNode] = []
    for clause in declaration.named_children:
        if clause.type == "extends_type_clause":
            parents.extend(clause.named_children)
    return parents


# Per-grammar supertype declarations: TypeScript interfaces and Swift protocols (data, not logic).
TYPESCRIPT_SUPERTYPES = SupertypeGrammar(
    declaration_types=frozenset({"interface_declaration"}),
    member_types=frozenset({"method_signature", "property_signature"}),
    parent_references=_typescript_parents,
    stdlib_requirements={},
)
# Raw types an enum declares (`enum E: String`). The enum conforms to RawRepresentable, so its
# `init(rawValue:)` is imposed, and nothing else is. Data.
SWIFT_RAW_TYPES = frozenset(
    (
        "Int Int8 Int16 Int32 Int64 UInt UInt8 UInt16 UInt32 UInt64 "
        "Float Float16 Float80 Double String Character"
    ).split()
)
# Role SWIFT_STDLIB_REQUIREMENTS: the signatures a well-known Swift standard-library protocol
# requires, by full Swift name: `hash(into:)`, `encode(to:)`, `init(from:)`, and an operator with
# `_` per operand (`==(_:_:)`). A property requirement is keyed `var name`, which no method's full
# name can equal. A conformance to one of these, declared in no file here, imposes only these.
SWIFT_STDLIB_REQUIREMENTS: dict[str, frozenset[str]] = {
    **dict.fromkeys(SWIFT_RAW_TYPES, frozenset({"init(rawValue:)"})),
    "Sendable": frozenset(),
    "Equatable": frozenset({"==(_:_:)"}),
    "Hashable": frozenset({"hash(into:)", "==(_:_:)"}),
    "Comparable": frozenset({"<(_:_:)", "<=(_:_:)", ">(_:_:)", ">=(_:_:)", "==(_:_:)"}),
    "Codable": frozenset({"encode(to:)", "init(from:)"}),
    "Encodable": frozenset({"encode(to:)"}),
    "Decodable": frozenset({"init(from:)"}),
    "Identifiable": frozenset({"var id"}),
    "CustomStringConvertible": frozenset({"var description"}),
    "CustomDebugStringConvertible": frozenset({"var debugDescription"}),
    "Error": frozenset(),
    "CaseIterable": frozenset({"var allCases"}),
    "RawRepresentable": frozenset({"var rawValue", "init(rawValue:)"}),
}
SWIFT_SUPERTYPES = SupertypeGrammar(
    declaration_types=frozenset({"protocol_declaration", "class_declaration"}),
    member_types=frozenset(
        {
            "protocol_function_declaration",
            "function_declaration",
            "init_declaration",
            SWIFT_PROTOCOL_PROPERTY,
        }
    ),
    parent_references=_inheritance_specifiers,
    stdlib_requirements=SWIFT_STDLIB_REQUIREMENTS,
    signature_keys=True,
)


# [L2] Names Of The Members The Named Supertypes Declare In This File, Following Their Parents.
# None When Any Named Supertype (Or Parent) Is Not Declared In This File, So It Cannot Be Resolved.
def _names_declared_by(
    block: ParsedBlock, references: list[TreeSitterNode], grammar: SupertypeGrammar
) -> frozenset[str] | None:
    key_of = _signature_key if grammar.signature_keys else _member_name
    declarations = declarations_by_name(
        block.root_node, block.source_bytes, grammar.declaration_types
    )
    names: set[str] = set()
    seen: set[str] = set()
    pending = [_reference_name(block, ref) for ref in references]
    while pending:
        name = pending.pop()
        if name in seen:
            continue
        seen.add(name)
        if name not in declarations and name in grammar.stdlib_requirements:
            names.update(grammar.stdlib_requirements[name])
            continue
        found = declarations.get(name)
        if not found:
            return None
        for declaration in found:
            body = declaration.child_by_field_name("body")
            members = [] if body is None else body.named_children
            declared = (
                key_of(block, member) for member in members if member.type in grammar.member_types
            )
            names.update(name for name in declared if name is not None)
            parents = grammar.parent_references(declaration)
            pending.extend(_reference_name(block, parent) for parent in parents)
    return frozenset(names)


# [L3] Name A Member Declares: A Swift Protocol Property Keeps Its Identifier Inside A Pattern
def _member_name(block: ParsedBlock, member: TreeSitterNode) -> str | None:
    if member.type == SWIFT_PROTOCOL_PROPERTY:
        pattern = member.child_by_field_name("name")
        identifiers = [] if pattern is None else pattern.named_children
        identifier = next((kid for kid in identifiers if kid.type == "simple_identifier"), None)
        return None if identifier is None else node_text(block.source_bytes, identifier)
    return extract_node_name(member, block.source_bytes)


# [L3] A Swift Member's Requirement Key: `var name` For A Property, Else Its Full Name (`f(a:)`)
def _signature_key(block: ParsedBlock, member: TreeSitterNode) -> str | None:
    if member.type == SWIFT_PROTOCOL_PROPERTY:
        pattern = member.child_by_field_name("name")
        identifiers = [] if pattern is None else pattern.named_children
        identifier = next((kid for kid in identifiers if kid.type == "simple_identifier"), None)
        return None if identifier is None else f"var {node_text(block.source_bytes, identifier)}"
    name = extract_node_name(member, block.source_bytes)
    if name is None:
        return None
    operator = not (name[:1].isalpha() or name.startswith("_"))
    labels = []
    for param in parameter_nodes(member):
        label = param.child_by_field_name("external_name") or param.child_by_field_name("name")
        labels.append("_" if operator or label is None else node_text(block.source_bytes, label))
    colons = "".join(f"{label}:" for label in labels)
    return f"{name}({colons})"


# [L3] Bare Name A Supertype Reference Spells (`ns.Store<T>` Gives Store)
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


# Python protocol methods a data model or stdlib protocol fixes: a class that implements one takes
# its signature from that protocol, so an `Any` there is not the author's. `__init__` is left out:
# the author writes a constructor's own signature. Data, not logic.
PYTHON_PROTOCOL_METHODS: frozenset[str] = frozenset(
    """
    __eq__ __ne__ __lt__ __le__ __gt__ __ge__ __hash__
    __repr__ __str__ __format__ __bool__ __bytes__ __sizeof__
    __int__ __float__ __complex__ __index__ __fspath__
    __len__ __length_hint__ __getitem__ __setitem__ __delitem__
    __contains__ __iter__ __next__ __reversed__ __missing__
    __call__ __enter__ __exit__ __aenter__ __aexit__
    __getattr__ __getattribute__ __setattr__ __delattr__ __dir__
    __get__ __set__ __delete__ __set_name__
    __init_subclass__ __class_getitem__ __instancecheck__ __subclasscheck__
    __reduce__ __reduce_ex__ __getstate__ __setstate__ __copy__ __deepcopy__
    __aiter__ __anext__ __await__
    __add__ __sub__ __mul__ __truediv__ __floordiv__ __mod__ __pow__ __matmul__
    __and__ __or__ __xor__ __lshift__ __rshift__
    """.split()
)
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
    "python": MandatedMethods(
        frozenset({"function_definition"}),
        frozenset({"class_definition"}),
        PYTHON_PROTOCOL_METHODS,
    ),
}
