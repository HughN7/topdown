"""CANON-03/escape-bag calibration: TS `Record<K, unknown>` (T3a) and Rust `dyn Any` (T3b)."""

from __future__ import annotations

import unittest

from topdown.core.models import Violation

from ._oracle import check_source

TS_RECORD_UNKNOWN_PARAM = "export function load(payload: Record<string, unknown>): void {}\n"
TS_RECORD_GENERIC_KEY = (
    "export function store<K extends string>(key: K, value: Record<K, unknown>): void {}\n"
)
TS_RECORD_ANY_PARAM = "export function load(payload: Record<string, any>): void {}\n"
TS_ANY_PARAM = "export function load(payload: any): void {}\n"
TS_INDEX_SIGNATURE_ANY = "export function load(payload: { [key: string]: any }): void {}\n"
TS_INDEX_SIGNATURE_UNKNOWN = "export function load(payload: { [key: string]: unknown }): void {}\n"

RUST_DYN_ANY_PARAMS = (
    "use std::any::Any;\n"
    "pub fn register(component: Box<dyn Any>) {}\n"
    "pub fn peek(slot: &dyn Any) -> bool { true }\n"
    "pub fn fetch(slot: &mut dyn Any) {}\n"
    "pub fn pin(slot: Arc<dyn std::any::Any + Send + Sync>) {}\n"
)
RUST_DYN_ANY_RETURNS_AND_DOWNCASTS = (
    "use std::any::Any;\n"
    "pub struct Slot;\n"
    "impl Slot {\n"
    "    pub fn get(&self) -> &dyn Any { self }\n"
    "    pub fn as_any(&self) -> &dyn Any { self }\n"
    "    pub fn as_any_mut(&mut self) -> &mut dyn Any { self }\n"
    "    pub fn into_any(self: Box<Self>) -> Box<dyn Any> { self }\n"
    "}\n"
    "pub fn into_any(slot: Box<dyn Any>) -> Box<dyn Any> { slot }\n"
    "pub fn report(err: Box<dyn std::error::Error>) {}\n"
)
TS_GENERIC_ARGUMENT_ANY = "export function watch(obs: IObservable<any>): void {}\n"
TS_GENERIC_ARGUMENT_UNKNOWN = "export function watch(obs: IObservable<unknown>): void {}\n"
TS_PROMISE_ANY_RETURN = "export function load(): Promise<any> {\n  return fetch('/a');\n}\n"
TS_NESTED_ARGUMENT_ANY = "export function table(rows: Map<string, Array<any>>): void {}\n"
SWIFT_BARE_ANY_PARAM = "func load(payload: Any) {}\n"
SWIFT_BARE_ANY_OBJECT_PARAM = "func watch(target: AnyObject) {}\n"
SWIFT_ARRAY_OF_ANY = "func collect(items: [Any]) {}\n"
SWIFT_GENERIC_ANY_OBJECT = "func pick(slot: Array<AnyObject>) {}\n"
SWIFT_ANY_RETURN = "func make() -> Any {\n    return 1\n}\n"
SWIFT_ANY_OBJECT_CONSTRAINT = "func store<T: AnyObject>(item: T) {}\n"


# [L0] Escape-Bag Findings (CANON-03/escape-bag) Lines For One Source
def escape_lines(source: str, path: str) -> list[int]:
    found: list[Violation] = [
        entry
        for entry in check_source(source, path)
        if (entry.rule, entry.category) == ("CANON-03", "escape-bag")
    ]
    return [entry.line for entry in found]


class TypeScriptRecordUnknownTests(unittest.TestCase):
    def test_record_with_unknown_value_is_exempt(self) -> None:
        self.assertEqual(escape_lines(TS_RECORD_UNKNOWN_PARAM, "src/bag.ts"), [])
        self.assertEqual(escape_lines(TS_RECORD_GENERIC_KEY, "src/store.ts"), [])

    def test_index_signature_with_unknown_value_is_exempt(self) -> None:
        self.assertEqual(escape_lines(TS_INDEX_SIGNATURE_UNKNOWN, "src/bag.ts"), [])

    def test_index_signature_with_any_value_still_flags(self) -> None:
        self.assertEqual(escape_lines(TS_INDEX_SIGNATURE_ANY, "src/bag.ts"), [1])

    def test_record_with_any_value_and_bare_any_still_flag(self) -> None:
        self.assertEqual(escape_lines(TS_RECORD_ANY_PARAM, "src/bag.ts"), [1])
        self.assertEqual(escape_lines(TS_ANY_PARAM, "src/bag.ts"), [1])
        self.assertEqual(escape_lines(TS_INDEX_SIGNATURE_ANY, "src/bag.ts"), [1])


class RustDynAnyTests(unittest.TestCase):
    def test_dyn_any_parameters_are_escape_bags(self) -> None:
        self.assertEqual(escape_lines(RUST_DYN_ANY_PARAMS, "src/slot.rs"), [2, 3, 4, 5])

    def test_dyn_any_returns_downcast_accessors_and_other_traits_are_exempt(self) -> None:
        self.assertEqual(escape_lines(RUST_DYN_ANY_RETURNS_AND_DOWNCASTS, "src/slot.rs"), [])


class TypeScriptErasureArgumentTests(unittest.TestCase):
    """P5: `any` as a type argument flags (the generic-argument exemption is reverted)."""

    def test_any_as_a_generic_type_argument_flags(self) -> None:
        self.assertEqual(escape_lines(TS_GENERIC_ARGUMENT_ANY, "src/watch.ts"), [1])
        self.assertEqual(escape_lines(TS_PROMISE_ANY_RETURN, "src/load.ts"), [1])
        self.assertEqual(escape_lines(TS_NESTED_ARGUMENT_ANY, "src/table.ts"), [1])

    def test_unknown_as_a_generic_type_argument_is_exempt(self) -> None:
        self.assertEqual(escape_lines(TS_GENERIC_ARGUMENT_UNKNOWN, "src/watch.ts"), [])


class SwiftErasureTests(unittest.TestCase):
    """P6: bare Swift `Any` and `AnyObject` flag like the other languages' erasure."""

    def test_bare_any_and_any_object_parameters_flag(self) -> None:
        self.assertEqual(escape_lines(SWIFT_BARE_ANY_PARAM, "src/load.swift"), [1])
        self.assertEqual(escape_lines(SWIFT_BARE_ANY_OBJECT_PARAM, "src/watch.swift"), [1])

    def test_any_inside_an_array_or_generic_argument_flags(self) -> None:
        self.assertEqual(escape_lines(SWIFT_ARRAY_OF_ANY, "src/collect.swift"), [1])
        self.assertEqual(escape_lines(SWIFT_GENERIC_ANY_OBJECT, "src/pick.swift"), [1])

    def test_any_return_flags_and_class_constraint_is_not_a_bag(self) -> None:
        self.assertEqual(escape_lines(SWIFT_ANY_RETURN, "src/make.swift"), [1])
        self.assertEqual(escape_lines(SWIFT_ANY_OBJECT_CONSTRAINT, "src/store.swift"), [])


PY_BAG_PARAM_AND_RETURN = (
    "from typing import Any\n\n\ndef load(payload: dict[str, Any]) -> dict[str, Any]:\n"
    "    return payload\n"
)
SWIFT_BAG_PARAM_AND_RETURN = (
    "func load(payload: [String: Any]) -> [String: Any] {\n    return payload\n}\n"
)
TS_BAG_PARAM_AND_RETURN = (
    "export function load(payload: Record<string, any>): Record<string, any> {\n"
    "  return payload;\n}\n"
)
RUST_TWO_DYN_ANY_PARAMS = (
    "use std::any::Any;\npub fn pair(a: &dyn Any, b: &dyn Any) -> usize {\n    0\n}\n"
)
GO_BAG_PARAM_AND_RETURN = (
    "package bag\n\nfunc load(payload map[string]any) map[string]any {\n\treturn payload\n}\n"
)
SWIFT_TWO_FUNCTIONS_ONE_LINE = "func f(x: Any) {}; func g(y: Any) {}\n"
PY_TWO_FUNCTIONS_TWO_LINES = (
    "from typing import Any\n\n\ndef f(x: dict[str, Any]) -> dict[str, Any]:\n    return x\n\n\n"
    "def g(y: dict[str, Any]) -> dict[str, Any]:\n    return y\n"
)


class SameLineSignatureTests(unittest.TestCase):
    """One finding per (line, function): a parameter and a return type on one line are one site."""

    def test_python_parameter_and_return_on_one_line_report_once(self) -> None:
        self.assertEqual(escape_lines(PY_BAG_PARAM_AND_RETURN, "src/bag.py"), [4])

    def test_swift_parameter_and_return_on_one_line_report_once(self) -> None:
        self.assertEqual(escape_lines(SWIFT_BAG_PARAM_AND_RETURN, "src/load.swift"), [1])

    def test_typescript_parameter_and_return_on_one_line_report_once(self) -> None:
        self.assertEqual(escape_lines(TS_BAG_PARAM_AND_RETURN, "src/bag.ts"), [1])

    def test_go_parameter_and_return_on_one_line_report_once(self) -> None:
        self.assertEqual(escape_lines(GO_BAG_PARAM_AND_RETURN, "src/bag.go"), [3])

    def test_rust_two_dyn_any_parameters_on_one_line_each_report(self) -> None:
        # Two distinct erased parameters each keep their own finding (Wave 8 pins this).
        self.assertEqual(escape_lines(RUST_TWO_DYN_ANY_PARAMS, "src/pair.rs"), [2, 2])

    def test_distinct_functions_on_one_line_each_report(self) -> None:
        self.assertEqual(escape_lines(SWIFT_TWO_FUNCTIONS_ONE_LINE, "src/fg.swift"), [1, 1])

    def test_same_shape_functions_on_separate_lines_each_report(self) -> None:
        self.assertEqual(escape_lines(PY_TWO_FUNCTIONS_TWO_LINES, "src/fg.py"), [4, 8])

    def test_same_name_overloads_on_separate_lines_each_report(self) -> None:
        source = (
            "func load(payload: Any) -> Int {\n    return 1\n}\n"
            "func load(bundle: Any) -> Int {\n    return 2\n}\n"
        )
        self.assertEqual(escape_lines(source, "src/load.swift"), [1, 4])

    def test_same_name_overloads_on_one_line_each_report(self) -> None:
        source = "func load(payload: Any) -> Int { 1 }; func load(bundle: Any) -> Int { 2 }\n"
        self.assertEqual(escape_lines(source, "src/load.swift"), [1, 1])


if __name__ == "__main__":
    unittest.main()
