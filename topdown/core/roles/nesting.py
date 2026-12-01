"""CANON-05 nesting roles: named nested functions, member scopes, and the GNU C elvis exception.

Each rule asks a role predicate. The per-language node names are the only data here; a language
missing from a role has no nodes in that role.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from types import MappingProxyType
from typing import NamedTuple

from topdown.core.ts_node import TreeSitterNode

_JS_FUNCTIONS = frozenset({"function_declaration", "generator_function_declaration"})
_JS_CLASSES = frozenset({"class_declaration", "class"})

# Role NESTED_FN: a named function declaration (`def`, `fn`, `func`, `function`). Closures, lambdas,
# arrow functions, generator expressions and other anonymous function expressions are absent on
# purpose: they are values, not declarations.
# C is absent on purpose too: its only nested form is the GNU extension, which is rare, and
# tree-sitter-c reads a macro loop header such as `for_each_possible_cpu(cpu) {` as a nested
# function_definition. A language with no nodes here has the nested-fn rule off.
NESTED_FN_NODES: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        "python": frozenset({"function_definition"}),
        "typescript": _JS_FUNCTIONS,
        "tsx": _JS_FUNCTIONS,
        "javascript": _JS_FUNCTIONS,
        "rust": frozenset({"function_item"}),
        "swift": frozenset({"function_declaration"}),
        # Go has no nested func declarations; a func literal is a closure.
        "go": frozenset(),
        "c": frozenset(),
        "zig": frozenset({"function_declaration"}),
    }
)

# Role MEMBER_SCOPE: a type or module declared inside a function. Its functions are members of
# that scope (methods, struct fns), not nested functions of the enclosing function.
MEMBER_SCOPE_NODES: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        "python": frozenset({"class_definition"}),
        "typescript": _JS_CLASSES | {"abstract_class_declaration"},
        "tsx": _JS_CLASSES | {"abstract_class_declaration"},
        "javascript": _JS_CLASSES,
        "rust": frozenset({"impl_item", "trait_item", "mod_item"}),
        # Swift class_declaration also covers struct, enum, actor and extension.
        "swift": frozenset({"class_declaration", "protocol_declaration"}),
        "go": frozenset(),
        "c": frozenset(),
        "zig": frozenset(
            {"struct_declaration", "enum_declaration", "union_declaration", "opaque_declaration"}
        ),
    }
)

# Role FUNCTION_VALUE: an anonymous function expression (closure, arrow, lambda, function
# expression). Its body is a function scope even when the expression is held directly by a type
# (a class field or property initializer), so a named declaration in it is not a method.
_JS_FUNCTION_VALUES = frozenset({"arrow_function", "function_expression"})
FUNCTION_VALUE_NODES: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        "python": frozenset({"lambda"}),
        "typescript": _JS_FUNCTION_VALUES,
        "tsx": _JS_FUNCTION_VALUES,
        "javascript": _JS_FUNCTION_VALUES,
        "rust": frozenset({"closure_expression"}),
        "swift": frozenset({"lambda_literal"}),
        "go": frozenset(),
        "c": frozenset(),
        "zig": frozenset(),
    }
)

# Role DEPTH_CLOSURE: a closure that opens a nesting level. Only Swift and Rust count them; JS, TS
# and Python callbacks stay transparent (planner call), so those languages hold empty sets.
DEPTH_CLOSURE_NODES: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        "python": frozenset(),
        "typescript": frozenset(),
        "tsx": frozenset(),
        "javascript": frozenset(),
        "rust": frozenset({"closure_expression"}),
        "swift": frozenset({"lambda_literal"}),
        "go": frozenset(),
        "c": frozenset(),
        "zig": frozenset(),
    }
)
# Wrapper nodes between a call and the closure argument it holds.
CLOSURE_ARGUMENT_WRAPPERS = frozenset(
    {
        "arguments",
        "value_argument",
        "value_arguments",
        "call_suffix",
        "annotated_lambda",
        "constructor_suffix",
    }
)
_LAST_IDENTIFIER = re.compile(r"[A-Za-z_]\w*")

# Role GROUPING: a parenthesised expression. Its single operand is the expression that counts, so a
# nested ternary hidden behind grouping parentheses is still nested.
GROUPING_NODE_TYPES = frozenset({"parenthesized_expression"})

# Per-language data for GROUPING: Swift has no parenthesized_expression. `(x)` parses as a
# tuple_expression with one unlabeled element, so that tuple is grouping. A tuple of two or more
# elements, or one labeled element (a value_argument), is a value and stays unwrapped.
SOLO_TUPLE_NODES: Mapping[str, frozenset[str]] = MappingProxyType(
    {"swift": frozenset({"tuple_expression"})}
)

# Per-language exception (genuinely unique syntax): GNU C `a ?: b` is a conditional_expression
# with no `consequence` field. It is a fallback operator, not a ternary, so it neither nests nor
# is nested. The exception is keyed by language because Python's conditional_expression also
# names no consequence field, and must keep counting as a ternary. It also needs an error-free
# node: under a parse error the consequence may have been dropped from a real ternary.
GNU_ELVIS_NODES: Mapping[str, frozenset[str]] = MappingProxyType(
    {"c": frozenset({"conditional_expression"})}
)

# Role CFG_GATE: an attribute that compiles a declaration in or out by platform or feature
# (`#[cfg(unix)]`). A nested named function carrying one is a platform shim, not a helper to lift.
CFG_ATTRIBUTE_NODES: Mapping[str, frozenset[str]] = MappingProxyType(
    {"rust": frozenset({"attribute_item"})}
)
# Comments may sit between the attribute and its declaration (doc comments), so they do not break
# the run of attributes that precedes the declaration.
CFG_TRANSPARENT_NODES: Mapping[str, frozenset[str]] = MappingProxyType(
    {"rust": frozenset({"line_comment", "block_comment"})}
)
CFG_ATTRIBUTE_PREFIX = "#[cfg("


# [L3] Role Test: A Named Function Declaration That Counts As A Nested Function In This Language
def is_nested_fn_decl(node: TreeSitterNode, language: str) -> bool:
    return node.type in NESTED_FN_NODES.get(language, frozenset())


# [L3] Role Test: A Named Function Declaration Gated By A `#[cfg(..)]` Attribute (A Platform Shim)
def is_cfg_gated_decl(node: TreeSitterNode, language: str) -> bool:
    attribute_types = CFG_ATTRIBUTE_NODES.get(language, frozenset())
    parent = node.parent
    if not attribute_types or parent is None:
        return False
    transparent = CFG_TRANSPARENT_NODES.get(language, frozenset())
    run: list[TreeSitterNode] = []
    for sibling in parent.named_children:
        if sibling.start_byte == node.start_byte and sibling.end_byte == node.end_byte:
            return any(
                (attribute.text or b"").decode("utf8", "replace").startswith(CFG_ATTRIBUTE_PREFIX)
                for attribute in run
            )
        if sibling.type in attribute_types:
            run.append(sibling)
        elif sibling.type not in transparent:
            run = []
    return False


# [L3] Role Test: A Type Or Module Declaration Whose Functions Are Members, Not Nested Functions
def is_member_scope(node: TreeSitterNode, language: str) -> bool:
    return node.type in MEMBER_SCOPE_NODES.get(language, frozenset())


# [L3] Role Test: An Anonymous Function Expression (Closure, Arrow, Lambda) That Opens A Body
def is_function_value(node: TreeSitterNode, language: str) -> bool:
    return node.type in FUNCTION_VALUE_NODES.get(language, frozenset())


# [L3] Role Test: A GNU `a ?: b` Fallback (Error-Free, No Consequence Field), Not A Ternary
# Decision: the error gate lives here, not in the ternary rule. An error-recovered node with no
# consequence is counted as a ternary, which may over-flag an elvis inside a parse error but never
# hides a real ternary. The gate is per node, so clean elvis nodes elsewhere stay exempt.
def is_gnu_elvis(node: TreeSitterNode, language: str) -> bool:
    if node.type not in GNU_ELVIS_NODES.get(language, frozenset()):
        return False
    return not node.has_error and node.child_by_field_name("consequence") is None


# [L3] Role Test: A Grouping Parenthesis Whose Single Operand Is The Expression That Counts
def is_grouping_paren(node: TreeSitterNode, language: str) -> bool:
    if node.type in GROUPING_NODE_TYPES:
        return True
    if node.type not in SOLO_TUPLE_NODES.get(language, frozenset()):
        return False
    elements = node.named_children
    return len(elements) == 1 and elements[0].type != "value_argument"


# [L3] Role Test: A Closure That Opens A Nesting Level In This Language (Swift And Rust Only)
def is_depth_closure(node: TreeSitterNode, language: str) -> bool:
    return node.type in DEPTH_CLOSURE_NODES.get(language, frozenset())


# Runtime modules whose path segment makes a call a runtime call (`thread::spawn`, `tokio::spawn`).
RUNTIME_RECEIVERS = frozenset({"thread", "tokio"})
# Swift `Task<Void, Never> { }` parses as a constructor (a type plus a suffix), not as a call.
CALL_NODE_TYPES = frozenset({"call_expression", "constructor_expression"})
_GENERIC_ARGUMENTS = re.compile(r"<[^<>]*>")


class _CallSite(NamedTuple):
    """The facts a framework qualifier can ask about the call that takes a closure."""

    names: list[str]  # callee path names, generic arguments stripped (`cx.spawn::<T>` -> cx, spawn)
    receiver: str  # the receiver's last name segment, empty when there is none
    receiver_is_cx: bool  # the receiver is a GPUI context or window (`cx`, `self.cx`, `window`)
    receiver_is_context: bool  # the receiver is a GPUI context or a runtime module
    receiver_is_call: bool  # a method on a call result (`div().id(1).on_click`)
    first_argument_is_context: bool  # the first argument is `cx`, `&mut cx` or `window`
    is_member_call: bool  # the callee is a member access (a Swift modifier: `view.onAppear {}`)
    is_implicit_member: bool  # the callee has no receiver, a leading dot (`return .run {}`)
    closure_label: str  # the label of the argument the closure fills (`action`), "" if unlabelled
    has_action_argument: (
        bool  # the call has an `action:` argument (its trailing closure is content)
    )


# [L1] Role Test: A Closure Passed To A Known UI Builder Call (GPUI `div().when(b, |d| ..)`)
def builder_call_closure(node: TreeSitterNode, builder_calls: frozenset[str]) -> bool:
    site = _closure_call_site(node)
    return site is not None and bool(site.names) and site.names[-1] in builder_calls


# [L1] Role Test: A Closure Passed To A Framework Call That Requires It (Swift `Task { }`, GPUI
# `cx.spawn(..)`): it starts a fresh nesting scope, like a nested function. An entry is `name` or
# `name:qualifier`; the qualifier is an extra test on the call (see `_QUALIFIER_TESTS`)
def framework_call_closure(node: TreeSitterNode, framework_calls: frozenset[str]) -> bool:
    site = _closure_call_site(node)
    return site is not None and _any_entry_matches(site, framework_calls)


# [L1] Role Test: A Closure Passed To A SwiftUI Action Call (`Button { }`, `.onTapGesture { }`,
# `Button(action: { })`): event code, not builder content. Same entry format as the framework list
def action_call_closure(node: TreeSitterNode, action_calls: frozenset[str]) -> bool:
    site = _closure_call_site(node)
    return site is not None and _any_entry_matches(site, action_calls)


# [L2] Role Test: The Call Matches One Entry Of A Name And Qualifier Table
def _any_entry_matches(site: _CallSite, entries: frozenset[str]) -> bool:
    for entry in entries:
        name, _, qualifier = entry.partition(":")
        test = _QUALIFIER_TESTS.get(qualifier or "any")
        if test is not None and _name_matches(site.names, name) and test(site):
            return True
    return False


# [L3] Role Test: A Framework Name Matches A Call Path. A Trailing `*` Is A Name Prefix (`on_*`);
# A Dotted Name Must Match The Trailing Segments (`MainActor.run`); A Plain Name Matches The Last
def _name_matches(names: list[str], name: str) -> bool:
    if name.endswith("*"):
        return bool(names) and names[-1].startswith(name[:-1])
    parts = name.split(".")
    return names[-len(parts) :] == parts


# [L2] Role Test: The Call Site Of A Closure, Or None When The Closure Is Not A Call Argument
def _closure_call_site(node: TreeSitterNode) -> _CallSite | None:
    call = node.parent
    while call is not None and call.type in CLOSURE_ARGUMENT_WRAPPERS:
        call = call.parent
    if call is None or call.type not in CALL_NODE_TYPES:
        return None
    callee = call.child_by_field_name("function")
    if callee is None and call.named_children:
        callee = call.named_children[0]
    if callee is None:
        return None
    names = _callee_names(callee)
    receiver = names[-2] if len(names) >= 2 else ""
    receiver_is_cx = receiver.endswith(("cx", "window"))
    return _CallSite(
        names=names,
        receiver=receiver,
        receiver_is_cx=receiver_is_cx,
        receiver_is_context=receiver_is_cx or receiver in RUNTIME_RECEIVERS,
        receiver_is_call=_receiver_is_call(callee),
        first_argument_is_context=_first_argument_is_context(call),
        is_member_call=callee.type == "navigation_expression",
        is_implicit_member=(callee.text or b"").startswith(b"."),
        closure_label=_closure_label(node),
        has_action_argument=_has_action_argument(call),
    )


# Nodes that hold a call's argument list, walked down to find the argument labels
ARGUMENT_LIST_NODES = frozenset({"call_suffix", "value_arguments", "value_argument"})


# [L3] Role Test: The Call Has An `action:` Argument, So Its Trailing Closure Is Label Content.
# Walks the argument list only (never a closure body), so a nested `action:` does not count
def _has_action_argument(call: TreeSitterNode) -> bool:
    stack = list(call.named_children)
    while stack:
        node = stack.pop()
        if node.type == "value_argument_label" and (node.text or b"") == b"action":
            return True
        if node.type in ARGUMENT_LIST_NODES:
            stack.extend(node.named_children)
    return False


# [L3] Role Test: The Label Of The Argument A Closure Fills: `action` in `Button(action: { })`, or
# `label` in a trailing `label: { }` after a call's first trailing closure. "" When Unlabelled
def _closure_label(node: TreeSitterNode) -> str:
    parent = node.parent
    if parent is None:
        return ""
    if parent.type == "value_argument":
        labels = [child for child in parent.named_children if child.type == "value_argument_label"]
        return (labels[0].text or b"").decode("utf-8", errors="replace") if labels else ""
    if parent.type != "call_suffix":
        return ""
    earlier = [sibling for sibling in parent.named_children if sibling.start_byte < node.start_byte]
    if not earlier or earlier[-1].type != "simple_identifier":
        return ""
    return (earlier[-1].text or b"").decode("utf-8", errors="replace")


# [L3] Role Test: The Callee's Path Names With Generic Arguments Stripped (`cx.spawn::<T>` ->
# cx, spawn; `Task<Void, Never>` -> Task), Stripping Nested Brackets Too
def _callee_names(callee: TreeSitterNode) -> list[str]:
    text = (callee.text or b"").decode("utf-8", errors="replace")
    stripped = _GENERIC_ARGUMENTS.sub("", text)
    while stripped != text:
        text, stripped = stripped, _GENERIC_ARGUMENTS.sub("", stripped)
    return _LAST_IDENTIFIER.findall(text)


# [L3] Role Test: The Callee Is A Method On A Call Result (A Builder Chain: `div().id(1).on_click`)
def _receiver_is_call(callee: TreeSitterNode) -> bool:
    if callee.type != "field_expression":
        return False
    value = callee.child_by_field_name("value")
    return value is not None and value.type == "call_expression"


# [L3] Role Test: The First Call Argument Is A Context Itself (`cx`, `&mut cx`, `window`), Not A
# Closure Or Expression That Merely Ends In Those Letters
def _first_argument_is_context(call: TreeSitterNode) -> bool:
    args = call.child_by_field_name("arguments")
    if args is None or not args.named_children:
        return False
    first = args.named_children[0]
    text = (first.text or b"").decode("utf-8", errors="replace")
    return text.replace("&", "").replace("*", "").replace("mut ", "").strip() in ("cx", "window")


# [L3] Qualifier `any`: The Name Alone Is Enough (Framework Type And API Names)
def _any_call(site: _CallSite) -> bool:
    return True


# [L3] Qualifier `context`: The Receiver Is A GPUI Context Or A Runtime Module
def _context_call(site: _CallSite) -> bool:
    return site.receiver_is_context


# [L3] Qualifier `cx`: The Receiver Is A GPUI Context Or Window, Whatever The Method Name
def _cx_call(site: _CallSite) -> bool:
    return site.receiver_is_cx


# [L3] Qualifier `update`: The Receiver Is A Context, Or The First Argument Is One
def _update_call(site: _CallSite) -> bool:
    return site.receiver_is_context or site.first_argument_is_context


# [L3] Qualifier `builder`: A Context Receiver, Or A Method On A Builder Call Chain
def _builder_call(site: _CallSite) -> bool:
    return site.receiver_is_context or site.receiver_is_call


# [L3] Qualifier `modifier`: A Method Call On A View Expression, Never A Free Call
def _modifier_call(site: _CallSite) -> bool:
    return site.is_member_call


# [L3] Qualifier `queue`: A DispatchQueue In The Path, Or A Receiver Named `...queue`
def _queue_call(site: _CallSite) -> bool:
    return "DispatchQueue" in site.names or site.receiver.lower().endswith("queue")


# [L3] Qualifier `implicit`: No Receiver, A Leading Dot (`return .run { }`, TCA's effect builder)
def _implicit_call(site: _CallSite) -> bool:
    return site.is_implicit_member


# [L3] Qualifier `trailing`: An Unlabelled Closure In A Call With No `action:` Argument. Next To
# `label:` (`Button { } label: { }`) or `action:` (`Button(action: { }) { }`), a closure is content
def _trailing_call(site: _CallSite) -> bool:
    return site.closure_label == "" and not site.has_action_argument


# [L3] Qualifier `action`: The Closure Fills An `action:` Argument (`Button(action: { })`)
def _action_call(site: _CallSite) -> bool:
    return site.closure_label == "action"


_QUALIFIER_TESTS: Mapping[str, Callable[[_CallSite], bool]] = MappingProxyType(
    {
        "any": _any_call,
        "context": _context_call,
        "cx": _cx_call,
        "update": _update_call,
        "builder": _builder_call,
        "modifier": _modifier_call,
        "queue": _queue_call,
        "implicit": _implicit_call,
        "trailing": _trailing_call,
        "action": _action_call,
    }
)
