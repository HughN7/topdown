"""CANON-03/escape-bag sees through a same-file type alias (Swift typealias, Rust type)."""

from __future__ import annotations

import unittest

from topdown.core.lang_adapters import adapter_for
from topdown.core.rules.canon03_escape_decls import COMPUTED_MESSAGE

from ._oracle import check_source


# [L0] (Line, Level, Message) Of escape-bag
def bags(source: str, path: str) -> list[tuple[int, str, str]]:
    return [
        (v.line, v.level, v.message)
        for v in check_source(source, path)
        if v.rule == "CANON-03" and v.category == "escape-bag"
    ]


class AliasEscapeTests(unittest.TestCase):
    # [L0] Swift alias in parameter and return
    def test_swift_alias_in_signature(self) -> None:
        source = (
            "typealias Bag = [String: Any]\nfunc decode(bag: Bag) -> Bag {\n    return bag\n}\n"
        )
        found = bags(source, "Sources/App/Bag.swift")
        # The parameter and the return type are one finding: one per (line, function)
        self.assertEqual([(line, level) for line, level, _ in found], [(2, "block")])
        self.assertIn("Bag (= [String: Any])", found[0][2])

    # [L0] Rust alias in parameter
    def test_rust_alias_in_parameter(self) -> None:
        source = (
            "use std::any::Any;\ntype Bag = Box<dyn Any>;\n"
            "pub fn decode(bag: Bag) -> usize {\n    let _ = bag;\n    0\n}\n"
        )
        found = bags(source, "src/bag.rs")
        self.assertEqual([(line, level) for line, level, _ in found], [(3, "block")])

    # [L0] A typed alias is clean
    def test_typed_alias_is_clean(self) -> None:
        source = (
            "typealias Row = [String: Int]\nfunc decode(row: Row) -> Row {\n    return row\n}\n"
        )
        self.assertEqual(bags(source, "Sources/App/Bag.swift"), [])

    # [L0] The declaration alone is not a finding
    def test_alias_declaration_alone_is_not_a_finding(self) -> None:
        self.assertEqual(bags("typealias Bag = [String: Any]\n", "Sources/App/Bag.swift"), [])

    # [L0] An alias of an alias does not resolve (one level only)
    def test_alias_of_alias_is_not_resolved(self) -> None:
        source = (
            "typealias Bag = [String: Any]\ntypealias Wrapped = Bag\n"
            "func decode(bag: Wrapped) {\n    print(bag)\n}\n"
        )
        self.assertEqual(bags(source, "Sources/App/Bag.swift"), [])

    # [L0] A generic alias used with an argument still reports
    def test_generic_alias_reports(self) -> None:
        source = (
            "typealias Bag<T> = [String: Any]\nfunc decode(bag: Bag<Int>) {\n    print(bag)\n}\n"
        )
        found = bags(source, "Sources/App/Bag.swift")
        self.assertEqual([(line, level) for line, level, _ in found], [(2, "block")])

    # [L0] A well-typed generic alias is clean
    def test_typed_generic_alias_is_clean(self) -> None:
        source = "typealias Row<T> = [String: T]\nfunc decode(row: Row<Int>) {\n    print(row)\n}\n"
        self.assertEqual(bags(source, "Sources/App/Bag.swift"), [])

    # [L0] A qualified path never resolves a same-file alias of the same last name
    def test_qualified_path_does_not_resolve_alias(self) -> None:
        swift = "typealias Bag = [String: Any]\nfunc f(bag: Other.Bag) {\n    print(bag)\n}\n"
        self.assertEqual(bags(swift, "Sources/App/Bag.swift"), [])
        rust = (
            "use std::any::Any;\ntype Bag = Box<dyn Any>;\n"
            "pub fn f(bag: other::Bag) -> usize {\n    let _ = bag;\n    0\n}\n"
        )
        self.assertEqual(bags(rust, "src/bag.rs"), [])


class FieldEscapeTests(unittest.TestCase):
    # [L0] Swift stored properties
    def test_swift_stored_properties(self) -> None:
        source = (
            "final class Box {\n    var payload: [String: Any] = [:]\n"
            "    var handler: ((Any) -> Any)?\n    let count: Int = 0\n}\n"
        )
        found = bags(source, "Sources/App/Box.swift")
        self.assertEqual([(line, level) for line, level, _ in found], [(2, "block"), (3, "block")])
        self.assertIn("in stored field 'payload'", found[0][2])

    # [L0] Rust struct field
    def test_rust_struct_field(self) -> None:
        source = (
            "use std::any::Any;\nuse std::collections::HashMap;\npub struct Store {\n"
            "    items: HashMap<String, Box<dyn Any>>,\n    count: usize,\n}\n"
        )
        found = bags(source, "src/store.rs")
        self.assertEqual([(line, level) for line, level, _ in found], [(4, "block")])
        self.assertIn("in stored field 'items'", found[0][2])

    # [L0] Rust tuple struct field
    def test_rust_tuple_field(self) -> None:
        source = "use std::any::Any;\npub struct Wrap(pub Box<dyn Any>, u8);\n"
        found = bags(source, "src/wrap.rs")
        self.assertEqual([(line, level) for line, level, _ in found], [(2, "block")])

    # [L0] A field typed through an alias reports
    def test_field_through_alias(self) -> None:
        source = "typealias Bag = [String: Any]\nstruct Event {\n    let info: Bag\n}\n"
        found = bags(source, "Sources/App/Event.swift")
        self.assertEqual([(line, level) for line, level, _ in found], [(3, "block")])

    # [L0] A local binding is not a field
    def test_local_binding_is_not_a_field(self) -> None:
        source = "func run() {\n    let scratch: [String: Any] = [:]\n    print(scratch)\n}\n"
        self.assertEqual(bags(source, "Sources/App/Run.swift"), [])

    # [L0] A property of a type with a supertype warns
    def test_property_of_conforming_type_warns(self) -> None:
        source = "struct Note: Codable {\n    var extra: [String: Any]\n}\n"
        found = bags(source, "Sources/App/Note.swift")
        self.assertEqual([(line, level) for line, level, _ in found], [(2, "warn")])

    # [L0] An override property is skipped
    def test_override_property_skipped(self) -> None:
        source = "class Child: Base {\n    override var info: [String: Any] { [:] }\n}\n"
        self.assertEqual(bags(source, "Sources/App/Child.swift"), [])

    # [L0] Test paths stay exempt
    def test_test_path_is_exempt(self) -> None:
        source = "final class Box {\n    var payload: [String: Any] = [:]\n}\n"
        self.assertEqual(bags(source, "Tests/AppTests/BoxTests.swift"), [])

    # [L0] A weak or unowned delegate is a back reference, not a bag
    def test_weak_property_is_exempt(self) -> None:
        source = (
            "class V {\n    weak var delegate: AnyObject?\n    unowned var host: AnyObject\n}\n"
        )
        self.assertEqual(bags(source, "Sources/App/V.swift"), [])

    # [L0] A computed property reports as a property, not a stored field
    def test_computed_property_is_worded_as_property(self) -> None:
        source = "struct S {\n    var info: [String: Any] { [:] }\n}\n"
        found = bags(source, "Sources/App/S.swift")
        self.assertEqual([(line, level) for line, level, _ in found], [(2, "block")])
        self.assertEqual(
            found[0][2],
            COMPUTED_MESSAGE.format(
                snippet="[String: Any]", name="info", advice=adapter_for("swift").escape_bag_remedy
            ),
        )

    # [L0] A Foundation-style [AnyHashable: Any] property is a review candidate
    def test_any_hashable_map_warns(self) -> None:
        source = "struct N {\n    let userInfo: [AnyHashable: Any]\n}\n"
        found = bags(source, "Sources/App/N.swift")
        self.assertEqual([(line, level) for line, level, _ in found], [(2, "warn")])

    # [L0] A property in a conformance extension warns
    def test_extension_conformance_warns(self) -> None:
        source = "extension P: Q {\n    var extra: [String: Any] { [:] }\n}\n"
        found = bags(source, "Sources/App/P.swift")
        self.assertEqual([(line, level) for line, level, _ in found], [(2, "warn")])

    # [L0] A Rust enum struct-variant field is reported
    def test_rust_enum_variant_field(self) -> None:
        source = "use std::any::Any;\npub enum E {\n    A { v: Box<dyn Any> },\n}\n"
        found = bags(source, "src/e.rs")
        self.assertEqual([(line, level) for line, level, _ in found], [(3, "block")])


if __name__ == "__main__":
    unittest.main()
