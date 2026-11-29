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


if __name__ == "__main__":
    unittest.main()
