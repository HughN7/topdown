"""CANON-03/arity counting: free receiver and ambient params; Python keyword-only form."""

from __future__ import annotations

import re
from typing import NamedTuple

from topdown.core.ir.c_declarators import c_function_parts
from topdown.core.ir.zig_nodes import zig_is_type_parameter, zig_parameters
from topdown.core.lang_adapters import LanguageAdapter
from topdown.core.models import FunctionEntry, ParsedBlock
from topdown.core.roles.arity_escape import CALLER_CONTEXT_PARAM
from topdown.core.roles.callbacks import NAME_NODES
from topdown.core.rules.canon03_walk import line_of, text_of
from topdown.core.ts_node import TreeSitterNode

MAX_AMBIENT_FREE = 2
PY_KEYWORD_STARTERS = frozenset({"keyword_separator", "list_splat_pattern"})
RECEIVER_NAMES = frozenset({"self", "cls", "this"})
DECLARED_NAME_FIELDS = ("name", "pattern")
SPLAT_PATTERNS = frozenset({"list_splat_pattern", "dictionary_splat_pattern"})
NAME_PATTERN = re.compile(r"\s*(?:mut\s+|ref\s+)?([A-Za-z_]\w*)")
CALLER_DEFAULT_PATTERN = re.compile(r"\s*=\s*(#\w+)")
CALLER_DEFAULT_WINDOW = 64


class ArityCount(NamedTuple):
    """Positional and total parameter counts of one function."""

    positional: int
    total: int


# [L0] Counted Parameters: Receiver Free, Two Ambient Free, Then The Language Count
def counted_params(
    block: ParsedBlock, entry: FunctionEntry, adapter: LanguageAdapter
) -> ArityCount:
    params = _parameter_nodes(block, entry.node)
    kept = _kept_params(block, params, adapter.ambient_params)
    return _language_count(block, kept)


# [L0] (Name, Line) Of Each Named Parameter; Swift Gives The Internal Name, Not The Label
def parameter_names(block: ParsedBlock, fn_node: TreeSitterNode) -> tuple[tuple[str, int], ...]:
    found: list[tuple[str, int]] = []
    for param in _parameter_nodes(block, fn_node):
        declared = _declared_name(param)
        if declared is not None:
            found.append((text_of(block, declared), line_of(declared)))
    return tuple(found)


# [L2] The Identifier A Parameter Declares: A Bare Name, Its `name`/`pattern` Field, Or A Splat's
def _declared_name(param: TreeSitterNode) -> TreeSitterNode | None:
    if param.type in NAME_NODES:
        return param
    for field_name in DECLARED_NAME_FIELDS:
        declared = param.child_by_field_name(field_name)
        if declared is not None and declared.type in NAME_NODES:
            return declared
    return _splat_name(param)


# [L3] The Name Inside A Python `*args` / `**kwargs` Capture, Also Under A Typed Parameter
def _splat_name(param: TreeSitterNode) -> TreeSitterNode | None:
    node: TreeSitterNode | None = param
    while node is not None:
        head = next(
            (
                kid
                for kid in node.named_children
                if kid.type in NAME_NODES or kid.type in SPLAT_PATTERNS
            ),
            None,
        )
        if head is None or head.type in NAME_NODES:
            return head
        node = head
    return None


# [L1] Direct Parameter Nodes Of A Function (comments excluded)
def _parameter_nodes(block: ParsedBlock, fn_node: TreeSitterNode) -> list[TreeSitterNode]:
    single = fn_node.child_by_field_name("parameter")
    if single is not None:
        return [single]
    container = (
        fn_node.child_by_field_name("parameters")
        or c_function_parts(fn_node)[1]
        or zig_parameters(fn_node)
    )
    parent = container if container is not None else fn_node
    skip = block.spec.comment_nodes
    wanted = [kid for kid in parent.named_children if kid.type not in skip]
    if _is_void_list(block, wanted):
        return []
    if container is None:
        return [kid for kid in wanted if kid.type == "parameter"]
    if block.spec.name == "zig":
        return [kid for kid in wanted if not zig_is_type_parameter(kid)]
    return wanted


# [L3] C `(void)`: One Nameless `void` Parameter Declares No Parameters
def _is_void_list(block: ParsedBlock, params: list[TreeSitterNode]) -> bool:
    if block.spec.name != "c" or len(params) != 1:
        return False
    return (
        params[0].child_by_field_name("declarator") is None and text_of(block, params[0]) == "void"
    )


# [L1] Drop The Receiver, Caller-Context Params, And The First Two Ambient Parameters (Cost 0;
# Further Ambient Ones Count)
def _kept_params(
    block: ParsedBlock, params: list[TreeSitterNode], ambient: frozenset[str]
) -> list[TreeSitterNode]:
    names: list[str] = []
    for param in params:
        match = NAME_PATTERN.match(text_of(block, param))
        names.append(match.group(1) if match else "")
    receivers = {
        index for index, param in enumerate(params) if _is_receiver(param.type, index, names[index])
    }
    ambient_indexes = [index for index, name in enumerate(names) if name in ambient]
    caller_context = {
        index for index, param in enumerate(params) if _is_caller_context(block, param)
    }
    free = receivers | set(ambient_indexes[:MAX_AMBIENT_FREE]) | caller_context
    return [param for index, param in enumerate(params) if index not in free]


# [L3] Whether A Parameter Defaults To The Caller's Location (role CALLER_CONTEXT_PARAM, Swift
# `fileID: StaticString = #fileID`): the compiler supplies it, so it is not a count the author made
def _is_caller_context(block: ParsedBlock, param: TreeSitterNode) -> bool:
    literals = CALLER_CONTEXT_PARAM.get(block.spec.name, frozenset())
    if not literals:
        return False
    default = param.child_by_field_name("default_value")
    if default is not None:
        return text_of(block, default).strip() in literals
    # tree-sitter-swift can leave `= #file` beside a parameter (on the function node) when a
    # preceding attribute misparses; the source spelling still follows the parameter
    following = block.source_bytes[param.end_byte : param.end_byte + CALLER_DEFAULT_WINDOW]
    match = CALLER_DEFAULT_PATTERN.match(following.decode("utf-8", "replace"))
    return match is not None and match.group(1) in literals


# [L3] Whether A Parameter Is The Receiver: Rust self_parameter, or a leading self/cls/this
def _is_receiver(param_type: str, index: int, name: str) -> bool:
    if param_type == "self_parameter":
        return True
    return index == 0 and name in RECEIVER_NAMES


# [L1] Positional/Total Counts For The Remaining Parameters, By Language Shape
def _language_count(block: ParsedBlock, params: list[TreeSitterNode]) -> ArityCount:
    if block.spec.name == "python":
        return _count_python(params)
    if block.spec.name == "swift":
        return ArityCount(_swift_unlabeled_count(block, params), len(params))
    if block.spec.name == "go":
        return _uniform(_go_name_count(params))
    return _uniform(len(params))


# [L3] Same Count For Positional And Total
def _uniform(size: int) -> ArityCount:
    return ArityCount(size, size)


# [L2] Python Counts Honoring `*`, `*args`, `/`, and **kwargs; Keyword-Only Params Count Nowhere
# A keyword-only param is named at each call site, so it has no positional hazard; it is the
# remedy the python adapter's arity_remedy advises for the positional limit. It counts toward
# neither limit.
def _count_python(params: list[TreeSitterNode]) -> ArityCount:
    positional = 0
    keyword_mode = False
    for param in params:
        if _is_python_ignored(param):
            continue
        if _starts_keywords(param):
            keyword_mode = True
            continue
        if not keyword_mode:
            positional += 1
    return ArityCount(positional, positional)


# [L3] Swift Parameters Whose External Argument Label Is `_` (`_ x: Int`), Counted
def _swift_unlabeled_count(block: ParsedBlock, params: list[TreeSitterNode]) -> int:
    unlabeled = 0
    for param in params:
        first = next((kid for kid in param.named_children if kid.type == "simple_identifier"), None)
        if first is not None and text_of(block, first) == "_":
            unlabeled += 1
    return unlabeled


# [L3] Parameters that never count: `/` marker and `**kwargs` captures
def _is_python_ignored(param: TreeSitterNode) -> bool:
    if param.type in {"positional_separator", "dictionary_splat_pattern"}:
        return True
    return param.type == "typed_parameter" and any(
        kid.type == "dictionary_splat_pattern" for kid in param.named_children
    )


# [L3] Whether A Python parameter is a bare `*` or a `*args` capture (typed or not)
def _starts_keywords(param: TreeSitterNode) -> bool:
    if param.type in PY_KEYWORD_STARTERS:
        return True
    return param.type == "typed_parameter" and any(
        kid.type == "list_splat_pattern" for kid in param.named_children
    )


# [L3] Names The Go Parameters Bind In Total: `a, b int` binds two; no name still binds one
def _go_name_count(params: list[TreeSitterNode]) -> int:
    total = 0
    for param in params:
        identifiers = [kid for kid in param.named_children if kid.type == "identifier"]
        total += max(1, len(identifiers))
    return total
