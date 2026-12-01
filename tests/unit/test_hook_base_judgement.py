"""The edit hook judges under the approved base config: pushed configs may only tighten (R7)."""

from __future__ import annotations

from unittest import mock

from tests.unit._gitrepo import GitRepoCase
from topdown.shell.trust import write_trust

T = "require_tier_tags = false\n"
CLEAN = "def f(a: int) -> int:\n    return a\n"
NESTED = "def f(a: int) -> int:\n    return (1 if a else 2) if a else 3\n"
OFF = '[rules]\n"CANON-05" = "off"\n'
TERNARY = "CANON-05/nested-ternary"
ORDER = "CANON-01/order"
CALLERS_FIRST = 'order = "callers-first"\n'
CALLEES_FIRST = 'order = "callees-first"\n'
BLOCK_ALL = '[hook]\nblock_on = "all"\n'
ORDER_GOOD = (
    "def orchestrate(value: int) -> int:\n    return leaf_step(value)\n\n\n"
    "def leaf_step(value: int) -> int:\n    return value + 1\n"
)
ORDER_BAD = (
    "def leaf_step(value: int) -> int:\n    return value + 1\n\n\n"
    "def orchestrate(value: int) -> int:\n    return leaf_step(value)\n"
)
BLOCKED = 2


class HookBaseJudgementTests(GitRepoCase):
    def test_the_base_order_direction_judges_the_edit(self) -> None:
        self.write("topdown.toml", T + CALLERS_FIRST)
        self.write("a.py", ORDER_GOOD)
        self.commit_all()
        self.write("topdown.toml", T + CALLEES_FIRST)  # unpushed: flips the direction
        code, _, err = self.hook(self.write("a.py", ORDER_BAD))
        self.assertEqual(code, BLOCKED)
        self.assertIn(ORDER, err)

    def test_a_directory_excluded_by_both_configs_is_not_judged(self) -> None:
        self.write("topdown.toml", T + 'exclude_dirs = ["src"]\n')
        self.write("src/a.py", CLEAN)
        self.commit_all()
        code, out, err = self.hook(self.write("src/a.py", NESTED))
        self.assertEqual(code, 0)
        self.assertNotIn(TERNARY, out + err)

    def test_an_empty_base_config_is_a_real_config(self) -> None:
        self.write("topdown.toml", T + OFF)
        self.write("src/strict/topdown.toml", "")  # empty: every default applies below here
        self.write("src/strict/a.py", CLEAN)
        self.commit_all()
        self.write("src/strict/topdown.toml", T + OFF)  # unpushed loosening
        code, _, err = self.hook(self.write("src/strict/a.py", NESTED))
        self.assertEqual(code, BLOCKED)
        self.assertIn(TERNARY, err)

    def test_a_base_whose_config_cannot_be_read_is_not_trusted_as_the_disk(self) -> None:
        self.write("topdown.toml", T + OFF)
        self.write("a.py", CLEAN)
        self.commit_all()
        target = self.write("a.py", NESTED)
        with mock.patch("topdown.shell.base_config.git_root_of", return_value=None):
            code, _, err = self.hook(target)
        self.assertEqual(code, BLOCKED)
        self.assertIn(TERNARY, err)

    def test_the_stricter_block_on_of_base_and_disk_applies(self) -> None:
        self.write("topdown.toml", T + BLOCK_ALL)
        self.write("a.py", NESTED + "\n\ndef g() -> int:\n    return 1\n")
        self.commit_all()
        self.write("topdown.toml", T)  # unpushed: back to the default block_on = "new"
        code, _, err = self.hook(self.write("a.py", NESTED + "\n\ndef g() -> int:\n    return 2\n"))
        self.assertEqual(code, BLOCKED)
        self.assertIn(TERNARY, err)

    def test_an_unreachable_trust_commit_never_falls_back_to_head(self) -> None:
        self.write("topdown.toml", T)
        self.write("a.py", CLEAN)
        self.commit_all()
        write_trust(self.root)
        self.write("topdown.toml", T + OFF)
        self.git("add", "topdown.toml")
        self.git("commit", "-q", "--amend", "-m", "base")  # the trusted commit is gone
        code, _, err = self.hook(self.write("a.py", NESTED))
        self.assertEqual(code, BLOCKED)
        self.assertIn(TERNARY, err)
