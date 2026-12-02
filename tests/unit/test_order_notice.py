"""The order-direction notice: hooks and Stop judge with the approved direction, not disk's."""

from __future__ import annotations

import json

from tests.unit._gitrepo import GitRepoCase
from tests.unit._phrases import BANNED_PHRASES
from topdown.shell import runner
from topdown.shell.hook_basis import ORDER_DIFFERS_NOTICE, HookBasis, basis_for, order_notice
from topdown.shell.trust import write_trust

T = "require_tier_tags = false\n"
CALLERS_FIRST = 'order = "callers-first"\n'
CALLEES_FIRST = 'order = "callees-first"\n'
ORDER_GOOD = (
    "def orchestrate(value: int) -> int:\n    return leaf_step(value)\n\n\n"
    "def leaf_step(value: int) -> int:\n    return value + 1\n"
)
ORDER_BAD = (
    "def leaf_step(value: int) -> int:\n    return value + 1\n\n\n"
    "def orchestrate(value: int) -> int:\n    return leaf_step(value)\n"
)
NOTICE_PREFIX = ORDER_DIFFERS_NOTICE.split("{", 1)[0]
DIFFERS = ORDER_DIFFERS_NOTICE.format(hook="callers-first", disk="callees-first")


class OrderNoticeHelperTests(GitRepoCase):
    def _basis(self, base: str, disk: str) -> HookBasis:
        self.write("topdown.toml", T + base)
        self.write("a.py", ORDER_GOOD)
        self.commit_all()
        self.write("topdown.toml", T + disk)
        return basis_for(self.root / "a.py", runner.load_effective_config(self.root, None)[0])

    def test_names_both_directions_and_no_wrong_fix(self) -> None:
        line = order_notice(self._basis(CALLERS_FIRST, CALLEES_FIRST))
        self.assertEqual(line, DIFFERS)
        self.assertNotIn("topdown trust", line)  # the origin-specific fix is added by config_origin

    def test_empty_when_the_directions_agree(self) -> None:
        self.assertEqual(order_notice(self._basis(CALLERS_FIRST, CALLERS_FIRST)), "")

    def test_the_notice_has_no_banned_phrases(self) -> None:
        for phrase in BANNED_PHRASES:
            with self.subTest(phrase=phrase):
                self.assertNotIn(phrase, DIFFERS.lower())


class OrderNoticeHookTests(GitRepoCase):
    def _split(self, base: str, disk: str) -> None:
        self.write("topdown.toml", T + base)
        self.write("a.py", ORDER_GOOD)
        self.commit_all()
        self.write("topdown.toml", T + disk)

    def test_a_clean_edit_puts_the_notice_once_in_the_agent_context(self) -> None:
        self._split(CALLERS_FIRST, CALLEES_FIRST)
        code, out, err = self.hook(self.write("a.py", ORDER_GOOD))
        self.assertEqual(code, 0)
        context = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        self.assertEqual(context.count(DIFFERS), 1)
        self.assertNotIn(NOTICE_PREFIX, err)  # exit 0: the agent reads context, not stderr

    def test_a_blocking_edit_names_the_notice_once_on_stderr(self) -> None:
        self._split(CALLERS_FIRST, CALLEES_FIRST)
        code, _, err = self.hook(self.write("a.py", ORDER_BAD))
        self.assertEqual(code, 2)
        self.assertEqual(err.count(DIFFERS), 1)

    def test_the_edit_hook_is_silent_when_the_directions_agree(self) -> None:
        self._split(CALLERS_FIRST, CALLERS_FIRST)
        _, out, err = self.hook(self.write("a.py", ORDER_GOOD))
        self.assertNotIn(NOTICE_PREFIX, out + err)


class OrderNoticeStopTests(GitRepoCase):
    def test_stop_prints_the_notice_once_for_many_files(self) -> None:
        self.write("topdown.toml", T + CALLERS_FIRST)
        self.write("a.py", ORDER_GOOD)
        self.write("b.py", ORDER_GOOD)
        self.commit_all()
        write_trust(self.root)
        self.write("topdown.toml", T + CALLEES_FIRST)
        self.write("a.py", ORDER_GOOD + "\n")
        self.write("b.py", ORDER_GOOD + "\n")
        result = self.stop()
        self.assertEqual((result.stdout + result.stderr).count(DIFFERS), 1)
