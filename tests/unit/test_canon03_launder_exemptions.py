"""CANON-03/type-laundering exemptions: type-guard bodies, identity operands, and feature probes."""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT_DIR))

HAS_TREE_SITTER = (
    importlib.util.find_spec("tree_sitter") is not None
    and importlib.util.find_spec("tree_sitter_language_pack") is not None
)

from topdown.core.config import load_config_from_toml  # noqa: E402
from topdown.core.ir.builder import build_parsed_file  # noqa: E402
from topdown.core.models import Violation  # noqa: E402
from topdown.core.rules.registry import evaluate_parsed_file  # noqa: E402


def laundering_lines(source: str, path: str) -> list[int]:
    parsed = build_parsed_file(source, path, "/repo/" + path)
    assert not parsed.parse_errors, parsed.parse_errors
    config, error = load_config_from_toml("require_tier_tags = false\n", "/repo")
    assert error is None, error
    found: list[Violation] = list(evaluate_parsed_file(parsed, config))
    return [entry.line for entry in found if entry.category == "type-laundering"]


@unittest.skipUnless(HAS_TREE_SITTER, "Optional tree-sitter engine dependencies not installed")
class TypeGuardLaunderingTests(unittest.TestCase):
    def test_double_cast_inside_type_guard_is_exempt(self) -> None:
        source = (
            "export function isThenable<T>(obj: unknown): obj is Promise<T> {\n"
            "  return !!obj && (obj as unknown as Promise<T>).then !== undefined;\n"
            "}\n"
            "export const isBox = (value: unknown): value is Box =>\n"
            "  (value as unknown as Box).kind === 'box';\n"
        )
        self.assertEqual(laundering_lines(source, "src/guards.ts"), [])

    def test_double_cast_outside_a_type_guard_is_still_flagged(self) -> None:
        source = (
            "export function asBox(value: unknown): Box {\n"
            "  return value as unknown as Box;\n"
            "}\n"
            "export function isBox(value: unknown): boolean {\n"
            "  return (value as unknown as Box).kind === 'box';\n"
            "}\n"
        )
        self.assertEqual(laundering_lines(source, "src/guards.ts"), [2, 5])


@unittest.skipUnless(HAS_TREE_SITTER, "Optional tree-sitter engine dependencies not installed")
class IdentityLaunderingTests(unittest.TestCase):
    def test_double_cast_compared_by_identity_is_exempt(self) -> None:
        source = (
            "export class Store {\n"
            "  public remove(o: unknown): boolean {\n"
            "    if ((o as unknown as Store) === this) {\n"
            "      return true;\n"
            "    }\n"
            "    return (o as unknown as Store) !== this;\n"
            "  }\n"
            "}\n"
        )
        self.assertEqual(laundering_lines(source, "src/store.ts"), [])

    def test_double_cast_read_for_its_members_is_still_flagged(self) -> None:
        source = (
            "export function shape(raw: unknown): boolean {\n"
            "  const same = raw as unknown as Store;\n"
            "  return (raw as unknown as Shape).kind === 'circle';\n"
            "}\n"
        )
        self.assertEqual(laundering_lines(source, "src/shape.ts"), [2, 3])


@unittest.skipUnless(HAS_TREE_SITTER, "Optional tree-sitter engine dependencies not installed")
class FeatureProbeLaunderingTests(unittest.TestCase):
    def test_cast_inside_typeof_function_check_is_exempt(self) -> None:
        source = (
            "export function ready(host: unknown): boolean {\n"
            "  return typeof (host as unknown as Hook).onReady === 'function';\n"
            "}\n"
        )
        self.assertEqual(laundering_lines(source, "src/ready.ts"), [])

    def test_cast_bound_then_probed_by_the_next_statement_is_exempt(self) -> None:
        source = (
            "export function decodeHex(hex: string): Uint8Array {\n"
            "  const fromHex = (Uint8Array as unknown as Hex).fromHex;\n"
            "  if (typeof fromHex === 'function') {\n"
            "    return fromHex.call(Uint8Array, hex);\n"
            "  }\n"
            "  return new Uint8Array();\n"
            "}\n"
        )
        self.assertEqual(laundering_lines(source, "src/hex.ts"), [])

    def test_bound_cast_without_a_probe_is_still_flagged(self) -> None:
        source = (
            "export function decodeHex(hex: string): Uint8Array {\n"
            "  const fromHex = (Uint8Array as unknown as Hex).fromHex;\n"
            "  return fromHex.call(Uint8Array, hex);\n"
            "}\n"
        )
        self.assertEqual(laundering_lines(source, "src/hex.ts"), [2])

    def test_probe_of_another_name_or_a_non_function_check_is_still_flagged(self) -> None:
        other_name = (
            "export function decodeHex(hex: string): Uint8Array {\n"
            "  const fromHex = (Uint8Array as unknown as Hex).fromHex;\n"
            "  if (typeof other === 'function') {\n"
            "    return fromHex.call(Uint8Array, hex);\n"
            "  }\n"
            "  return new Uint8Array();\n"
            "}\n"
        )
        self.assertEqual(laundering_lines(other_name, "src/hex.ts"), [2])
        string_check = (
            "export function label(host: unknown): boolean {\n"
            "  return typeof (host as unknown as Hook).onReady === 'string';\n"
            "}\n"
        )
        self.assertEqual(laundering_lines(string_check, "src/label.ts"), [2])

    def test_probe_two_statements_later_is_not_immediate(self) -> None:
        source = (
            "export function decodeHex(hex: string): Uint8Array {\n"
            "  const fromHex = (Uint8Array as unknown as Hex).fromHex;\n"
            "  const size = hex.length;\n"
            "  if (typeof fromHex === 'function') {\n"
            "    return fromHex.call(Uint8Array, hex, size);\n"
            "  }\n"
            "  return new Uint8Array();\n"
            "}\n"
        )
        self.assertEqual(laundering_lines(source, "src/hex.ts"), [2])


if __name__ == "__main__":
    unittest.main()
