"""STATEMENT role for LLM-05/line-packing: the node types that are one statement, per language.

Tables, all data (pure, no logic), keyed by the language spec name:

- ``STATEMENT``: node types that are one statement. Comments, attributes and a bare ``;``
  (``empty_statement``) are not listed, so ``unsafe { f() };`` holds one statement.
- ``STATEMENT_SEQUENCE``: nodes whose direct named children are an ordered statement sequence
  (a block, a module, a switch case). Two consecutive statements that begin on one line are packed.
- ``CONDITIONAL_STATEMENT``: if-like clauses whose body may sit on the condition's line
  (``if (x) return;``). Languages that require braces around every body list none.
- ``ELSE_BRANCH``: the else branch node of an if-like clause. The branch is a clause of its own, so
  a block it opens on the condition's line does not exempt the consequence (``if (f) g(); else {``
  still packs ``g();``), and the branch is never an inline body itself.
- ``JUMP_STATEMENT``: the jumps (return, break, continue, goto, throw) that make a single-jump
  inline guard. Such a body is not line-packing in any language.
- ``MACRO_CALL`` / ``MACRO_BLOCK``: a call statement and the block that follows it on one line
  (C ``NAME(args) { ... }``). Such a pair is one macro invocation, not two packed statements.
- ``BLOCK_OPENER``: the braced block node types. A condition line opens a block when one of these
  starts on it and runs past it (``if (x) lbl: {``). Python's suite is not braced, so it lists none.
- ``PAYLOAD_CAPTURE``: nodes that bind a capture (Zig ``|v|``). A capture is not a body, so a line
  holding only a capture is not an inline conditional body.
- ``FORMATTER_INLINE_IF_OK``: languages whose formatter keeps a single-line ``if (c) stmt;``. That
  is canonical output, so such a clause is not packing.
- ``DECLARATION_STATEMENT`` / ``ATTRIBUTE_MACRO``: the declaration node types, and the token pattern
  of the compiler attributes or macros that decorate a declaration (C ``__aligned(8)``, ``__init``).
  A declaration line holding such a token is one declaration, not packed statements.
- ``FORMATTER_OPEN_CALL``: call node types that zig fmt keeps on the condition's line when the
  call's argument list continues on the following lines (``if (c) f(``, the arguments, ``);``).
- ``FUNCTION_BODY``: the parent node types whose block is a function body, not a nested block. A
  nested block's declarations on its opener's line are a declaration group, not packing.
- ``MACRO_ERROR_OPEN``: the pattern of the text that opens an unparsed macro call (C
  ``NAME(``). tree-sitter-c leaves a macro whose argument is a statement expression
  (``NAME(do { } while (0));``) as an ERROR node, then parses its pieces as statements on one line.

A language absent from a table is never flagged for that fact.
"""

from __future__ import annotations

_JS_STATEMENTS = frozenset(
    {
        "expression_statement",
        "lexical_declaration",
        "variable_declaration",
        "return_statement",
        "if_statement",
        "for_statement",
        "for_in_statement",
        "while_statement",
        "do_statement",
        "switch_statement",
        "try_statement",
        "throw_statement",
        "break_statement",
        "continue_statement",
        "labeled_statement",
        "debugger_statement",
        "with_statement",
        "function_declaration",
        "generator_function_declaration",
        "class_declaration",
        "import_statement",
        "export_statement",
    }
)
_TS_DECLARATIONS = frozenset(
    {
        "abstract_class_declaration",
        "ambient_declaration",
        "enum_declaration",
        "interface_declaration",
        "type_alias_declaration",
    }
)
_JS_SEQUENCES = frozenset({"program", "statement_block", "switch_case", "switch_default"})
_JS_CONDITIONALS = frozenset({"if_statement", "else_clause"})

_PYTHON_STATEMENTS = frozenset(
    {
        "expression_statement",
        "return_statement",
        "pass_statement",
        "break_statement",
        "continue_statement",
        "raise_statement",
        "assert_statement",
        "global_statement",
        "nonlocal_statement",
        "delete_statement",
        "import_statement",
        "import_from_statement",
        "future_import_statement",
        "if_statement",
        "for_statement",
        "while_statement",
        "try_statement",
        "with_statement",
        "function_definition",
        "class_definition",
        "decorated_definition",
        "match_statement",
        "type_alias_statement",
    }
)

_RUST_STATEMENTS = frozenset(
    {
        "expression_statement",
        "let_declaration",
        "const_item",
        "static_item",
        "type_item",
        "struct_item",
        "enum_item",
        "union_item",
        "function_item",
        "impl_item",
        "trait_item",
        "mod_item",
        "use_declaration",
        "extern_crate_declaration",
        "macro_definition",
    }
)

# Swift statements and class members are bare nodes (no expression_statement wrapper), so the
# expression kinds a `statements` or `source_file` child can be are listed too.
_SWIFT_STATEMENTS = frozenset(
    {
        "property_declaration",
        "function_declaration",
        "init_declaration",
        "deinit_declaration",
        "subscript_declaration",
        "class_declaration",
        "protocol_declaration",
        "protocol_function_declaration",
        "typealias_declaration",
        "import_declaration",
        "enum_entry",
        "assignment",
        "call_expression",
        "control_transfer_statement",
        "if_statement",
        "guard_statement",
        "for_statement",
        "while_statement",
        "repeat_while_statement",
        "do_statement",
        "switch_statement",
        "defer_statement",
        "simple_identifier",
        "navigation_expression",
        "additive_expression",
        "multiplicative_expression",
        "comparison_expression",
        "equality_expression",
        "conjunction_expression",
        "disjunction_expression",
        "bitwise_operation",
        "prefix_expression",
        "postfix_expression",
        "ternary_expression",
        "try_expression",
        "await_expression",
        "lambda_literal",
    }
)

_GO_STATEMENTS = frozenset(
    {
        "expression_statement",
        "short_var_declaration",
        "assignment_statement",
        "inc_statement",
        "dec_statement",
        "return_statement",
        "if_statement",
        "for_statement",
        "expression_switch_statement",
        "type_switch_statement",
        "select_statement",
        "go_statement",
        "defer_statement",
        "var_declaration",
        "const_declaration",
        "type_declaration",
        "labeled_statement",
        "send_statement",
        "break_statement",
        "continue_statement",
        "goto_statement",
        "fallthrough_statement",
        "function_declaration",
        "method_declaration",
        "import_declaration",
    }
)

_C_STATEMENTS = frozenset(
    {
        "expression_statement",
        "declaration",
        "type_definition",
        "function_definition",
        "return_statement",
        "if_statement",
        "for_statement",
        "while_statement",
        "do_statement",
        "switch_statement",
        "break_statement",
        "continue_statement",
        "goto_statement",
        "labeled_statement",
        "compound_statement",
        "case_statement",
    }
)

_ZIG_STATEMENTS = frozenset(
    {
        "expression_statement",
        "variable_declaration",
        "defer_statement",
        "errdefer_statement",
        "if_statement",
        "for_statement",
        "while_statement",
        "comptime_declaration",
        "function_declaration",
        "test_declaration",
    }
)

_JS_JUMPS = frozenset(
    {"return_statement", "break_statement", "continue_statement", "throw_statement"}
)
_C_JUMPS = frozenset(
    {"return_statement", "break_statement", "continue_statement", "goto_statement"}
)
_ZIG_JUMPS = frozenset({"return_expression", "break_expression", "continue_expression"})

STATEMENT: dict[str, frozenset[str]] = {
    "python": _PYTHON_STATEMENTS,
    "typescript": _JS_STATEMENTS | _TS_DECLARATIONS,
    "tsx": _JS_STATEMENTS | _TS_DECLARATIONS,
    "javascript": _JS_STATEMENTS,
    "rust": _RUST_STATEMENTS,
    "swift": _SWIFT_STATEMENTS,
    "go": _GO_STATEMENTS,
    "c": _C_STATEMENTS,
    "zig": _ZIG_STATEMENTS,
}

STATEMENT_SEQUENCE: dict[str, frozenset[str]] = {
    "python": frozenset({"module", "block"}),
    "typescript": _JS_SEQUENCES,
    "tsx": _JS_SEQUENCES,
    "javascript": _JS_SEQUENCES,
    "rust": frozenset({"source_file", "block", "declaration_list"}),
    "swift": frozenset(
        {"source_file", "statements", "class_body", "enum_class_body", "protocol_body"}
    ),
    "go": frozenset({"source_file", "statement_list"}),
    "c": frozenset({"translation_unit", "compound_statement", "case_statement"}),
    "zig": frozenset({"source_file", "block"}),
}

CONDITIONAL_STATEMENT: dict[str, frozenset[str]] = {
    "python": frozenset({"if_statement", "elif_clause", "else_clause"}),
    "typescript": _JS_CONDITIONALS,
    "tsx": _JS_CONDITIONALS,
    "javascript": _JS_CONDITIONALS,
    "c": _JS_CONDITIONALS,
    "zig": frozenset({"if_statement"}),
}

# The else branch of an if-like clause (tree-sitter names it else_clause in every grammar listed).
# Zig's else is a child of its if_statement, so it is an inline-body candidate unless listed here.
ELSE_BRANCH: dict[str, frozenset[str]] = {
    "python": frozenset({"else_clause"}),
    "typescript": frozenset({"else_clause"}),
    "tsx": frozenset({"else_clause"}),
    "javascript": frozenset({"else_clause"}),
    "c": frozenset({"else_clause"}),
    "zig": frozenset({"else_clause"}),
}

# Python has no throw statement; ``raise`` is its throw. Swift's control_transfer_statement covers
# return, throw, break and continue in one node. Rust and Zig jumps are expressions.
JUMP_STATEMENT: dict[str, frozenset[str]] = {
    "python": frozenset(
        {"return_statement", "break_statement", "continue_statement", "raise_statement"}
    ),
    "typescript": _JS_JUMPS,
    "tsx": _JS_JUMPS,
    "javascript": _JS_JUMPS,
    "rust": frozenset({"return_expression", "break_expression", "continue_expression"}),
    "swift": frozenset({"control_transfer_statement"}),
    "go": _C_JUMPS,
    "c": _C_JUMPS,
    "zig": _ZIG_JUMPS,
}

# C macro invocation ``NAME(args) { ... }``: tree-sitter-c has no macro grammar, so the call parses
# as an expression_statement that lacks its ';', followed by a compound_statement on the same line.
MACRO_CALL: dict[str, frozenset[str]] = {"c": frozenset({"expression_statement"})}
MACRO_BLOCK: dict[str, frozenset[str]] = {"c": frozenset({"compound_statement"})}

# A ``{`` that opens a block. Zig's ``.{`` and a dict's ``{`` are literals, not blocks, so they are
# absent from the node types that open one.
BLOCK_OPENER: dict[str, frozenset[str]] = {
    "typescript": frozenset({"statement_block"}),
    "tsx": frozenset({"statement_block"}),
    "javascript": frozenset({"statement_block"}),
    "c": frozenset({"compound_statement"}),
    "zig": frozenset({"block"}),
}

# Zig binds an optional value or error with a payload capture: ``if (x) |v| {``. The capture names
# a value rather than holding a body, so it does not make its line an inline conditional body.
PAYLOAD_CAPTURE: dict[str, frozenset[str]] = {"zig": frozenset({"payload"})}

# zig fmt keeps a single-line ``if (c) stmt;`` on one line, so that form is canonical output.
FORMATTER_INLINE_IF_OK: frozenset[str] = frozenset({"zig"})

# C kernel code decorates declarations with attribute or macro tokens (``__aligned(8)``,
# ``__init``). tree-sitter-c splits such a declaration into a declaration plus a trailing statement
# on one line, so the pair is one declaration.
DECLARATION_STATEMENT: dict[str, frozenset[str]] = {"c": frozenset({"declaration"})}
ATTRIBUTE_MACRO: dict[str, str] = {"c": r"\b__\w+"}

# zig fmt keeps ``if (c) f(`` on the condition's line when the argument list continues on the
# following lines (``if (c) f(\n    arg,\n);``): canonical output, so such a body is not packing.
FORMATTER_OPEN_CALL: dict[str, frozenset[str]] = {"zig": frozenset({"call_expression"})}

# A C function's block is its body; a block nested in another block is not. Only a function body's
# parent is listed here, so a nested block's declarations on its opener's line are not packing.
FUNCTION_BODY: dict[str, frozenset[str]] = {"c": frozenset({"function_definition"})}

# The text that opens an unparsed C macro call: an identifier then ``(``. Its statement pieces that
# begin on the same line are one macro invocation (``context_unsafe(do { } while (0));``).
MACRO_ERROR_OPEN: dict[str, str] = {"c": r"\w+\s*\("}
