"""Precision exemptions: call-depth mutual recursion, Python package-private, type laundering."""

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

# A three-deep chain hanging off a ping/pong cycle: ping alone reaches call depth 4 without R7.
MUTUAL_CYCLE_SOURCE = (
    "def ping(value: int) -> int:\n"
    "    return pong(value)\n"
    "\n\n"
    "def pong(value: int) -> int:\n"
    "    if value <= 0:\n"
    "        return ping(value)\n"
    "    return step_one(value)\n"
    "\n\n"
    "def step_one(value: int) -> int:\n"
    "    doubled = value * 2\n"
    "    return step_two(doubled)\n"
    "\n\n"
    "def step_two(value: int) -> int:\n"
    "    doubled = value * 2\n"
    "    return step_three(doubled)\n"
    "\n\n"
    "def step_three(value: int) -> int:\n"
    "    first = value + 1\n"
    "    second = first + 1\n"
    "    third = second + 1\n"
    "    return third\n"
)


def analyze(source: str, path: str) -> list[Violation]:
    parsed = build_parsed_file(source, path, "/repo/" + path)
    assert not parsed.parse_errors, parsed.parse_errors
    config, error = load_config_from_toml("require_tier_tags = false\n", "/repo")
    assert error is None, error
    return list(evaluate_parsed_file(parsed, config))


def call_depth_lines(source: str, path: str) -> list[int]:
    return [v.line for v in analyze(source, path) if v.category == "call-depth"]


def dead_private_names(source: str, path: str) -> list[str]:
    return [v.message.split("'")[1] for v in analyze(source, path) if v.category == "dead-private"]


def laundering_lines(source: str, path: str) -> list[int]:
    return [v.line for v in analyze(source, path) if v.category == "type-laundering"]


@unittest.skipUnless(HAS_TREE_SITTER, "Optional tree-sitter engine dependencies not installed")
class R7CallDepthSccTests(unittest.TestCase):
    def test_mutual_recursion_cycle_is_exempt_from_call_depth(self) -> None:
        self.assertEqual(call_depth_lines(MUTUAL_CYCLE_SOURCE, "src/cycle.py"), [])

    def test_caller_outside_the_cycle_is_still_flagged(self) -> None:
        source = (
            MUTUAL_CYCLE_SOURCE
            + "\n\ndef entry(value: int) -> int:\n"
            + "    doubled = value * 2\n"
            + "    return ping(doubled)\n"
        )
        entry_line = source.splitlines().index("def entry(value: int) -> int:") + 1
        self.assertEqual(call_depth_lines(source, "src/cycle.py"), [entry_line])


@unittest.skipUnless(HAS_TREE_SITTER, "Optional tree-sitter engine dependencies not installed")
class R8PythonPackagePrivateTests(unittest.TestCase):
    def test_python_module_level_underscore_name_is_a_warn(self) -> None:
        source = (
            "def _unused_helper(value: int) -> int:\n    return value\n\n\n"
            "def public(value: int) -> int:\n    return value\n"
        )
        self.assertEqual(dead_private_names(source, "src/mod.py"), ["_unused_helper"])
        found = [v for v in analyze(source, "src/mod.py") if v.category == "dead-private"]
        self.assertEqual([v.level for v in found], ["warn"])

    def test_typescript_underscore_helper_is_still_dead_private(self) -> None:
        source = (
            "export function publicApi(): number { return 1; }\n"
            "function _deadTs(): number { return 0; }\n"
        )
        self.assertEqual(dead_private_names(source, "src/api.ts"), ["_deadTs"])


@unittest.skipUnless(HAS_TREE_SITTER, "Optional tree-sitter engine dependencies not installed")
class R9TypeLaunderingTests(unittest.TestCase):
    def test_test_files_and_platform_global_casts_are_exempt(self) -> None:
        self.assertEqual(
            laundering_lines("export const value = raw as unknown as number;\n", "tests/a.test.ts"),
            [],
        )
        global_source = (
            "export const setTimer = globalThis.setTimeout.bind(globalThis) as unknown as "
            "TimeApi['setTimeout'];\n"
            "export const clip = navigator.clipboard as unknown as ClipboardLike;\n"
            "export const host = (window as unknown as HostApi).host;\n"
        )
        self.assertEqual(laundering_lines(global_source, "src/timeApi.ts"), [])

    def test_other_roots_and_production_casts_are_still_flagged(self) -> None:
        source = (
            "export function decode(raw: string): number {\n"
            "  return raw as unknown as number;\n"
            "}\n"
            "export const cached = globalCache as unknown as CacheShape;\n"
        )
        self.assertEqual(laundering_lines(source, "src/decode.ts"), [2, 4])


if __name__ == "__main__":
    unittest.main()
