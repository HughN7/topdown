"""CANON-03/escape-bag callbacks: Rust parameter lists whose shape a framework imposes (T3c).

A `dyn Any` in the parameter list of a `Fn`/`FnMut`/`FnOnce` bound or a `fn(...)` pointer is part of
the callback's signature, which the framework that calls it dictates (GPUI `Box<dyn Fn(&dyn Any)>`).
The nearest enclosing function type decides: a return slot (`Fn() -> Box<dyn Any>`) or the paren
sugar of any other trait is not a callback parameter list.
"""

from __future__ import annotations

from topdown.core.models import ParsedBlock
from topdown.core.rules.canon03_walk import text_of
from topdown.core.ts_node import TreeSitterNode

# Std callback traits whose parenthesised parameter list is the signature a framework imposes
RUST_CALLBACK_TRAITS = frozenset({"Fn", "FnMut", "FnOnce"})


# [L3] Whether A Rust Type Node Is In The Parameter List Of Its Nearest Enclosing Function Type
def in_callback_parameters(block: ParsedBlock, node: TreeSitterNode) -> bool:
    child, parent = node, node.parent
    while parent is not None and parent.type != "function_type":
        child, parent = parent, parent.parent
    if parent is None or child.type != "parameters":
        return False
    trait = parent.child_by_field_name("trait")
    return trait is None or text_of(block, trait).rsplit("::", 1)[-1] in RUST_CALLBACK_TRAITS
