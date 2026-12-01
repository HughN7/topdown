"""Properties 2 and 6: the hook's stricter-config union and the pending-waiver gate."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.conformance.test_conformance import GIT_IDENTITY
from tests.property._runs import config_from
from tests.support.hypothesis_profiles import require_hypothesis, slow_examples

require_hypothesis()

from hypothesis import given, settings  # noqa: E402
from hypothesis import strategies as st  # noqa: E402

from topdown.core.config_overrides import config_for_path  # noqa: E402
from topdown.core.ir.builder import build_parsed_file  # noqa: E402
from topdown.core.models import Violation  # noqa: E402
from topdown.shell import runner  # noqa: E402
from topdown.shell.git import BaseRef  # noqa: E402
from topdown.shell.hook_basis import HookBasis, basis_for, evaluate_under  # noqa: E402
from topdown.shell.hook_judge import judge_target  # noqa: E402
from topdown.shell.trust import write_trust  # noqa: E402

SOURCE = (
    "def deep(a, b):\n    if a:\n        if b:\n            if a > b:\n                return 1\n"
    "    return 0\n\n\n"
    "def wide(one, two, three, four, five, six, seven):\n    return one\n\n\n"
    "def tern(value):\n    return (1 if value else 2) if value else 3\n\n\n"
    "def silent(value):\n    try:\n        return int(value)\n    except Exception:\n        pass\n"
)
LEVELS = st.sampled_from(("block", "warn", "off"))
RULE_KEYS = ("CANON-05", "CANON-05/nested-ternary", "CANON-03", "LLM-02", "LLM-03", "LLM-06")


@st.composite
def config_texts(draw: st.DrawFn) -> str:
    """A topdown.toml with random thresholds and rule levels (the order key is left alone)."""
    lines = ["[thresholds]", "require_tier_tags = false"]
    lines.append(f"max_nesting_depth = {draw(st.integers(min_value=1, max_value=4))}")
    lines.append(f"max_function_lines = {draw(st.integers(min_value=3, max_value=80))}")
    lines += ["", "[rules]"]
    for key in draw(st.lists(st.sampled_from(RULE_KEYS), unique=True, max_size=4)):
        lines.append(f'"{key}" = "{draw(LEVELS)}"')
    return "\n".join(lines) + "\n"


# [L0] Identity Of A Finding Without Its Path: (Rule, Category, Line, Symbol)
def finding_key(entry: Violation) -> tuple[str, str | None, int, str]:
    return (entry.rule, entry.category, entry.line, entry.symbol)


# [L1] The Blocking Finding Keys Of SOURCE With `baseline` Approved And `current` On Disk
def blocks_under(baseline_text: str, current_text: str) -> set[tuple]:
    current, approved = config_from(current_text), config_from(baseline_text)
    basis = HookBasis(
        BaseRef(None, "none"),
        config_for_path(current, "m.py"),
        config_for_path(approved, "m.py"),
        "m.py",
        "m.py",
        "base",
    )
    parsed = build_parsed_file(SOURCE, "m.py", "/tmp/m.py")
    return {finding_key(f) for f in evaluate_under(parsed, basis) if f.level == "block"}


class StricterConfigUnionProperty(unittest.TestCase):
    @given(config_texts(), config_texts())
    def test_blocks_of_each_config_alone_survive_the_pair(
        self, approved: str, on_disk: str
    ) -> None:
        both = blocks_under(approved, on_disk)
        self.assertLessEqual(blocks_under(approved, approved), both, "approved alone")
        self.assertLessEqual(blocks_under(on_disk, on_disk), both, "on-disk alone")


BASE_TEXT = (
    '# topdown-ignore(CANON-05/nested-ternary, reason="legacy wire format")\n'
    "def legacy(value):\n    return (1 if value else 2) if value else 3\n"
)
EDIT_TEXT = (
    BASE_TEXT
    + "\n\ndef fresh(value):\n    return (1 if value else 2) if value else 3\n"
    + "\n\ndef other(value):\n    return (3 if value else 4) if value else 5\n"
)
WAIVERS = (
    '# topdown-ignore(CANON-05/nested-ternary, reason="needed")',
    '# topdown-ignore(CANON-05, reason="needed")',
    '# topdown-ignore(LLM-03, reason="needed")',
)
EDIT_LINES = EDIT_TEXT.split("\n")


class PendingWaiverProperty(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        ceiling = mock.patch.dict(os.environ, {"GIT_CEILING_DIRECTORIES": tempfile.gettempdir()})
        ceiling.start()
        cls.addClassCleanup(ceiling.stop)
        cls.root = Path(temp.name).resolve()
        cls.target = cls.root / "a.py"
        (cls.root / "topdown.toml").write_text("require_tier_tags = false\n", encoding="utf-8")
        cls.target.write_text(BASE_TEXT, encoding="utf-8")
        for args in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-q", "-m", "base"]):
            subprocess.run(["git", *GIT_IDENTITY, *args], cwd=cls.root, check=True)
        write_trust(cls.root)

    def _blocks(self, text: str) -> int:
        self.target.write_text(text, encoding="utf-8")
        config = runner.load_effective_config(self.root, None)[0]
        basis = basis_for(self.target, config)
        parsed = build_parsed_file(text, basis.rel_current, str(self.target))
        return len(judge_target(self.target, parsed, basis).verdict.blocking)

    @settings(max_examples=slow_examples(15, 150))
    @given(
        st.lists(st.tuples(st.integers(0, len(EDIT_LINES)), st.sampled_from(WAIVERS)), max_size=4)
    )
    def test_a_waiver_absent_from_the_base_never_reduces_blocks(self, insertions) -> None:
        without = self._blocks(EDIT_TEXT)
        lines = list(EDIT_LINES)
        for position, waiver in sorted(insertions, reverse=True):
            lines.insert(position, waiver)
        self.assertGreaterEqual(self._blocks("\n".join(lines)), without)


if __name__ == "__main__":
    unittest.main()
