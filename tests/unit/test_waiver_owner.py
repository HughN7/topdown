"""A waiver owner names its receiver (Go) or full class path (nested classes)."""

from __future__ import annotations

import unittest

from topdown.core.ir.builder import build_parsed_file
from topdown.core.models import ParsedFile
from topdown.core.report.waiver_gate import moved_waiver_lines, pending_waiver_lines, waiver_symbols

GO_BASE = (
    "package p\n\ntype A struct{}\n\ntype B struct{}\n\n"
    '// topdown-ignore(CANON-01/fn-lines, reason="legacy")\n'
    "func (a *A) Run() {\n\tdo()\n}\n\n"
    "func (b *B) Run() {\n\tdo()\n}\n"
)
GO_MOVED = (
    "package p\n\ntype A struct{}\n\ntype B struct{}\n\n"
    "func (a *A) Run() {\n\tdo()\n}\n\n"
    '// topdown-ignore(CANON-01/fn-lines, reason="legacy")\n'
    "func (b *B) Run() {\n\tdo()\n}\n"
)
PY_WAIVER = '        # topdown-ignore(CANON-01/fn-lines, reason="legacy")\n'


def _nested(first_owner: str, second_owner: str, waived: str) -> str:
    def klass(owner: str) -> str:
        waiver = PY_WAIVER if owner == waived else ""
        head = f"class {owner}:\n    class Inner:\n"
        return head + waiver + "        def run(self):\n            return 1\n\n"

    return klass(first_owner) + klass(second_owner)


def _parse(source: str, path: str) -> ParsedFile:
    return build_parsed_file(source, path, "/repo/" + path)


class GoReceiverOwnerTests(unittest.TestCase):
    def test_go_same_named_methods_have_distinct_owners(self) -> None:
        symbols = waiver_symbols(_parse(GO_BASE, "p/a.go"))
        self.assertEqual(sorted(symbols.values()), ["A.Run"])
        symbols = waiver_symbols(_parse(GO_MOVED, "p/a.go"))
        self.assertEqual(sorted(symbols.values()), ["B.Run"])

    def test_go_waiver_moved_between_receivers_is_reported_as_moved(self) -> None:
        current = _parse(GO_MOVED, "p/a.go")
        base = _parse(GO_BASE, "p/a.go")
        pending = pending_waiver_lines(current, GO_BASE, base_parsed=base)
        self.assertEqual(len(pending), 1)
        self.assertEqual(moved_waiver_lines(current, pending, base), pending)

    def test_go_unmoved_waiver_stays_approved(self) -> None:
        current = _parse(GO_BASE, "p/a.go")
        self.assertEqual(pending_waiver_lines(current, GO_BASE, base_parsed=current), ())


class NestedClassOwnerTests(unittest.TestCase):
    def test_nested_class_uses_full_path(self) -> None:
        source = _nested("Outer", "Other", waived="Other")
        symbols = waiver_symbols(_parse(source, "src/a.py"))
        self.assertEqual(sorted(symbols.values()), ["Other.Inner.run"])

    def test_waiver_moved_between_same_named_nested_classes_is_pending(self) -> None:
        base_text = _nested("Outer", "Other", waived="Outer")
        moved_text = _nested("Outer", "Other", waived="Other")
        current, base = _parse(moved_text, "src/a.py"), _parse(base_text, "src/a.py")
        pending = pending_waiver_lines(current, base_text, base_parsed=base)
        self.assertEqual(len(pending), 1)

    def test_top_level_function_unchanged(self) -> None:
        source = '# topdown-ignore(CANON-01/fn-lines, reason="legacy")\ndef solo():\n    return 1\n'
        self.assertEqual(list(waiver_symbols(_parse(source, "src/a.py")).values()), ["solo"])

    def test_single_level_class_method_unchanged(self) -> None:
        source = (
            'class K:\n    # topdown-ignore(CANON-01/fn-lines, reason="legacy")\n'
            "    def m(self):\n        return 1\n"
        )
        self.assertEqual(list(waiver_symbols(_parse(source, "src/a.py")).values()), ["K.m"])


if __name__ == "__main__":
    unittest.main()
