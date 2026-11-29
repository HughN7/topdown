"""Roles for CANON-02/io-call: call-like syntax whose I/O name is not a plain callee expression.

The callee names themselves live in lang_adapters.io_calls. This module holds only the node types
that carry a call without a plain callee expression, per language.

Roles:
- MACRO_CALL: a macro invocation. The macro name is the callee (Rust `println!` -> `println`).
- NEW_CALL: a constructor call spelled with the `new` keyword (TS/JS `new Date()`). Its callee is
  the constructor name, and only the no-argument form reads the clock.
"""

from __future__ import annotations

MACRO_CALL_NODES: dict[str, frozenset[str]] = {
    "rust": frozenset({"macro_invocation"}),
}
NEW_CALL_NODES: dict[str, frozenset[str]] = {
    "typescript": frozenset({"new_expression"}),
    "tsx": frozenset({"new_expression"}),
    "javascript": frozenset({"new_expression"}),
}
