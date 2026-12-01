"""A waiver in a file with no base copy is pending: the hook and Stop both judge past it."""

from __future__ import annotations

from tests.unit._gitrepo import GitRepoCase

T = "require_tier_tags = false\n"
NESTED = "def f(a: int) -> int:\n    return (1 if a else 2) if a else 3\n"
WAIVER = '# topdown-ignore(CANON-05/nested-ternary, reason="legacy wire format")\n'
TERNARY = "CANON-05/nested-ternary"
BLOCKED = 2


class NewFileWaiverTests(GitRepoCase):
    def _start(self) -> None:
        self.write("topdown.toml", T)
        self.write("a.py", "VALUE = 1\n")
        self.commit_all()

    def test_hook_ignores_a_waiver_in_a_brand_new_file(self) -> None:
        self._start()
        code, _, err = self.hook(self.write("fresh.py", WAIVER + NESTED))
        self.assertEqual(code, BLOCKED)
        self.assertIn(TERNARY, err)

    def test_stop_ignores_a_waiver_in_a_brand_new_file(self) -> None:
        self._start()
        self.write("fresh.py", WAIVER + NESTED)
        result = self.stop()
        self.assertEqual(result.returncode, BLOCKED)
        self.assertIn(TERNARY, result.stderr)
