"""LLM-07/test-branching fires on reads of test env flags in runtime code, never on writes (H8)."""

from __future__ import annotations

import unittest

from tests.support.twins import assert_exempt, rule_findings
from topdown.core.config import TopdownConfig
from topdown.core.ir.builder import build_parsed_file
from topdown.core.rules import llm07_tests
from topdown.core.rules.registry import evaluate_parsed_file

DEFAULT = TopdownConfig()


def llm07_lines(source: str, path: str) -> list[int]:
    parsed = build_parsed_file(source, path, path)
    found = evaluate_parsed_file(
        parsed, DEFAULT, block_rules=llm07_tests.BLOCK_RULES, file_rules=()
    )
    return [violation.line for violation in found if violation.rule == "LLM-07"]


class JsEnvFlagReadTests(unittest.TestCase):
    def test_reading_process_env_test_flags_in_runtime_code(self) -> None:
        source = (
            "export function mode(): string {\n"
            "  if (process.env.TEST) {\n    return 'test';\n  }\n"
            "  return 'prod';\n}\n"
        )
        self.assertEqual(llm07_lines(source, "src/runtime.ts"), [2])

    def test_reading_process_env_vitest_flags_in_runtime_code(self) -> None:
        source = "export function mode(): boolean {\n  return process.env.VITEST === 'true';\n}\n"
        self.assertEqual(llm07_lines(source, "src/runtime.ts"), [2])


class JsEnvFlagWriteTests(unittest.TestCase):
    def test_assigning_test_env_flags_is_not_a_branch(self) -> None:
        source = (
            "export function boot(): void {\n"
            "  process.env.TEST = 'true';\n"
            "  process.env.VITEST = 'true';\n"
            "  process.env.NODE_ENV ??= 'test';\n}\n"
        )
        self.assertEqual(llm07_lines(source, "src/cli-api.ts"), [])

    # [L0] One change (the TEST assignment becomes a read that guards a branch) fires the rule
    def test_reading_the_test_flag_in_a_branch_fires_on_that_line(self) -> None:
        exempt = (
            "export function boot(): void {\n"
            "  process.env.TEST = 'true';\n"
            "  process.env.VITEST = 'true';\n"
            "  process.env.NODE_ENV ??= 'test';\n}\n"
        )
        assert_exempt(
            self,
            lambda text: rule_findings(text, "src/cli-api.ts", "LLM-07"),
            exempt.replace(
                "  process.env.TEST = 'true';\n",
                "  if (process.env.TEST) process.env.VITEST = 'true';\n",
            ),
            exempt,
            expected=(2, "LLM-07/test-branching"),
        )


class PythonEnvMarkerTests(unittest.TestCase):
    def test_reading_env_marker_flags_in_runtime_code(self) -> None:
        source = (
            "import os\n\n\ndef mode() -> str:\n"
            "    if os.environ.get('UNITTEST_RUNNING'):\n        return 'test'\n"
            "    return 'prod'\n"
        )
        self.assertEqual(llm07_lines(source, "runtime.py"), [5])

    def test_writing_env_marker_is_not_a_branch(self) -> None:
        source = "import os\n\n\ndef boot() -> None:\n    os.environ['UNITTEST_RUNNING'] = '1'\n"
        self.assertEqual(llm07_lines(source, "runtime.py"), [])


if __name__ == "__main__":
    unittest.main()
