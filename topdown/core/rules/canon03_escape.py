"""CANON-03/escape-bag: untyped map/wildcard types in function parameter and return annotations.

Flagged: Python `Any`/bare `dict`/`dict[..., Any]`, TS `any`/`Record<string, any>`/
`{ [k: string]: any }`, Go `any`/`interface{}`/`map[string]any`, Swift `Any`/`AnyObject` (bare,
`[Any]`, `Array<Any>`, or the value of `[String: Any]`), Rust `dyn Any` in a parameter (`&dyn Any`,
`Box<dyn Any>`). Erasure (`any`, `Any`, `interface{}`, `dyn Any`, `AnyObject`) flags wherever it
sits in an annotation, including as a type argument (`Array<any>`, `Promise<any>`,
`IObservable<any>`, `list[Any]`), in every language. Allowed: `dict[str, object]`,
`TreeSitterNode`-style protocols, `unknown`, `Record<K, unknown>` and `{ [k: string]: unknown }`
(T3a: `unknown` is the typed alternative). Only type erasure is an escape bag: a typed
dynamic-data sum (Rust `serde_json::Value`, `toml::Value`) is closed, not flagged (S1). Rust
`dyn Any` return types are the downcast idiom and functions named `as_any`/`as_any_mut`/`into_any`
are exempt (T3b). A `dyn Any` in the parameter list of a `Fn`/`FnMut`/`FnOnce` bound or `fn(...)`
pointer is a callback's imposed shape and is exempt (T3c).
A return type that shares its line with an escape-bag parameter of the same function reports once,
with that parameter; two erased parameters on one line each report. Overload stubs are absorbed by
the IR; class/dataclass/NamedTuple fields are not signatures;
boundary decoders are waived by a reviewed suppression directive (see suppress.py).
Signatures a supertype imposes (Swift `override` and conformance extensions, Rust trait impls,
TypeScript `implements` members, a name used as a value in its file; role IMPOSED_SIGNATURE) are
not the author's to change, so they are not flagged. Free functions with `Any` still are.
Exempt by shape: a printf-style variadic (`format string, args ...any`, `*args: Any`,
`...args: any[]` after a `format` parameter); stdlib-mandated method names (Go `As(any)`,
TypeScript `toJSON`, Swift `application(_:...)` in a class; role STDLIB_MANDATED_METHODS).
Metatypes are not erasure: Swift `Any.Type` and `any P.Type` name a type object (role
METATYPE_SUFFIX). A Swift function that opens one of its `Any` parameters in its body (`as?`,
`as!`, `Mirror(reflecting:)`, `type(of:)`; role ANY_OPENER_CALLS) is an existential-opening helper:
a review candidate, so it warns once for its signature. Values an Apple API dictates (a parameter
passed to `SecItem*`/`userInfo:`, an `NSEvent` monitor token) are exempt: canon03_apple_flow.py.
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType

from topdown.core.config import TopdownConfig
from topdown.core.lang_adapters import adapter_for
from topdown.core.models import FunctionEntry, ParsedBlock, RuleOutcome, RuleSpec, Violation
from topdown.core.roles.arity_escape import ANY_OPENER_CALLS, METATYPE_SUFFIXES
from topdown.core.roles.imposed_signatures import (
    Imposition,
    imposition_of,
    is_stdlib_mandated,
)
from topdown.core.rules.canon03_apple_flow import api_flowing_params, monitor_fields, param_name_of
from topdown.core.rules.canon03_escape_callbacks import in_callback_parameters
from topdown.core.rules.canon03_escape_decls import (
    COMPUTED_MESSAGE,
    FIELD_MESSAGE,
    erased_aliases,
    erased_fields,
    is_computed_property,
)
from topdown.core.rules.canon03_walk import (
    NO_OUTCOME,
    iter_nodes,
    judged_functions,
    line_of,
    text_of,
    violation_at,
)
from topdown.core.rules.rule_types import BlockRule
from topdown.core.testing_scope import is_test_path
from topdown.core.ts_node import TreeSitterNode

SPEC = RuleSpec("CANON-03", "escape-bag")
# `Record<K, unknown>` and `{ [k: string]: unknown }` are the typed alternative (T3a): only an `any`
# value erases a TS record or index signature.
TS_ERASED_VALUES = frozenset({"any"})
# Swift's erasing types: `Any` and `AnyObject` (tree-sitter-swift parses each as a type_identifier).
SWIFT_ERASED_TYPES = frozenset({"Any", "AnyObject"})
PY_BARE_MAPS = frozenset({"dict", "Dict"})
# Rust downcast accessors (T3b): their `dyn Any` signatures are the point of the method.
RUST_DOWNCAST_ACCESSORS = frozenset({"as_any", "as_any_mut", "into_any"})
RUST_TRAIT_NODES = frozenset({"type_identifier", "scoped_type_identifier"})
FORMAT_PARAM_NAMES = frozenset({"format", "fmt"})


# [L0] CANON-03/escape-bag In Non-Test Function Parameter And Return Annotations
def check_escape_bag(block: ParsedBlock, config: TopdownConfig) -> RuleOutcome:
    if is_test_path(block.file_path, config):
        return NO_OUTCOME
    found: list[Violation] = []
    aliases = erased_aliases(block, _escape_snippet)
    for entry in judged_functions(block):
        if _is_exempt_function(block, entry):
            continue
        opens = _opens_erased_param(block, entry.node)
        guessed = opens or imposition_of(block, entry.node) is Imposition.UNRESOLVED
        confidence = "review-candidate" if guessed else "structural"
        api_params = api_flowing_params(block, entry.node)
        hits = [
            (type_node, is_return, snippet)
            for type_node, is_return in _signature_types(block, entry.node)
            if (snippet := _escape_snippet(block, type_node, aliases))
            and not (not is_return and param_name_of(block, type_node) in api_params)
        ]
        # A return type on the line of one of this function's parameter findings is the same site;
        # two erased parameters on one line each keep their own finding
        param_lines = {line_of(type_node) for type_node, is_return, _ in hits if not is_return}
        kept = [
            (type_node, snippet)
            for type_node, is_return, snippet in hits
            if not (is_return and line_of(type_node) in param_lines)
        ]
        findings: list[Violation] = []
        for type_node, snippet in kept:
            message = (
                f"Untyped escape bag '{snippet}' in the signature of '{entry.name}' -> "
                f"{adapter_for(block.spec.name).escape_bag_remedy}."
            )
            finding = violation_at(
                block, line_of(type_node), SPEC, message=message, confidence=confidence
            )
            findings.append(finding)
        # An existential-opening helper is one review finding for its signature, not one per param
        found.extend(findings[:1] if opens else findings)
    found.extend(_field_findings(block, aliases))
    return RuleOutcome(tuple(found), frozenset())


# [L1] One Finding Per Stored Property/Field Whose Declared Type Is An Escape Bag
def _field_findings(block: ParsedBlock, aliases: Mapping[str, str]) -> list[Violation]:
    found: list[Violation] = []
    monitors = monitor_fields(block)
    for type_node, name, confidence in erased_fields(block, aliases, _escape_snippet):
        if name in monitors:
            continue
        snippet = _escape_snippet(block, type_node, aliases) or ""
        template = COMPUTED_MESSAGE if is_computed_property(type_node) else FIELD_MESSAGE
        message = template.format(
            snippet=snippet, name=name, advice=adapter_for(block.spec.name).escape_bag_remedy
        )
        found.append(
            violation_at(block, line_of(type_node), SPEC, message=message, confidence=confidence)
        )
    return found


# [L1] Whether A Swift Function Opens One Of Its Bare `Any`/`AnyObject` Parameters In Its Body
def _opens_erased_param(block: ParsedBlock, fn_node: TreeSitterNode) -> bool:
    body = fn_node.child_by_field_name("body")
    if block.spec.name != "swift" or body is None:
        return False
    return bool(_bare_erased_names(block, fn_node) & _opened_names(block, body))


# [L2] Internal Names Of The Swift Parameters Declared As Bare `Any` Or `AnyObject`
def _bare_erased_names(block: ParsedBlock, fn_node: TreeSitterNode) -> set[str]:
    names: set[str] = set()
    for param in fn_node.named_children:
        name = param.child_by_field_name("name") if param.type == "parameter" else None
        declared = [kid for kid in param.named_children if kid.type != "simple_identifier"]
        if name is not None and declared and text_of(block, declared[-1]) in SWIFT_ERASED_TYPES:
            names.add(text_of(block, name))
    return names


# [L2] Bare Names The Body Opens: a cast operand (`x as? T`) or an ANY_OPENER_CALLS argument
def _opened_names(block: ParsedBlock, body: TreeSitterNode) -> set[str]:
    names: set[str] = set()
    for node in iter_nodes(body):
        if node.type == "as_expression":
            names |= _cast_operand(block, node)
        elif node.type == "call_expression":
            names |= _opener_operands(block, node)
    return names


# [L3] Bare-Name Operand Of A Conditional Or Forced Cast (`value as? any Equatable` gives value)
def _cast_operand(block: ParsedBlock, node: TreeSitterNode) -> set[str]:
    operator = next((kid for kid in node.children if kid.type == "as_operator"), None)
    operand = node.child_by_field_name("expr")
    if operator is None or operand is None or operand.type != "simple_identifier":
        return set()
    return {text_of(block, operand)} if text_of(block, operator) in {"as?", "as!"} else set()


# [L3] Bare-Name Arguments An ANY_OPENER_CALLS Call Reads (`Mirror(reflecting: x)` gives x)
def _opener_operands(block: ParsedBlock, node: TreeSitterNode) -> set[str]:
    labels = ANY_OPENER_CALLS.get(block.spec.name, {})
    callee = node.named_children[0] if node.named_children else None
    if callee is None or callee.type != "simple_identifier" or text_of(block, callee) not in labels:
        return set()
    wanted = labels[text_of(block, callee)]
    names: set[str] = set()
    for argument in iter_nodes(node):
        label = argument.child_by_field_name("name") if argument.type == "value_argument" else None
        value = argument.child_by_field_name("value") if label is not None else None
        if value is None or value.type != "simple_identifier":
            continue
        if text_of(block, label).rstrip(":") == wanted:
            names.add(text_of(block, value))
    return names


# [L2] Whether A Function's Signature Is Not The Author's To Change: supertype-imposed,
# stdlib-mandated, or a Rust downcast accessor (`as_any`, `as_any_mut`, `into_any`)
def _is_exempt_function(block: ParsedBlock, entry: FunctionEntry) -> bool:
    if imposition_of(block, entry.node) is Imposition.IMPOSED or is_stdlib_mandated(
        block, entry.node
    ):
        return True
    return block.spec.name == "rust" and entry.name in RUST_DOWNCAST_ACCESSORS


# [L1] Parameter And Return Type Roots Of One Function Node, Each Marked Whether It Is The Return
def _signature_types(
    block: ParsedBlock, fn_node: TreeSitterNode
) -> list[tuple[TreeSitterNode, bool]]:
    roots: list[tuple[TreeSitterNode, bool]] = []
    params = fn_node.child_by_field_name("parameters")
    holders = list(fn_node.named_children) if block.spec.name == "swift" else []
    holders = holders or ([] if params is None else list(params.named_children))
    for index, holder in enumerate(holders):
        if not _is_printf_variadic(block, holders, index):
            roots.extend((node, False) for node in _param_types(block, holder))
    ret = _return_type(block, fn_node)
    return [*roots, *([(ret, True)] if ret is not None else [])]


# [L2] A Printf-Style Variadic: A Rest Parameter Directly After A `format`/`fmt` Parameter
def _is_printf_variadic(block: ParsedBlock, holders: list[TreeSitterNode], index: int) -> bool:
    if index == 0:
        return False
    shape = _VARIADIC_SHAPES.get(block.spec.name)
    if shape is None or not shape(holders[index]):
        return False
    return _declared_name(block, holders[index - 1]) in FORMAT_PARAM_NAMES


# [L3] Rest/variadic Parameter Shapes Per Grammar (Go `...T`, Python `*args`, TypeScript `...args`)
_VARIADIC_SHAPES = {
    "go": lambda param: param.type == "variadic_parameter_declaration",
    "python": lambda param: (
        param.type == "typed_parameter"
        and any(kid.type == "list_splat_pattern" for kid in param.named_children)
    ),
    "typescript": lambda param: _pattern_type(param) == "rest_pattern",
    "tsx": lambda param: _pattern_type(param) == "rest_pattern",
}


# [L3] Node Type Of A Parameter's `pattern` Field (TypeScript `...args` is a rest_pattern)
def _pattern_type(param: TreeSitterNode) -> str | None:
    pattern = param.child_by_field_name("pattern")
    return None if pattern is None else pattern.type


# [L3] Bare Name A Parameter Declares (`format string` gives format; `fmt string` gives fmt)
def _declared_name(block: ParsedBlock, param: TreeSitterNode) -> str | None:
    if param.type == "identifier":
        return text_of(block, param)
    for field in ("name", "pattern"):
        kid = param.child_by_field_name(field)
        if kid is not None and kid.type == "identifier":
            return text_of(block, kid)
    identifier = next((kid for kid in param.named_children if kid.type == "identifier"), None)
    return None if identifier is None else text_of(block, identifier)


# [L2] Declared Type Nodes Of One parameter child
def _param_types(block: ParsedBlock, param: TreeSitterNode) -> list[TreeSitterNode]:
    if block.spec.name == "swift":
        return _swift_param_types(param)
    declared = param.child_by_field_name("type")
    return [] if declared is None else [declared]


# [L3] Swift parameter: the named child that is not an identifier
def _swift_param_types(param: TreeSitterNode) -> list[TreeSitterNode]:
    if param.type != "parameter":
        return []
    return [kid for kid in param.named_children if kid.type != "simple_identifier"][-1:]


# [L3] Return type node (Swift: the named child right after `->`). Rust returns are not checked:
# a `dyn Any` return is the downcast idiom (T3b), so only parameters can be escape bags there.
def _return_type(block: ParsedBlock, fn_node: TreeSitterNode) -> TreeSitterNode | None:
    if block.spec.name == "rust":
        return None
    if block.spec.name != "swift":
        return fn_node.child_by_field_name("return_type") or fn_node.child_by_field_name("result")
    kids = list(fn_node.children)
    for index, kid in enumerate(kids[:-1]):
        if kid.type == "->" and kids[index + 1].is_named:
            return kids[index + 1]
    return None


# [L2] Source text of the first escape-bag construct inside a type root, else None; a same-file
# alias of an escape bag reads `Name (= aliased)`
def _escape_snippet(
    block: ParsedBlock,
    type_node: TreeSitterNode,
    aliases: Mapping[str, str] = MappingProxyType({}),
) -> str | None:
    detector = _DETECTORS.get(block.spec.name)
    if detector is None:
        return None
    nodes = list(iter_nodes(type_node))
    for node in nodes:
        if detector(block, node):
            return text_of(block, node)
    for node in nodes:
        name = text_of(block, node) if node.type == "type_identifier" else ""
        if name in aliases and not _is_qualified(node):
            return f"{name} (= {aliases[name]})"
    return None


# [L3] Whether A Type Identifier Is Part Of A Qualified Path (`Module.A`, `other::A`)
def _is_qualified(node: TreeSitterNode) -> bool:
    parent = node.parent
    if parent is None:
        return False
    if parent.type == "scoped_type_identifier":
        return True
    return (
        parent.type == "user_type"
        and sum(kid.type == "type_identifier" for kid in parent.named_children) > 1
    )


# [L2] Python: Any, typing.Any, or a bare dict/Dict (not the base of a subscript)
def _is_python_escape(block: ParsedBlock, node: TreeSitterNode) -> bool:
    if node.type != "identifier":
        return False
    name = text_of(block, node)
    if name == "Any":
        return True
    parent = node.parent
    owner = parent.parent if parent is not None and parent.type == "attribute" else parent
    is_base = owner is not None and owner.type in {"generic_type", "subscript"}
    return name in PY_BARE_MAPS and not is_base


# [L2] TS: any (also as a type argument), Record<K, any>, or an index signature valued any
def _is_ts_escape(block: ParsedBlock, node: TreeSitterNode) -> bool:
    if node.type == "predefined_type":
        return text_of(block, node) == "any"
    if node.type == "index_signature":
        value = node.child_by_field_name("type")
        return value is not None and text_of(block, value).lstrip(": ") in TS_ERASED_VALUES
    if node.type != "generic_type":
        return False
    name = node.child_by_field_name("name")
    args = node.child_by_field_name("type_arguments")
    if name is None or args is None or text_of(block, name) != "Record":
        return False
    parts = args.named_children
    return len(parts) == 2 and text_of(block, parts[1]) in TS_ERASED_VALUES


# [L2] Go: any, interface{}
def _is_go_escape(block: ParsedBlock, node: TreeSitterNode) -> bool:
    if node.type == "type_identifier":
        return text_of(block, node) == "any"
    return node.type == "interface_type" and "".join(text_of(block, node).split()) == "interface{}"


# [L2] Swift: Any or AnyObject as a type (bare, `[Any]`, `Array<Any>`), or the value of a
# `[K: Any]` dictionary (the dictionary is the reported construct, as before); a metatype is not
def _is_swift_escape(block: ParsedBlock, node: TreeSitterNode) -> bool:
    if node.type == "dictionary_type":
        return bool(node.named_children) and (
            text_of(block, node.named_children[-1]) in SWIFT_ERASED_TYPES
        )
    if node.type != "type_identifier" or text_of(block, node) not in SWIFT_ERASED_TYPES:
        return False
    return not _is_metatype_head(block, node)


# [L3] Whether A Type Identifier Heads A Metatype Spelling (`Any` in `Any.Type`, METATYPE_SUFFIX):
# the name then denotes a type object, which is not a value of the erased type
def _is_metatype_head(block: ParsedBlock, node: TreeSitterNode) -> bool:
    parent = node.parent
    if parent is None or parent.type != "user_type":
        return False
    spelled = "".join(text_of(block, parent).split())
    return any(spelled.endswith(suffix) for suffix in METATYPE_SUFFIXES.get(block.spec.name, ()))


# [L2] Rust: a `dyn Any` trait object (`&dyn Any`, `Box<dyn Any + Send>`, `Arc<dyn std::any::Any>`)
# outside a callback's parameter list (`Box<dyn Fn(&dyn Any)>` is the framework's shape, T3c)
def _is_rust_escape(block: ParsedBlock, node: TreeSitterNode) -> bool:
    if node.type != "dynamic_type":
        return False
    trait = next((kid for kid in node.named_children if kid.type in RUST_TRAIT_NODES), None)
    is_any = trait is not None and text_of(block, trait).rsplit("::", 1)[-1] == "Any"
    return is_any and not in_callback_parameters(block, node)


_DETECTORS = {
    "python": _is_python_escape,
    "typescript": _is_ts_escape,
    "tsx": _is_ts_escape,
    "go": _is_go_escape,
    "swift": _is_swift_escape,
    "rust": _is_rust_escape,
}

BLOCK_RULES: tuple[BlockRule, ...] = (BlockRule(SPEC, check_escape_bag),)
