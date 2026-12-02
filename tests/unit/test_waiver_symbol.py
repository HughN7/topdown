"""F11: an approved waiver stays on the symbol it was approved on; moving it makes it pending."""

from __future__ import annotations

from tests.unit._gitrepo import GitRepoCase
from topdown.core.report.waiver_gate import moved_waiver_lines, pending_waiver_lines
from topdown.shell.trust import write_trust

from ._oracle import parse

T = "require_tier_tags = false\n"
W = '# topdown-ignore(CANON-05/nested-ternary, reason="legacy wire format")\n'
BODY = "    return (1 if a else 2) if a else 3\n"
WAIVED_F = W + "def f(a: int) -> int:\n" + BODY
FIXED_F = "def f(a: int) -> int:\n    return a\n"
MOVED = FIXED_F + "\n\n" + W + "def g(a: int) -> int:\n" + BODY
TERNARY = "nested-ternary"
ALPHA_WAIVED = (
    "class Alpha:\n    "
    + W.replace("\n", "\n    ").rstrip(" ")
    + "    def run(self, a: int) -> int:\n    "
    + BODY
    + "\n\nclass Beta:\n    def run(self, a: int) -> int:\n        return a\n"
)
BETA_WAIVED = (
    "class Alpha:\n    def run(self, a: int) -> int:\n        return a\n"
    + "\n\nclass Beta:\n    "
    + W.replace("\n", "\n    ").rstrip(" ")
    + "    def run(self, a: int) -> int:\n    "
    + BODY
)
MOVED_NOTICE = "moved or was renamed onto a different symbol"


class WaiverSymbolUnitTests(GitRepoCase):
    def test_same_symbol_shifted_lines_is_approved(self) -> None:
        parsed = parse("X = 1\n\n" + WAIVED_F, "src/m.py")
        self.assertEqual(pending_waiver_lines(parsed, WAIVED_F), ())

    def test_renamed_function_with_waiver_kept_is_pending(self) -> None:
        # Deliberate: a rename is a new symbol, so the waiver must be approved again.
        renamed = W + "def h(a: int) -> int:\n" + BODY
        self.assertEqual(pending_waiver_lines(parse(renamed, "src/m.py"), WAIVED_F), (1,))

    def test_two_waivers_on_one_symbol_need_two_at_base(self) -> None:
        twice = W + W + "def f(a: int) -> int:\n" + BODY
        self.assertEqual(pending_waiver_lines(parse(twice, "src/m.py"), WAIVED_F), (2,))


class WaiverOwnerTests(GitRepoCase):
    def test_waiver_moved_between_same_named_methods_is_pending(self) -> None:
        pending = pending_waiver_lines(parse(BETA_WAIVED, "src/m.py"), ALPHA_WAIVED)
        self.assertEqual(len(pending), 1)

    def test_waiver_kept_on_its_method_is_approved(self) -> None:
        self.assertEqual(pending_waiver_lines(parse(ALPHA_WAIVED, "src/m.py"), ALPHA_WAIVED), ())

    def test_rename_is_reported_as_moved_not_new(self) -> None:
        renamed = W + "def h(a: int) -> int:\n" + BODY
        parsed = parse(renamed, "src/m.py")
        self.assertEqual(moved_waiver_lines(parsed, (1,), parse(WAIVED_F, "src/m.py")), (1,))
        self.assertEqual(moved_waiver_lines(parsed, (1,), parse(FIXED_F, "src/m.py")), ())
        self.assertEqual(moved_waiver_lines(parsed, (1,), None), ())

    def test_hook_blocks_waiver_moved_between_methods(self) -> None:
        self.write("topdown.toml", T)
        self.write("a.py", ALPHA_WAIVED)
        self.commit_all()
        write_trust(self.root)
        self.write("a.py", BETA_WAIVED)
        code, _, err = self.hook(self.root / "a.py")
        self.assertEqual(code, 2)
        self.assertIn(MOVED_NOTICE, err)
        self.assertEqual(self.stop().returncode, 2)

    def test_hook_says_new_for_a_waiver_with_no_base_twin(self) -> None:
        self.write("topdown.toml", T)
        self.write("a.py", FIXED_F)
        self.commit_all()
        write_trust(self.root)
        self.write("a.py", WAIVED_F)
        _, _, err = self.hook(self.root / "a.py")
        self.assertIn("is new since the base", err)


class WaiverSymbolHookTests(GitRepoCase):
    def _start(self) -> None:
        self.write("topdown.toml", T)
        self.write("a.py", WAIVED_F)
        self.commit_all()
        write_trust(self.root)

    def test_hook_blocks_waiver_moved_to_new_function(self) -> None:
        self._start()
        self.write("a.py", MOVED)
        code, _, err = self.hook(self.root / "a.py")
        self.assertEqual(code, 2)
        self.assertIn(TERNARY, err)
        self.assertIn(MOVED_NOTICE, err)

    def test_stop_lists_waiver_moved_to_new_function_as_pending(self) -> None:
        self._start()
        self.write("a.py", MOVED)
        result = self.stop()
        self.assertEqual(result.returncode, 2)
        self.assertIn(TERNARY, result.stderr)
        self.assertIn("a.py", result.stderr)

    def test_hook_keeps_base_waiver_when_code_is_added_above(self) -> None:
        self._start()
        self.write("a.py", "LIMIT = 3\n\n\n" + WAIVED_F)
        self.assertEqual(self.hook(self.root / "a.py")[0], 0)
