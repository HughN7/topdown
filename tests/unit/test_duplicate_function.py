"""LLM-08/duplicate-function: cross-file shape duplicates, check-only (never the per-edit hook)."""

from __future__ import annotations

import time
import unittest

from tests.unit._oracle import parse
from topdown.core.config import load_config_from_toml
from topdown.core.rules.llm08_crossfile import (
    DUPLICATE_FUNCTION_MESSAGE,
    duplicate_function_findings,
)
from topdown.core.rules.registry import evaluate_parsed_file

KEY = ("LLM-08", "duplicate-function")
SIX_STATEMENTS = (
    "def {name}({arg}):\n"
    "    first = {arg} + 1\n"
    "    second = first * 2\n"
    "    third = second - 3\n"
    "    fourth = third + first\n"
    "    fifth = fourth * second\n"
    "    return fifth\n"
)
FIVE_STATEMENTS = (
    "def {name}({arg}):\n"
    "    first = {arg} + 1\n"
    "    second = first * 2\n"
    "    third = second - 3\n"
    "    fourth = third + first\n"
    "    return fourth\n"
)


def _config(toml_text: str | None = None):
    config, error = load_config_from_toml(
        toml_text or "[thresholds]\nrequire_tier_tags = false\n", "/repo"
    )
    assert error is None, error
    return config


def _found(sources: dict[str, str], toml_text: str | None = None):
    parsed = [parse(source, path) for path, source in sources.items()]
    return duplicate_function_findings(parsed, _config(toml_text))


class DuplicateFunctionTests(unittest.TestCase):
    def test_renamed_copy_across_files_flagged(self) -> None:
        found = _found(
            {
                "a.py": SIX_STATEMENTS.format(name="alpha", arg="value"),
                "b.py": SIX_STATEMENTS.format(name="beta", arg="other"),
            }
        )
        self.assertEqual([(entry.rule, entry.category) for entry in found], [KEY])
        self.assertEqual((found[0].path, found[0].line), ("b.py", 1))
        self.assertEqual(
            found[0].message,
            DUPLICATE_FUNCTION_MESSAGE.format(path="a.py", name="alpha", line=1),
        )
        self.assertEqual(found[0].level, "warn")

    def test_same_file_not_this_rule(self) -> None:
        source = SIX_STATEMENTS.format(name="alpha", arg="value") + "\n\n"
        source += SIX_STATEMENTS.format(name="beta", arg="other")
        self.assertEqual(_found({"a.py": source}), ())

    def test_below_floor_ignored(self) -> None:
        found = _found(
            {
                "a.py": FIVE_STATEMENTS.format(name="alpha", arg="value"),
                "b.py": FIVE_STATEMENTS.format(name="beta", arg="other"),
            }
        )
        self.assertEqual(found, ())

    def test_waiver_on_target_suppresses(self) -> None:
        waived = '# topdown-ignore(LLM-08/duplicate-function, reason="vendored copy for tests")\n'
        found = _found(
            {
                "a.py": SIX_STATEMENTS.format(name="alpha", arg="value"),
                "b.py": waived + SIX_STATEMENTS.format(name="beta", arg="other"),
            }
        )
        self.assertEqual(found, ())

    def test_rule_off_in_config_drops_it(self) -> None:
        found = _found(
            {
                "a.py": SIX_STATEMENTS.format(name="alpha", arg="value"),
                "b.py": SIX_STATEMENTS.format(name="beta", arg="other"),
            },
            '[rules]\n"LLM-08/duplicate-function" = "off"\n',
        )
        self.assertEqual(found, ())

    def test_many_duplicates_in_big_files_stay_fast(self) -> None:
        def source(prefix: str) -> str:
            return "\n".join(
                SIX_STATEMENTS.format(name=f"{prefix}{index}", arg="value") + "\n"
                for index in range(300)
            )

        parsed = [parse(source("alpha"), "a.py"), parse(source("beta"), "b.py")]
        self.assertGreaterEqual(len(source("alpha").splitlines()), 2600)
        start = time.perf_counter()
        found = duplicate_function_findings(parsed, _config())
        self.assertLess(time.perf_counter() - start, 2.0)
        self.assertGreaterEqual(len(found), 300)

    def test_hook_does_not_run_it(self) -> None:
        config = _config()
        for path, name in (("a.py", "alpha"), ("b.py", "beta")):
            parsed = parse(SIX_STATEMENTS.format(name=name, arg="value"), path)
            keys = {(entry.rule, entry.category) for entry in evaluate_parsed_file(parsed, config)}
            self.assertNotIn(KEY, keys)


if __name__ == "__main__":
    unittest.main()
