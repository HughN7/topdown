"""CANON-03/escape-bag (T3c): a Rust `dyn Any` in a callback's parameter list is framework-shaped.

A `dyn Any` whose nearest enclosing type construct is the parameter list of a `Fn`/`FnMut`/`FnOnce`
bound or a `fn(...)` pointer is quiet (GPUI listeners). A stored `Box<dyn Any>`, a direct `&dyn Any`
parameter and a `dyn Any` in a callback's return slot still flag.
"""

from __future__ import annotations

import unittest

from topdown.core.models import Violation

from ._oracle import check_source

GPUI_CALLBACKS_QUIET = (
    "use std::any::Any;\n"
    "pub struct Listener {\n"
    "    pub handler: Box<dyn Fn(&dyn Any, &mut Window)>,\n"
    "}\n"
    "pub fn on(cb: impl FnMut(&dyn Any)) {}\n"
    "pub fn subscribe(cb: impl Fn(&dyn Any, &mut Window) + 'static) {}\n"
    "pub fn bind(cb: fn(&dyn Any) -> u8) {}\n"
    "pub fn bind_hr(cb: impl for<'a> FnOnce(&'a dyn Any)) {}\n"
    "pub fn scoped(cb: Box<dyn std::ops::FnOnce(&dyn Any)>) {}\n"
    "pub fn nested(cb: Box<dyn Fn(Vec<Box<dyn Any + Send>>)>) {}\n"
)
STORED_AND_DIRECT_STILL_FLAG = (
    "use std::any::Any;\n"
    "pub struct Slot {\n"
    "    pub payload: Box<dyn Any>,\n"
    "}\n"
    "pub fn peek(slot: &dyn Any) -> bool { true }\n"
    "pub fn on(cb: impl Fn(&dyn Any), payload: Box<dyn Any>) {}\n"
)
CALLBACK_RETURN_STILL_FLAGS = "use std::any::Any;\npub fn wrap(cb: impl Fn() -> Box<dyn Any>) {}\n"
MIXED_SAME_TYPE_ROOT = (
    "use std::any::Any;\npub fn register(slots: Vec<(Box<dyn Fn(&dyn Any)>, Box<dyn Any>)>) {}\n"
)
USER_PAREN_TRAIT_STILL_FLAGS = "use std::any::Any;\npub fn take(cb: impl Callback(&dyn Any)) {}\n"


# [L0] Escape-Bag Finding Lines (CANON-03/escape-bag) For One Rust Source
def escape_lines(source: str, path: str) -> list[int]:
    found: list[Violation] = [
        entry
        for entry in check_source(source, path)
        if (entry.rule, entry.category) == ("CANON-03", "escape-bag")
    ]
    return [entry.line for entry in found]


class RustCallbackParameterTests(unittest.TestCase):
    def test_dyn_any_inside_callback_parameter_lists_is_quiet(self) -> None:
        self.assertEqual(escape_lines(GPUI_CALLBACKS_QUIET, "src/listener.rs"), [])

    def test_stored_and_direct_dyn_any_still_flag(self) -> None:
        self.assertEqual(escape_lines(STORED_AND_DIRECT_STILL_FLAG, "src/slot.rs"), [3, 5, 6])

    def test_dyn_any_in_a_callback_return_slot_still_flags(self) -> None:
        self.assertEqual(escape_lines(CALLBACK_RETURN_STILL_FLAGS, "src/wrap.rs"), [2])

    def test_only_the_erased_sibling_in_a_shared_type_root_flags(self) -> None:
        self.assertEqual(escape_lines(MIXED_SAME_TYPE_ROOT, "src/register.rs"), [2])

    def test_a_user_trait_with_paren_sugar_is_not_a_callback_shape(self) -> None:
        self.assertEqual(escape_lines(USER_PAREN_TRAIT_STILL_FLAGS, "src/take.rs"), [2])


if __name__ == "__main__":
    unittest.main()
