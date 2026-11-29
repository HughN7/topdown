"""Roles for CANON-02/io-call: call-like syntax whose I/O name is not a plain callee expression.

The callee names themselves live in lang_adapters.io_calls. This module holds only the node types
that carry a call without a plain callee expression, per language.

Roles:
- MACRO_CALL: a macro invocation. The macro name is the callee (Rust `println!` -> `println`).
- NEW_CALL: a constructor call spelled with the `new` keyword (TS/JS `new Date()`). Its callee is
  the constructor name, and only the no-argument form reads the clock.
- NO_ARGUMENT_ONLY: a callee name that is I/O only when called with no arguments (Swift `Date()`
  reads the clock; `Date(timeIntervalSince1970: ts)` is a pure value).
- ARGUMENT: the node holding a call's arguments, to tell the two forms apart.
- PROPERTY_READ: a member access that is I/O without a call (Swift `Date.now`), matched by exact
  name only so nested accesses never double-report.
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
NO_ARGUMENT_ONLY_NAMES: dict[str, frozenset[str]] = {"swift": frozenset({"Date"})}
ARGUMENT_NODES: dict[str, frozenset[str]] = {"swift": frozenset({"value_arguments"})}
PROPERTY_READ_NODES: dict[str, frozenset[str]] = {"swift": frozenset({"navigation_expression"})}
