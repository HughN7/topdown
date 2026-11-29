"""LLM-03 math-scope exemption (U3): x/y/z/w/u/v are exempt only in math-shaped scopes, per language.

A coordinate name is exempt when its own declared type is numeric, when every typed parameter of its
enclosing function is numeric, or when an enclosing function or type name is vector-like (Vec3,
transformPoint). Loop indexes and `x` in an ordinary function stay flagged.
"""

# ruff: noqa: E501

from __future__ import annotations

import unittest

from ._oracle import NO_TIER_TAGS_TOML, check_source


def single_pairs(source: str, path: str) -> list[tuple[int, str]]:
    found = check_source(source, path, NO_TIER_TAGS_TOML)
    return [
        (entry.line, entry.message.split("'")[1])
        for entry in found
        if (entry.rule, entry.category) == ("LLM-03", "single-char")
    ]


def single_names(source: str, path: str) -> list[str]:
    return [name for _, name in single_pairs(source, path)]


class RustMathScopeTests(unittest.TestCase):
    def test_numeric_params_exempt_coordinate_names(self) -> None:
        source = "fn dist(x: f64, label: f64) -> f64 {\n    let z = x * label;\n    z\n}\n"
        self.assertEqual(single_names(source, "dist.rs"), [])

    def test_ordinary_function_local_x_flagged(self) -> None:
        source = "fn label(name: &str) -> usize {\n    let x = name.len();\n    x\n}\n"
        self.assertEqual(single_pairs(source, "label.rs"), [(2, "x")])

    def test_vector_impl_type_exempts_untyped_locals(self) -> None:
        source = (
            "impl Vec3 {\n    fn len(&self) -> f32 {\n        let w = 1.0;\n        w\n    }\n}\n"
        )
        self.assertEqual(single_names(source, "vec3.rs"), [])


class SwiftMathScopeTests(unittest.TestCase):
    def test_numeric_params_exempt_coordinate_names(self) -> None:
        source = "func dist(x: Double, y: Double) -> Double {\n    let z = x\n    return z\n}\n"
        self.assertEqual(single_names(source, "Dist.swift"), [])

    def test_ordinary_function_local_x_flagged(self) -> None:
        source = "func label(name: String) -> Int {\n    let x = name.count\n    return x\n}\n"
        self.assertEqual(single_pairs(source, "Label.swift"), [(2, "x")])


class ZigMathScopeTests(unittest.TestCase):
    def test_numeric_params_exempt_coordinate_names(self) -> None:
        source = "fn dist(x: f64, y: f64) f64 {\n    const z = x;\n    return z + y;\n}\n"
        self.assertEqual(single_names(source, "dist.zig"), [])

    def test_ordinary_function_local_x_flagged(self) -> None:
        source = "fn label(name: []const u8) usize {\n    const x = name.len;\n    return x;\n}\n"
        self.assertEqual(single_pairs(source, "label.zig"), [(2, "x")])


class TypeScriptMathScopeTests(unittest.TestCase):
    def test_numeric_params_exempt_coordinate_names(self) -> None:
        source = (
            "function dist(x: number, y: number): number {\n  const z = x;\n  return z + y;\n}\n"
        )
        self.assertEqual(single_names(source, "dist.ts"), [])

    def test_ordinary_function_local_x_flagged(self) -> None:
        source = (
            "function label(name: string): number {\n  const x = name.length;\n  return x;\n}\n"
        )
        self.assertEqual(single_pairs(source, "label.ts"), [(2, "x")])


class PythonMathScopeTests(unittest.TestCase):
    def test_numeric_params_exempt_coordinate_names(self) -> None:
        source = "def dist(x: float, y: float) -> float:\n    z = x\n    return z + y\n"
        self.assertEqual(single_names(source, "dist.py"), [])

    def test_ordinary_function_local_x_flagged(self) -> None:
        source = "def label(name: str) -> int:\n    x = len(name)\n    return x\n"
        self.assertEqual(single_pairs(source, "label.py"), [(2, "x")])

    def test_loop_index_stays_flagged_in_math_scope(self) -> None:
        source = (
            "def dist(x: float) -> float:\n    for i in range(3):\n        x += i\n    return x\n"
        )
        self.assertEqual(single_pairs(source, "dist.py"), [(2, "i")])


class CMathScopeTests(unittest.TestCase):
    def test_numeric_params_exempt_coordinate_names(self) -> None:
        source = "double dist(double x, double y) {\n    double z = x;\n    return z + y;\n}\n"
        self.assertEqual(single_names(source, "dist.c"), [])

    def test_ordinary_function_local_x_flagged(self) -> None:
        source = "int label(char *name) {\n    char *x = name;\n    return x[0];\n}\n"
        self.assertEqual(single_pairs(source, "label.c"), [(2, "x")])


class MathWordBoundaryTests(unittest.TestCase):
    def test_word_that_only_starts_with_a_math_word_does_not_exempt(self) -> None:
        for owner in ("pointer", "pointerTarget", "rectify", "colorless", "coordinator"):
            with self.subTest(owner=owner):
                source = f"def {owner}(name: str) -> int:\n    x = len(name)\n    return x\n"
                self.assertEqual(single_pairs(source, "owner.py"), [(2, "x")])

    def test_whole_math_word_exempts_in_camel_pascal_and_snake_case(self) -> None:
        for owner in ("transformPoint", "point_cloud", "Vec3", "GLMatrix", "vector_norm"):
            with self.subTest(owner=owner):
                source = f"def {owner}(name: str) -> int:\n    x = len(name)\n    return x\n"
                self.assertEqual(single_names(source, "owner.py"), [])


if __name__ == "__main__":
    unittest.main()
