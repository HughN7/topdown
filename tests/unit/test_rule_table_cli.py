"""`topdown rules --table`: a language default that differs from the base is noted on its row."""

from __future__ import annotations

import unittest
from contextlib import redirect_stdout
from io import StringIO
from types import MappingProxyType
from unittest import mock

from topdown.core.lang_adapters import ADAPTERS, LanguageAdapter
from topdown.core.rule_table import RULE_TABLE
from topdown.shell.assets import run_rule_table_cli

RECURSION = "CANON-05/recursion"


def _table_lines() -> list[str]:
    out = StringIO()
    with redirect_stdout(out):
        code = run_rule_table_cli(["--table"])
    if code != 0:
        raise AssertionError(f"rules --table exited {code}")
    return out.getvalue().splitlines()


class RuleTableLanguageNoteTests(unittest.TestCase):
    def test_only_the_overridden_row_gets_a_language_note(self) -> None:
        fake = LanguageAdapter(
            name="python", default_rule_levels=MappingProxyType({RECURSION: "off"})
        )
        with mock.patch.dict(ADAPTERS, {"python": fake}):
            lines = _table_lines()
        self.assertEqual(len(lines), len(RULE_TABLE))
        noted = [line for line in lines if "{python:" in line]
        self.assertEqual(len(noted), 1, noted)
        self.assertTrue(noted[0].startswith(f"{RECURSION}  "), noted[0])
        self.assertTrue(noted[0].endswith("{python: off}"), noted[0])

    def test_shipped_languages_add_no_notes_to_the_table(self) -> None:
        lines = _table_lines()
        self.assertEqual(len(lines), len(RULE_TABLE))
        # Why: a summary may hold braces of its own, so look for a language note, `{name: level}`.
        notes = [line for line in lines if any(f"{{{name}: " in line for name in ADAPTERS)]
        self.assertEqual(notes, [])


if __name__ == "__main__":
    unittest.main()
