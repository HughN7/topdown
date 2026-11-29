"""LLM-05: rule-gaming shapes (split-by-suffix function names, statements packed onto one line)."""

from __future__ import annotations

import re
from collections.abc import Iterator

from topdown.core.models import (
    GAMING_NAME_PATTERN,
    FnKey,
    FunctionEntry,
    ParsedBlock,
    RuleOutcome,
    RuleSpec,
    Violation,
)
from topdown.core.roles.statements import (
    ATTRIBUTE_MACRO,
    BLOCK_OPENER,
    CONDITIONAL_STATEMENT,
    DECLARATION_STATEMENT,
    ELSE_BRANCH,
    FORMATTER_INLINE_IF_OK,
    FORMATTER_OPEN_CALL,
    FUNCTION_BODY,
    JUMP_STATEMENT,
    MACRO_BLOCK,
    MACRO_CALL,
    MACRO_ERROR_OPEN,
    PAYLOAD_CAPTURE,
    STATEMENT,
    STATEMENT_SEQUENCE,
)
from topdown.core.rules.rule_types import PlainBlockRule
from topdown.core.ts_node import TreeSitterNode

MAX_SPLIT_BODY_LINES = 5
CODE_PUNCTUATION = "{}()[];,"
PACKED_STATEMENTS = (
    "Multiple statements packed onto one line -> format with one statement per line."
)
INLINE_BODY = "Inline conditional body on its condition's line -> put the body on its own line."


# [L0] LLM-05/gaming-name: A Helper-Suffixed Function With One Caller And A Tiny Body
def check_gaming_names(block: ParsedBlock) -> RuleOutcome:
    entries = (*block.top_functions, *block.member_functions)
    suspects = [entry for entry in entries if GAMING_NAME_PATTERN.search(entry.name)]
    if not suspects:
        return RuleOutcome((), frozenset())
    sites = _call_sites(block, {entry.name for entry in suspects})
    found = [
        Violation(
            block.file_path,
            entry.start_line,
            "LLM-05",
            f"Function '{entry.name}' looks like a rule-gaming split "
            "-> rename by domain responsibility or inline.",
            category="gaming-name",
        )
        for entry in suspects
        if _is_mechanical_split(block, entry, entries, sites)
    ]
    return RuleOutcome(tuple(found), frozenset())


# [L1] Exactly One Calling Function In The File, And A Body Of At Most Five Code Lines
def _is_mechanical_split(
    block: ParsedBlock,
    entry: FunctionEntry,
    entries: tuple[FunctionEntry, ...],
    sites: dict[str, list[int]],
) -> bool:
    callers = {_enclosing_key(entries, offset) for offset in sites.get(entry.name, [])}
    callers.discard((entry.name, entry.start_line))
    return len(callers) == 1 and _body_code_lines(block, entry) <= MAX_SPLIT_BODY_LINES


# [L2] Start Bytes Of Each Call, Keyed By The Callee's Last Name, For The Given Names
def _call_sites(block: ParsedBlock, names: set[str]) -> dict[str, list[int]]:
    sites: dict[str, list[int]] = {}
    for node in _named_nodes(block.root_node):
        if node.type not in block.spec.call_nodes:
            continue
        callee = _callee_name(node, block.source_bytes)
        if callee in names:
            sites.setdefault(callee, []).append(node.start_byte)
    return sites


# [L2] Key Of The Innermost Function Entry Holding A Byte Offset (None At Module Level)
def _enclosing_key(entries: tuple[FunctionEntry, ...], offset: int) -> FnKey | None:
    holders = [entry for entry in entries if entry.node.start_byte <= offset < entry.node.end_byte]
    if not holders:
        return None
    inner = max(holders, key=lambda entry: entry.node.start_byte)
    return (inner.name, inner.start_line)


# [L2] Code Lines Of A Function Body: Blank, Comment-Only And Punctuation-Only Lines Excluded
def _body_code_lines(block: ParsedBlock, entry: FunctionEntry) -> int:
    body = entry.node.child_by_field_name("body")
    root = body if body is not None else entry.node
    text = _code_text(block, root)
    return sum(1 for line in text.splitlines() if _is_code_line(line))


# [L3] Body Source With Every Comment Node Blanked (Line Breaks Kept), Decoded
def _code_text(block: ParsedBlock, root: TreeSitterNode) -> str:
    origin = root.start_byte
    source = bytearray(block.source_bytes[origin : root.end_byte])
    stack = [root]
    while stack:
        node = stack.pop()
        stack.extend(node.named_children)
        if node.type not in block.spec.comment_nodes:
            continue
        span = slice(node.start_byte - origin, node.end_byte - origin)
        source[span] = re.sub(rb"[^\r\n]", b" ", bytes(source[span]))
    return source.decode("utf-8", errors="replace")


# [L0] LLM-05/line-packing: Two Statements, Or An Inline Conditional Body, On One Line
def check_line_packing(block: ParsedBlock) -> RuleOutcome:
    sequences = STATEMENT_SEQUENCE.get(block.spec.name, frozenset())
    conditionals = CONDITIONAL_STATEMENT.get(block.spec.name, frozenset())
    nodes = list(_named_nodes(block.root_node))
    packed = {
        line for node in nodes if node.type in sequences for line in _shared_lines(node, block)
    }
    inline = {
        line
        for node in nodes
        if node.type in conditionals
        for line in _inline_body_lines(node, conditionals, block)
    }
    found = [_packing(block, line, PACKED_STATEMENTS) for line in sorted(packed)]
    found += [_packing(block, line, INLINE_BODY) for line in sorted(inline - packed)]
    return RuleOutcome(tuple(found), frozenset())


# [L1] Lines Of Inline Bodies Of One Conditional Clause (Not Braced, Not Another Clause, Not A Jump)
def _inline_body_lines(
    clause: TreeSitterNode, conditionals: frozenset[str], block: ParsedBlock
) -> list[int]:
    jumps = JUMP_STATEMENT.get(block.spec.name, frozenset())
    captures = PAYLOAD_CAPTURE.get(block.spec.name, frozenset())
    branches = ELSE_BRANCH.get(block.spec.name, frozenset())
    condition = clause.child_by_field_name("condition")
    if condition is None:
        anchor, bodies = clause.start_point[0] + 1, list(clause.named_children)
    else:
        anchor = condition.end_point[0] + 1
        bodies = [
            child for child in clause.named_children if child.start_byte >= condition.end_byte
        ]
    lines = [
        body.start_point[0] + 1
        for body in bodies
        if body.type not in conditionals
        and body.type not in branches
        and body.type not in captures
        and body.type not in block.spec.comment_nodes
        and body.start_point[0] + 1 == anchor
        and not _braced(body, block.source_bytes)
        and not _is_single_jump(body, jumps)
        and not _is_formatter_open_call(body, block)
    ]
    if lines and _is_exempt_clause(clause, anchor, block):
        return []
    return lines


# [L2] A Clause Whose Inline Body Is Not Packing: Its Condition Line Opens A Braced Block That Runs
# Past It ("label: {", "|v| {", not a literal's "{"), Or It Is A Single-Line Conditional In A
# Language Whose Formatter Keeps That Form
def _is_exempt_clause(clause: TreeSitterNode, anchor: int, block: ParsedBlock) -> bool:
    single_line = clause.start_point[0] == clause.end_point[0]
    if single_line and block.spec.name in FORMATTER_INLINE_IF_OK:
        return True
    return _opens_block_on(clause, anchor, block)


# [L3] Whether The Clause Opens A Braced Block On The Anchor Line That Runs Past It. The Else
# Branch Is Searched No Further: Its Block Belongs To The Branch, So It Does Not Exempt The Body
def _opens_block_on(clause: TreeSitterNode, anchor: int, block: ParsedBlock) -> bool:
    openers = BLOCK_OPENER.get(block.spec.name, frozenset())
    branches = ELSE_BRANCH.get(block.spec.name, frozenset())
    stack = list(clause.named_children)
    while stack:
        node = stack.pop()
        if node.type in branches:
            continue
        if (
            node.type in openers
            and node.start_point[0] + 1 == anchor
            and node.end_point[0] + 1 > anchor
        ):
            return True
        stack.extend(node.named_children)
    return False


# [L3] A Body That Is Exactly One Jump, Bare Or As The Only Statement Of A Wrapper (Python's block)
def _is_single_jump(body: TreeSitterNode, jumps: frozenset[str]) -> bool:
    if body.type in jumps:
        return True
    inner = body.named_children
    return len(inner) == 1 and inner[0].type in jumps


# [L2] A Call In The Body That Opens On The Body's Line And Continues Below (zig fmt's form)
def _is_formatter_open_call(body: TreeSitterNode, block: ParsedBlock) -> bool:
    calls = FORMATTER_OPEN_CALL.get(block.spec.name, frozenset())
    line = body.start_point[0]
    return any(
        node.type in calls and node.start_point[0] == line and node.end_point[0] > line
        for node in _named_nodes(body)
    )


# [L1] Start Lines Shared By Two Consecutive Statements Of One Sequence (Both Begin There)
def _shared_lines(container: TreeSitterNode, block: ParsedBlock) -> list[int]:
    statements = STATEMENT.get(block.spec.name, frozenset())
    kids = [child for child in container.named_children if child.type in statements]
    return [
        cur.start_point[0] + 1
        for prev, cur in zip(kids, kids[1:])
        if cur.start_point[0] == prev.start_point[0]
        and not _is_macro_invocation(prev, cur, block)
        and not _is_attribute_declaration(prev, cur, block)
        and not _opens_nested_block(prev, cur, container, block)
        and not _is_unparsed_macro_split(cur, container, block)
    ]


# [L3] Two Declarations On The Line That Opens A Nested Block ("{ u32 x; u8 y = f(x);" In A Body):
# The Block Opener Makes Them One Declaration Group, Not Packed Statements
def _opens_nested_block(
    prev: TreeSitterNode, cur: TreeSitterNode, container: TreeSitterNode, block: ParsedBlock
) -> bool:
    language = block.spec.name
    declarations = DECLARATION_STATEMENT.get(language, frozenset())
    owners = FUNCTION_BODY.get(language, frozenset())
    parent = container.parent
    return (
        container.type in BLOCK_OPENER.get(language, frozenset())
        and container.start_point[0] == cur.start_point[0]
        and parent is not None
        and parent.type not in owners
        and {prev.type, cur.type} <= declarations
    )


# [L2] A Statement Split Out Of An Unparsed Macro Call That Opens On Its Line ("NAME(do { } while")
def _is_unparsed_macro_split(
    cur: TreeSitterNode, container: TreeSitterNode, block: ParsedBlock
) -> bool:
    pattern = MACRO_ERROR_OPEN.get(block.spec.name)
    if pattern is None:
        return False
    line = cur.start_point[0]
    return any(
        child.type == "ERROR"
        and child.start_point[0] == line
        and child.start_byte < cur.start_byte
        and re.match(pattern, _node_text(child, block.source_bytes)) is not None
        for child in container.named_children
    )


# [L3] Decoded Source Text Of One Node
def _node_text(node: TreeSitterNode, source: bytes) -> str:
    return source[node.start_byte : node.end_byte].decode("utf-8", errors="replace")


# [L3] Two Statements On A Declaration Line That Holds An Attribute Or Macro Token (C "__aligned")
def _is_attribute_declaration(
    first: TreeSitterNode, second: TreeSitterNode, block: ParsedBlock
) -> bool:
    language = block.spec.name
    declarations = DECLARATION_STATEMENT.get(language, frozenset())
    pattern = ATTRIBUTE_MACRO.get(language)
    if pattern is None or {first.type, second.type}.isdisjoint(declarations):
        return False
    return re.search(pattern, block.raw_lines[first.start_point[0]]) is not None


# [L3] A Macro Invocation And The Block After It: An Unterminated Call Statement, Then A Block
def _is_macro_invocation(
    call: TreeSitterNode, follower: TreeSitterNode, block: ParsedBlock
) -> bool:
    language = block.spec.name
    if call.type not in MACRO_CALL.get(language, frozenset()):
        return False
    if follower.type not in MACRO_BLOCK.get(language, frozenset()):
        return False
    # C statements end in ';', so a call statement without one is the macro form NAME(args) {...}.
    return block.source_bytes[call.end_byte - 1 : call.end_byte] != b";"


# [L3] A Node Whose Source Opens With A Brace, So It Is A Braced Block Rather Than Inline
def _braced(node: TreeSitterNode, source: bytes) -> bool:
    return source[node.start_byte : node.start_byte + 1] == b"{"


# [L3] Last Name Segment Of A Call's Callee ("self.helper" -> "helper", "Self::helper" -> "helper")
def _callee_name(call: TreeSitterNode, source: bytes) -> str:
    callee = call.child_by_field_name("function")
    if callee is None and call.named_children:
        callee = call.named_children[0]
    if callee is None:
        return ""
    text = source[callee.start_byte : callee.end_byte].decode("utf-8", errors="replace")
    return re.split(r"[.:>]", text)[-1].strip()


# [L3] A Source Line That Holds Code: Not Blank, Not Only Punctuation (Comments Already Blanked)
def _is_code_line(line: str) -> bool:
    return bool(line.strip().strip(CODE_PUNCTUATION))


# [L3] Every Named Node Under A Root, Depth First
def _named_nodes(root: TreeSitterNode) -> Iterator[TreeSitterNode]:
    stack = [root]
    while stack:
        node = stack.pop()
        yield node
        stack.extend(node.named_children)


# [L3] Build A Categorised LLM-05 Packing Violation
def _packing(block: ParsedBlock, line: int, message: str) -> Violation:
    return Violation(block.file_path, line, "LLM-05", message, category="line-packing")


BLOCK_RULES: tuple[PlainBlockRule, ...] = (
    PlainBlockRule(RuleSpec("LLM-05", "gaming-name"), check_gaming_names),
    PlainBlockRule(RuleSpec("LLM-05", "line-packing"), check_line_packing),
)
