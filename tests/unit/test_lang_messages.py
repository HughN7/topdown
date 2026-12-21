"""Per-language remedies: arity and escape-bag messages name the adapter's remedy only."""

from __future__ import annotations

import unittest
from pathlib import Path

from topdown.core.lang_adapters import ADAPTERS

from ._oracle import check_source

RULES_DIR = Path(__file__).resolve().parents[2] / "topdown" / "core" / "rules"
WAIVER_MARKER = "topdown-ignore("
# Violations carry rule "CANON-03" for both sub-rules; the message text tells arity from escape-bag.
ARITY = "(max "
ESCAPE_BAG = "Untyped escape bag"
SWIFT_ARITY = (
    "func make(_ a: Int, _ b: Int, _ c: Int, _ d: Int, _ e: Int) -> Int {\n"
    "    return a + b + c + d + e\n"
    "}\n"
)
RUST_ARITY = "fn make(a: i32, b: i32, c: i32, d: i32, e: i32) -> i32 {\n    a + b + c + d + e\n}\n"
PY_ARITY = "def make(a, b, c, d, e):\n    return a + b + c + d + e\n"
PY_ESCAPE = "def load(payload: dict[str, Any]) -> Mapping[str, Any]:\n    return payload\n"
RUST_ESCAPE = "fn take(value: Box<dyn Any>) -> i32 {\n    0\n}\n"
SWIFT_ESCAPE = "func take(_ value: [String: Any]) -> Int {\n    return 0\n}\n"


def _messages(source: str, path: str, marker: str) -> list[str]:
    found = check_source(source, path)
    return [v.message for v in found if v.rule == "CANON-03" and marker in v.message]


class TestRemedies(unittest.TestCase):
    def test_swift_arity_says_struct(self) -> None:
        messages = _messages(SWIFT_ARITY, "a.swift", ARITY)
        self.assertTrue(messages)
        for message in messages:
            self.assertIn(ADAPTERS["swift"].arity_remedy, message)
            self.assertNotIn(ADAPTERS["typescript"].arity_remedy, message)
            self.assertNotIn("topdown-ignore", message)

    def test_rust_arity_says_builder(self) -> None:
        messages = _messages(RUST_ARITY, "a.rs", ARITY)
        self.assertTrue(messages)
        for message in messages:
            self.assertIn("struct or builder", message)
            self.assertNotIn("topdown-ignore", message)

    def test_python_arity_keeps_keyword_only_advice(self) -> None:
        messages = _messages(PY_ARITY, "a.py", ARITY)
        self.assertTrue(messages)
        for message in messages:
            self.assertIn("keyword-only '*'", message)

    def test_python_escape_bag_mentions_dict_str_object(self) -> None:
        messages = _messages(PY_ESCAPE, "a.py", ESCAPE_BAG)
        self.assertTrue(messages)
        for message in messages:
            self.assertIn("dict[str, object]", message)
            self.assertIn("TypedDict", message)
            self.assertIn("dataclass", message)

    def test_rust_escape_bag_not_python_flavoured(self) -> None:
        messages = _messages(RUST_ESCAPE, "a.rs", ESCAPE_BAG)
        self.assertTrue(messages)
        for message in messages:
            self.assertIn(ADAPTERS["rust"].escape_bag_remedy, message)
            self.assertNotIn(ADAPTERS["python"].escape_bag_remedy, message)
            self.assertNotIn("topdown-ignore", message)

    def test_swift_escape_bag(self) -> None:
        messages = _messages(SWIFT_ESCAPE, "a.swift", ESCAPE_BAG)
        self.assertTrue(messages)
        for message in messages:
            self.assertIn("struct, enum or protocol", message)

    def test_every_adapter_names_both_remedies(self) -> None:
        for name, adapter in ADAPTERS.items():
            with self.subTest(language=name):
                self.assertTrue(adapter.arity_remedy)
                self.assertTrue(adapter.escape_bag_remedy)
                self.assertNotIn("topdown-ignore", adapter.arity_remedy)
                self.assertNotIn("topdown-ignore", adapter.escape_bag_remedy)

    def test_no_rule_module_quotes_waiver_syntax(self) -> None:
        for path in sorted(RULES_DIR.glob("*.py")):
            if path.name == "suppress.py":
                continue
            with self.subTest(module=path.name):
                self.assertNotIn(WAIVER_MARKER, path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
