"""Role PARAM_READ: how one grammar holds a function's parameter reads, discards and stub bodies.

A parameter is read by an identifier in its function body, except the forms a dead parameter
hides behind: a discard (`_ = p`, `let _ = p`), a bare statement (`p`), a `del p`, and a member or
keyword name (`self.p`, `f(p=1)`). The exceptions are values the code yields, so they read: a
value-returning Swift body's sole statement (`-> T { p }`), a single-expression closure's sole
statement (`{ p }`), and the sole statement of an if or switch branch whose value is used
(`let x = if c { p } else { 0 }`, `return switch k { ... }`). A body that declares no behaviour
(absent, empty, or only `pass`, `...`, a lone `raise`/`throw`, `todo!()`/`unimplemented!()`) exempts
its parameters. A function that wears a decorator or attribute, or is a method of a class that names
a base, is exempt too. Grammar node names are data here; the predicates below read that data, and
`rules/llm06_params.py` composes them with the signature roles.

READ_GRAMMARS covers the grammars LLM-06/dead-param runs on. Go, C and Zig are not modelled yet
(see the SUSPECTED_GAPS entries in tests/unit/test_roles_completeness.py).
"""

from __future__ import annotations

import re
from typing import NamedTuple

from topdown.core.ir.nodes import node_text
from topdown.core.models import ParsedBlock
from topdown.core.ts_node import TreeSitterNode

# `{name}` and `{name:?}` captures of a Rust format string; `{{` is an escaped brace, not a capture
INLINE_FORMAT_ARG = re.compile(r"(?<!\{)\{([A-Za-z_]\w*)(?=[:}])")


class DiscardForm(NamedTuple):
    """An assignment-like node whose target `_` discards its value field."""

    assignment: str
    target_field: str
    value_field: str


class ImplicitReturn(NamedTuple):
    """A body whose sole statement is its result (`-> T { name }`, `{ name }`), which reads.

    `return_field` None: the body always yields its sole statement (a closure has no return type).
    """

    statements: str
    body: str
    return_field: str | None


class ReadGrammar(NamedTuple):
    """One grammar's parameter-read data. An empty field means the grammar has no such form."""

    containers: frozenset[str]
    inert: frozenset[str] = frozenset()
    stub_statements: frozenset[str] = frozenset()
    stub_macros: frozenset[str] = frozenset()
    bare_holders: frozenset[str] = frozenset()
    member_fields: frozenset[tuple[str, str]] = frozenset()
    discard: DiscardForm | None = None
    class_types: frozenset[str] = frozenset()
    heritage_types: frozenset[str] = frozenset()
    wrapper_types: frozenset[str] = frozenset()
    attribute_siblings: frozenset[str] = frozenset()
    modifier_attribute: tuple[str, str] | None = None
    format_string_types: frozenset[str] = frozenset()
    implicit_returns: tuple[ImplicitReturn, ...] = ()
    branch_owners: frozenset[str] = frozenset()
    branch_wrappers: frozenset[str] = frozenset()


_TYPESCRIPT = ReadGrammar(
    containers=frozenset({"statement_block", "expression_statement"}),
    inert=frozenset({"string"}),
    stub_statements=frozenset({"throw_statement"}),
    bare_holders=frozenset({"expression_statement"}),
    discard=DiscardForm("assignment_expression", "left", "right"),
    class_types=frozenset({"class_declaration", "abstract_class_declaration", "class"}),
    heritage_types=frozenset({"class_heritage"}),
    attribute_siblings=frozenset({"decorator"}),
)

# Parameter-read data per supported grammar name (`tsx` and `javascript` share TypeScript's shape).
READ_GRAMMARS: dict[str, ReadGrammar] = {
    "python": ReadGrammar(
        containers=frozenset({"block", "expression_statement"}),
        inert=frozenset({"string"}),
        stub_statements=frozenset({"pass_statement", "raise_statement", "ellipsis"}),
        bare_holders=frozenset({"expression_statement", "delete_statement"}),
        member_fields=frozenset({("attribute", "attribute"), ("keyword_argument", "name")}),
        discard=DiscardForm("assignment", "left", "right"),
        class_types=frozenset({"class_definition"}),
        heritage_types=frozenset({"argument_list"}),
        wrapper_types=frozenset({"decorated_definition"}),
    ),
    "typescript": _TYPESCRIPT,
    "tsx": _TYPESCRIPT,
    "javascript": _TYPESCRIPT,
    "rust": ReadGrammar(
        containers=frozenset({"block", "expression_statement"}),
        inert=frozenset({"string_literal"}),
        stub_macros=frozenset({"todo", "unimplemented"}),
        bare_holders=frozenset({"expression_statement"}),
        member_fields=frozenset({("field_expression", "field")}),
        discard=DiscardForm("let_declaration", "pattern", "value"),
        attribute_siblings=frozenset({"attribute_item"}),
        format_string_types=frozenset({"string_literal"}),
    ),
    "swift": ReadGrammar(
        containers=frozenset({"function_body", "statements"}),
        inert=frozenset({"line_string_literal", "multi_line_string_literal"}),
        bare_holders=frozenset({"statements"}),
        member_fields=frozenset({("navigation_suffix", "suffix")}),
        discard=DiscardForm("assignment", "target", "result"),
        class_types=frozenset({"class_declaration"}),
        modifier_attribute=("modifiers", "attribute"),
        implicit_returns=(
            ImplicitReturn("statements", "function_body", "return_type"),
            ImplicitReturn("statements", "lambda_literal", None),
        ),
        branch_owners=frozenset({"if_statement", "switch_statement"}),
        branch_wrappers=frozenset({"switch_entry"}),
    ),
}


# [L0] Whether A Name Sits Where It Does Not Read The Value: Member Field, Statement, Or Discard
def is_non_read(block: ParsedBlock, node: TreeSitterNode, grammar: ReadGrammar) -> bool:
    parent = node.parent
    if parent is None:
        return False
    return (
        is_member_name(node, parent, grammar)
        or (parent.type in grammar.bare_holders and not yields_value(block, parent, grammar))
        or is_discard_value(block, node, parent, grammar)
    )


# [L1] Whether A Statement List's Only Statement Is The Value It Yields (A Body's Or A Branch's)
def yields_value(block: ParsedBlock, holder: TreeSitterNode, grammar: ReadGrammar) -> bool:
    current = holder
    while True:
        kids = [kid for kid in current.named_children if kid.type not in block.spec.comment_nodes]
        if len(kids) != 1:
            return False
        if is_body_result(current, grammar):
            return True
        chain = branch_chain(current, grammar)
        if chain is None or chain.parent is None:
            return False
        if chain.parent.type not in grammar.bare_holders:
            return True
        current = chain.parent


# [L2] Whether The Statement List Is A Function Or Closure Body Whose Result It Is
def is_body_result(holder: TreeSitterNode, grammar: ReadGrammar) -> bool:
    body = holder.parent
    if body is None or body.parent is None:
        return False
    return any(
        holder.type == rule.statements
        and body.type == rule.body
        and (
            rule.return_field is None
            or body.parent.child_by_field_name(rule.return_field) is not None
        )
        for rule in grammar.implicit_returns
    )


# [L2] The Outermost If Or Switch Whose Branch The Statement List Is (An Else-If Nests Under Its If)
def branch_chain(holder: TreeSitterNode, grammar: ReadGrammar) -> TreeSitterNode | None:
    owner = _branch_owner(holder, grammar)
    if owner is None:
        return None
    while owner.parent is not None and owner.parent.type in grammar.branch_owners:
        owner = owner.parent
    return owner


# [L3] The If Or Switch A Branch Statement List Belongs To (A Switch Case Wraps Its List), Or None
def _branch_owner(holder: TreeSitterNode, grammar: ReadGrammar) -> TreeSitterNode | None:
    owner = holder.parent
    if owner is not None and owner.type in grammar.branch_wrappers:
        owner = owner.parent
    if owner is None or owner.type not in grammar.branch_owners:
        return None
    return owner


# [L0] Identifiers Captured Inline By Format-String Literals Inside Macro Calls (`format!("{x}")`)
def inline_format_names(block: ParsedBlock, body: TreeSitterNode, grammar: ReadGrammar) -> set[str]:
    names: set[str] = set()
    pending = [body]
    while pending:
        node = pending.pop()
        pending.extend(node.named_children)
        if node.type not in grammar.format_string_types or not _inside_macro(node):
            continue
        names.update(INLINE_FORMAT_ARG.findall(node_text(block.source_bytes, node)))
    return names


# [L3] Whether A Node Sits Inside A Macro Invocation's Token Tree
def _inside_macro(node: TreeSitterNode) -> bool:
    parent = node.parent
    while parent is not None:
        if parent.type == "macro_invocation":
            return True
        parent = parent.parent
    return False


# [L0] Whether A Body Declares No Behaviour: Only Stub Markers, Inert Literals, Or Nothing At All
def is_stub_body(block: ParsedBlock, body: TreeSitterNode, grammar: ReadGrammar) -> bool:
    if body.type not in grammar.containers:
        return False
    return not has_code(block, body, grammar)


# [L1] Whether The Name Is A Member Field Of Its Parent (`obj.name`, `f(name=1)`)
def is_member_name(node: TreeSitterNode, parent: TreeSitterNode, grammar: ReadGrammar) -> bool:
    return any(
        parent.type == parent_type and same_node(parent.child_by_field_name(field_name), node)
        for parent_type, field_name in grammar.member_fields
    )


# [L1] Whether The Name Is The Value Of A Discard (`_ = name`, `let _ = name`)
def is_discard_value(
    block: ParsedBlock, node: TreeSitterNode, parent: TreeSitterNode, grammar: ReadGrammar
) -> bool:
    form = grammar.discard
    if form is None or parent.type != form.assignment:
        return False
    target = parent.child_by_field_name(form.target_field)
    return (
        target is not None
        and node_text(block.source_bytes, target) == "_"
        and same_node(parent.child_by_field_name(form.value_field), node)
    )


# [L1] Whether A Container Holds A Statement Other Than Inert Literals, Comments, Or Stub Markers
def has_code(block: ParsedBlock, container: TreeSitterNode, grammar: ReadGrammar) -> bool:
    pending = list(container.named_children)
    while pending:
        kid = pending.pop()
        if kid.type in block.spec.comment_nodes or kid.type in grammar.inert:
            continue
        if is_stub_marker(block, kid, grammar):
            continue
        if kid.type not in grammar.containers:
            return True
        pending.extend(kid.named_children)
    return False


# [L2] Whether One Statement Is A Stub Marker: pass, `...`, a lone raise/throw, todo!/unimplemented
def is_stub_marker(block: ParsedBlock, kid: TreeSitterNode, grammar: ReadGrammar) -> bool:
    if kid.type in grammar.stub_statements:
        return True
    return kid.type == "macro_invocation" and macro_name(block, kid) in grammar.stub_macros


# [L3] The Macro Name Of A Rust Macro Invocation (`todo` in `todo!()`), Empty When Absent
def macro_name(block: ParsedBlock, node: TreeSitterNode) -> str:
    macro = node.child_by_field_name("macro")
    return "" if macro is None else node_text(block.source_bytes, macro)


# [L3] Whether Two Nodes Are The Same Node: Same Type And Byte Span
def same_node(candidate: TreeSitterNode | None, node: TreeSitterNode) -> bool:
    return (
        candidate is not None
        and candidate.type == node.type
        and candidate.start_byte == node.start_byte
        and candidate.end_byte == node.end_byte
    )
