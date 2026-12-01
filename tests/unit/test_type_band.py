"""CANON-01 type band: type-lines (block) and type-target (warn) over type code lines."""

from __future__ import annotations

import unittest

from topdown.core.config import TopdownConfig
from topdown.core.ir.builder import build_parsed_file
from topdown.core.ir.headers import MAX_CATEGORY_OF_TARGET, directive_matches
from topdown.core.models import IgnoreDirective, ParsedBlock, Violation
from topdown.core.rules.canon01_types import TypeUnit, collect_type_units, type_band_violations

from ._oracle import check_source

DEFAULT = TopdownConfig()
WAIVER = '# topdown-ignore(CANON-01/type-lines, reason="generated table for tests")\n'
SLASH_WAIVER = '// topdown-ignore(CANON-01/type-lines, reason="generated table for tests")\n'
_TYPE_BAND_KEYS = frozenset(
    {"CANON-01/type-lines", "CANON-01/type-target", "CANON-08/stale-waiver"}
)


def _block(source: str, path: str) -> ParsedBlock:
    return build_parsed_file(source, path, "").blocks[0]


def _found(source: str, path: str) -> list[Violation]:
    return type_band_violations(_block(source, path), DEFAULT)


def _lines(template: str, count: int) -> str:
    return "\n".join(template.format(i=i) for i in range(count))


def _rust_impl(name: str, consts: int, trait: str | None = None) -> str:
    head = f"impl {trait} for {name} {{" if trait else f"impl {name} {{"
    body = _lines("    const C{i}: u32 = {i};", consts)
    return "\n".join([head, "    fn get(&self) -> u8 {", "        self.a", "    }", body, "}"])


def _big_python_class(header: str, body_lines: int = 520) -> str:
    body = "class Big:\n    def run(self) -> int:\n        return 1\n"
    return header + body + _lines("    y{i} = {i}", body_lines) + "\n"


def _big_rust_struct(header: str) -> str:
    return header + "pub struct Big {\n    a: u8,\n}\n" + _rust_impl("Big", 800) + "\n"


def _big_swift_class(prefix: str) -> str:
    # prefix holds the attribute and waiver lines that sit above the `public struct` line
    body = "public struct Big {\n    func get() -> Int {\n        1\n    }\n"
    return prefix + body + _lines("    static let v{i} = {i}", 520) + "\n}\n"


def _big_ts_class(prefix: str) -> str:
    # prefix holds the decorator and waiver lines that sit above the `class` line
    body = "class Big {\n  label() {\n    return 1;\n  }\n"
    return prefix + body + _lines("  y{i} = {i};", 520) + "\n}\n"


def _unit_code_lines(source: str, path: str) -> list[int]:
    return [unit.code_lines for unit in collect_type_units(_block(source, path))]


def _type_band_keys(source: str, path: str) -> list[str]:
    keys = [f"{entry.rule}/{entry.category}" for entry in check_source(source, path)]
    return [key for key in keys if key in _TYPE_BAND_KEYS]


class TypeBandTests(unittest.TestCase):
    def test_rust_impls_counted_together(self) -> None:
        # struct (3) + impl (355) + trait impl (362) = 720 code lines, over the Rust max of 700
        source = (
            "pub struct Big {\n    a: u8,\n}\n\n"
            + _rust_impl("Big", 350)
            + "\n\n"
            + _rust_impl("Big", 357, trait="Display")
            + "\n"
        )
        block = _block(source, "src/big.rs")
        self.assertEqual(collect_type_units(block), (TypeUnit("Big", 1, 720, True),))
        found = type_band_violations(block, DEFAULT)
        self.assertEqual([entry.category for entry in found], ["type-lines"])
        self.assertEqual(found[0].measure, 720)
        self.assertIn("'Big'", found[0].message)

    def test_swift_extension_counted(self) -> None:
        # struct (200) + same-file extension (120) = 320, over the Swift target of 300
        struct = (
            "struct Big {\n    func get() -> Int {\n        1\n    }\n"
            + _lines("    static let v{i} = {i}", 195)
            + "\n}\n"
        )
        extension = (
            "\nextension Big {\n    func put() {\n        _ = 0\n    }\n"
            + _lines("    static let w{i} = {i}", 115)
            + "\n}\n"
        )
        found = _found(struct + extension, "src/big.swift")
        self.assertEqual([entry.category for entry in found], ["type-target"])
        self.assertEqual(found[0].measure, 320)
        self.assertIn("'Big'", found[0].message)

    def test_swift_qualified_extension_aggregates_into_nested_type(self) -> None:
        # Outer.Inner: nested struct (200 code lines) + extension Outer.Inner (120) = 320
        nested = (
            "struct Outer {\n    struct Inner {\n"
            "        func get() -> Int {\n            1\n        }\n"
            + _lines("        static let v{i} = {i}", 195)
            + "\n    }\n}\n"
        )
        extension = (
            "\nextension Outer.Inner {\n    func put() {\n        _ = 0\n    }\n"
            + _lines("    static let w{i} = {i}", 115)
            + "\n}\n"
        )
        block = _block(nested + extension, "src/outer.swift")
        units = {unit.name: unit.code_lines for unit in collect_type_units(block)}
        self.assertEqual(units["Inner"], 320)
        found = type_band_violations(block, DEFAULT)
        self.assertEqual([entry.category for entry in found], ["type-target"])
        self.assertEqual(found[0].measure, 320)
        self.assertIn("'Inner'", found[0].message)

    def test_nested_type_subtracted(self) -> None:
        # Outer class is 280 code lines in total, 100 of them in the nested class Inner
        source = (
            "class Outer:\n    def run(self) -> int:\n        return 1\n"
            + _lines("    y{i} = {i}", 177)
            + "\n    class Inner:\n        def go(self) -> int:\n            return 2\n"
            + _lines("        x{i} = {i}", 97)
            + "\n"
        )
        block = _block(source, "pkg/nested.py")
        units = {unit.name: unit.code_lines for unit in collect_type_units(block)}
        self.assertEqual(units, {"Outer": 180, "Inner": 100})
        self.assertEqual(type_band_violations(block, DEFAULT), [])

    def test_data_only_type_exempt(self) -> None:
        source = "pub enum Kind {\n" + _lines("    Variant{i},", 600) + "\n}\n"
        block = _block(source, "src/kind.rs")
        self.assertEqual(collect_type_units(block), (TypeUnit("Kind", 1, 602, False),))
        self.assertEqual(type_band_violations(block, DEFAULT), [])

    def test_xctest_class_of_only_test_methods_is_exempt(self) -> None:
        # Deliberate ruling (fix round 1): a type whose functions are all test items has no
        # member functions, so it is exempt from the type band. A non-test method is counted.
        props = _lines("    let v{i} = {i}", 520)
        xctest = (
            f"final class Big: XCTestCase {{\n{props}\n"
            "    func testA() {\n        _ = 0\n    }\n}\n"
        )
        plain = f"final class Big {{\n{props}\n    func put() {{\n        _ = 0\n    }}\n}}\n"
        block = _block(xctest, "Sources/Big.swift")
        self.assertEqual([unit.has_functions for unit in collect_type_units(block)], [False])
        self.assertEqual(type_band_violations(block, DEFAULT), [])
        found = _found(plain, "Sources/Big.swift")
        self.assertEqual([entry.category for entry in found], ["type-lines"])

    def test_xctest_helper_keeps_class_exempt(self) -> None:
        # Controller ruling (fix round 2): every function of an XCTestCase subclass is a test item,
        # helpers included, so the class has no member functions and stays exempt
        props = _lines("    let v{i} = {i}", 520)
        source = (
            f"final class Big: XCTestCase {{\n{props}\n"
            "    func makeSut() -> Int {\n        1\n    }\n"
            "    func testA() {\n        _ = 0\n    }\n}\n"
        )
        self.assertEqual(_type_band_keys(source, "Sources/Big.swift"), [])
        units = collect_type_units(_block(source, "Sources/Big.swift"))
        self.assertEqual([unit.has_functions for unit in units], [False])

    def test_attribute_lines_are_not_counted_as_type_code(self) -> None:
        # Rust #[derive], Swift @MainActor and a TS decorator are attribute lines, never code.
        # Each count must equal the count of the same type without its attribute line.
        rust = "pub struct Big {\n    a: u8,\n}\n" + _rust_impl("Big", 5) + "\n"
        swift = "struct Big {\n    func get() -> Int {\n        1\n    }\n"
        swift += _lines("    static let v{i} = {i}", 5) + "\n}\n"
        ts = "class Big {\n  label() {\n    return 1;\n  }\n"
        ts += _lines("  y{i} = {i};", 5) + "\n}\n"
        cases = (
            ("src/big.rs", "#[derive(Debug)]\n", rust, 13),
            ("Sources/Big.swift", "@MainActor\n", swift, 10),
            ("src/big.ts", "@Dec()\n", ts, 10),
        )
        for path, attribute, plain, expected in cases:
            with self.subTest(path=path):
                self.assertEqual(_unit_code_lines(plain, path), [expected])
                self.assertEqual(_unit_code_lines(attribute + plain, path), [expected])

    def test_inline_test_block_excluded(self) -> None:
        source = (
            "#[cfg(test)]\nmod tests {\n    pub struct Big {\n        a: u8,\n    }\n"
            + _rust_impl("Big", 800)
            + "\n}\n"
        )
        block = _block(source, "src/lib.rs")
        self.assertEqual(collect_type_units(block), ())
        self.assertEqual(type_band_violations(block, DEFAULT), [])

    def test_typescript_abstract_class_is_a_unit(self) -> None:
        source = (
            "export abstract class Shape {\n"
            "  abstract area(): number;\n"
            "  label() {\n    return 1;\n  }\n"
            "}\n"
        )
        units = collect_type_units(_block(source, "src/shape.ts"))
        self.assertEqual([unit.name for unit in units], ["Shape"])
        self.assertTrue(units[0].has_functions)

    def test_decorator_and_docstring_lines_not_counted(self) -> None:
        # Python: the class docstring, member decorators and the class decorator are not code
        source = (
            "@dataclass\nclass Big:\n    '''Doc.\n\n    More doc.\n    '''\n"
            "    @property\n    def run(self) -> int:\n        return 1\n"
            + _lines("    y{i} = {i}", 10)
            + "\n"
        )
        block = _block(source, "pkg/big.py")
        units = collect_type_units(block)
        self.assertEqual([(unit.name, unit.code_lines) for unit in units], [("Big", 13)])


class TypeLinesWaiverTests(unittest.TestCase):
    def test_type_lines_waiver_covers_type_target(self) -> None:
        self.assertEqual(MAX_CATEGORY_OF_TARGET["CANON-01/type-target"], "CANON-01/type-lines")
        waiver = IgnoreDirective(line=1, rules=frozenset({"CANON-01/type-lines"}), has_reason=True)
        self.assertTrue(directive_matches("CANON-01", "type-target", waiver))
        self.assertTrue(directive_matches("CANON-01", "type-lines", waiver))
        self.assertFalse(directive_matches("CANON-01", "fn-target", waiver))

    def test_type_target_waiver_does_not_cover_type_lines(self) -> None:
        waiver = IgnoreDirective(line=1, rules=frozenset({"CANON-01/type-target"}), has_reason=True)
        self.assertFalse(directive_matches("CANON-01", "type-lines", waiver))


class TypeBandWaiverPlacementTests(unittest.TestCase):
    """A reasoned type-lines waiver on a >500-line class is honored like a function-band waiver."""

    def test_unwaived_class_reports_type_lines(self) -> None:
        self.assertEqual(
            _type_band_keys(_big_python_class(""), "pkg/big.py"), ["CANON-01/type-lines"]
        )
        self.assertEqual(
            _type_band_keys(_big_rust_struct(""), "src/big.rs"), ["CANON-01/type-lines"]
        )
        self.assertEqual(
            _type_band_keys(_big_swift_class(""), "Sources/Big.swift"), ["CANON-01/type-lines"]
        )
        self.assertEqual(_type_band_keys(_big_ts_class(""), "src/big.ts"), ["CANON-01/type-lines"])

    def test_waiver_directly_above_class_is_honored(self) -> None:
        self.assertEqual(_type_band_keys(_big_python_class(WAIVER), "pkg/big.py"), [])

    def test_waiver_above_decorator_is_honored(self) -> None:
        self.assertEqual(
            _type_band_keys(_big_python_class(WAIVER + "@dataclass\n"), "pkg/big.py"), []
        )

    def test_waiver_atop_comment_block_is_honored(self) -> None:
        header = WAIVER + "# Lookup table, kept whole on purpose.\n"
        self.assertEqual(_type_band_keys(_big_python_class(header), "pkg/big.py"), [])

    def test_waiver_above_rust_attribute_is_honored(self) -> None:
        header = '// topdown-ignore(CANON-01/type-lines, reason="generated table for tests")\n'
        header += "#[derive(Debug)]\n"
        self.assertEqual(_type_band_keys(_big_rust_struct(header), "src/big.rs"), [])

    def test_type_target_waiver_covers_350_line_class(self) -> None:
        waiver = '# topdown-ignore(CANON-01/type-target, reason="generated table for tests")\n'
        self.assertEqual(
            _type_band_keys(_big_python_class("", 350), "pkg/big.py"), ["CANON-01/type-target"]
        )
        self.assertEqual(_type_band_keys(_big_python_class(waiver, 350), "pkg/big.py"), [])

    def test_swift_waiver_above_attribute_is_honored(self) -> None:
        source = _big_swift_class(SLASH_WAIVER + "@frozen\n")
        self.assertEqual(_type_band_keys(source, "Sources/Big.swift"), [])

    def test_swift_waiver_between_attribute_and_keyword_is_honored(self) -> None:
        source = _big_swift_class("@frozen\n" + SLASH_WAIVER)
        self.assertEqual(_type_band_keys(source, "Sources/Big.swift"), [])

    def test_ts_waiver_above_decorator_is_honored(self) -> None:
        source = _big_ts_class(SLASH_WAIVER + "@Dec()\n")
        self.assertEqual(_type_band_keys(source, "src/big.ts"), [])

    def test_ts_waiver_between_decorator_and_class_is_honored(self) -> None:
        source = _big_ts_class("@Dec()\n" + SLASH_WAIVER)
        self.assertEqual(_type_band_keys(source, "src/big.ts"), [])


if __name__ == "__main__":
    unittest.main()
