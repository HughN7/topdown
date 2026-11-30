"""HookBasis: hooks judge under the stricter of the base-ref and on-disk config (R7, I3).

The order direction is not a strictness, so the hooks use the approved (base) value in place of
the on-disk one.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from unittest import mock

from tests.unit._gitrepo import GitRepoCase
from tests.unit._oracle import parse, run_cli
from topdown.core.config import TopdownConfig
from topdown.core.models import Violation
from topdown.core.rules.registry import evaluate_parsed_file
from topdown.shell import runner
from topdown.shell.hook_basis import (
    HookBasis,
    basis_for,
    evaluate_under,
    is_excluded_under,
    judged_config,
)
from topdown.shell.trust import write_trust

T = "require_tier_tags = false\n"
NESTED = "def f(a: int) -> int:\n    return (1 if a else 2) if a else 3\n"
TERNARY = "nested-ternary"
OFF = '[rules]\n"CANON-05" = "off"\n'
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


def _keys(found: Sequence[Violation]) -> list[str]:
    return [f"{entry.rule}/{entry.category}" for entry in found]


class HookBasisTests(GitRepoCase):
    def _disk(self, directory: Path | None = None) -> TopdownConfig:
        return runner.load_effective_config(directory or self.root, None)[0]

    def _found(self, name: str, rel: str | None = None, source: str = NESTED) -> list[Violation]:
        target = self.root / name
        basis = basis_for(target, self._disk(target.parent))
        found = evaluate_under(parse(source, rel or basis.rel_current), basis)
        return [entry for entry in found if entry.category == TERNARY]

    def _base_then_disk(self, base: str, disk: str) -> None:
        self.write("topdown.toml", base)
        self.write("a.py", NESTED)
        self.commit_all()
        self.write("topdown.toml", disk)

    def test_loosened_level_is_tightened(self) -> None:
        self._base_then_disk(T, T + '[rules]\n"CANON-05" = "off"\n')
        found = self._found("a.py")
        self.assertEqual([entry.level for entry in found], ["block"])

    def test_tightened_level_applies(self) -> None:
        self._base_then_disk(T + '[rules]\n"CANON-05/nested-ternary" = "warn"\n', T)
        self.assertEqual([entry.level for entry in self._found("a.py")], ["block"])

    def test_override_off_is_tightened(self) -> None:
        off = '[[overrides]]\npaths = ["a.py"]\nrules = { "CANON-05" = "off" }\n'
        self._base_then_disk(T, T + off)
        self.assertEqual([entry.level for entry in self._found("a.py")], ["block"])

    def test_base_override_block_survives_its_removal(self) -> None:
        block = '[[overrides]]\npaths = ["a.py"]\nrules = { "CANON-05" = "block" }\n'
        self._base_then_disk(T + '[rules]\n"CANON-05" = "warn"\n' + block, T)
        self.assertEqual([entry.level for entry in self._found("a.py")], ["block"])

    def test_nested_config_is_tightened(self) -> None:
        self.write("topdown.toml", T)
        self.write("src/gen/sloppy.py", NESTED)
        self.commit_all()
        off = '[rules]\n"CANON-01" = false\n"CANON-03" = false\n"CANON-05" = false\n'
        self.write("src/gen/topdown.toml", T + off)
        target = self.root / "src/gen/sloppy.py"
        basis = basis_for(target, self._disk(target.parent))
        self.assertEqual((basis.rel_current, basis.rel_base), ("sloppy.py", "src/gen/sloppy.py"))
        found = [
            e for e in evaluate_under(parse(NESTED, "sloppy.py"), basis) if e.category == TERNARY
        ]
        self.assertEqual([(e.path, e.level) for e in found], [("sloppy.py", "block")])

    def test_budget_floor(self) -> None:
        self._base_then_disk(T, T + "[hook]\nbudget_ms = 1\n")
        basis = basis_for(self.root / "a.py", self._disk())
        self.assertEqual(judged_config(basis).hook.budget_ms, 1500)
        self._base_then_disk(T + "[hook]\nbudget_ms = 1\n", T + "[hook]\nbudget_ms = 1\n")
        basis = basis_for(self.root / "a.py", self._disk())
        self.assertEqual(judged_config(basis).hook.budget_ms, 500)

    def test_exclude_needs_both(self) -> None:
        self.write("src/a.py", NESTED)
        self._base_then_disk(T, T + 'exclude_dirs = ["src"]\n')
        basis = basis_for(self.root / "src/a.py", self._disk())
        self.assertFalse(is_excluded_under(basis))
        self._base_then_disk(T + 'exclude_dirs = ["src"]\n', T + 'exclude_dirs = ["src"]\n')
        basis = basis_for(self.root / "src/a.py", self._disk())
        self.assertTrue(is_excluded_under(basis))

    def test_same_config_evaluates_once(self) -> None:
        self._base_then_disk(T, T)
        basis = basis_for(self.root / "a.py", self._disk())
        target = "topdown.shell.hook_basis.evaluate_parsed_file"
        with mock.patch(target, wraps=evaluate_parsed_file) as spy:
            evaluate_under(parse(NESTED, "a.py"), basis)
        self.assertEqual(spy.call_count, 1)

    def test_nested_trust_file_does_not_steer_the_base(self) -> None:
        self.write("topdown.toml", T)
        self.write("src/gen/a.py", NESTED)
        self.commit_all()
        plain = basis_for(self.root / "src/gen/a.py", self._disk())
        self.write("src/gen/.topdown/trust.toml", 'commit = ""\n')
        nested = basis_for(self.root / "src/gen/a.py", self._disk())
        self.assertEqual(nested.base, plain.base)
        self.assertEqual(judged_config(nested).hook, judged_config(plain).hook)

    def test_tampered_root_trust_means_no_base(self) -> None:
        self.write("topdown.toml", T)
        self.write("a.py", NESTED)
        self.commit_all()
        write_trust(self.root)
        trust = self.root / ".topdown" / "trust.toml"
        trust.write_text(trust.read_text(encoding="utf-8") + "garbage = [\n", encoding="utf-8")
        basis = basis_for(self.root / "a.py", self._disk())
        self.assertIsNone(basis.base.ref)
        self.assertNotEqual(basis.base.notice, "")
        self.assertEqual(basis.origin, "defaults")

    def test_hash_mismatch_means_no_base(self) -> None:
        self.write("topdown.toml", T)
        self.write("a.py", NESTED)
        self.commit_all()
        record, _ = write_trust(self.root)
        trust = self.root / ".topdown" / "trust.toml"
        text = trust.read_text(encoding="utf-8")
        trust.write_text(text.replace(record.config_hash, "0" * 64), encoding="utf-8")
        basis = basis_for(self.root / "a.py", self._disk())
        self.assertIsNone(basis.base.ref)
        self.assertNotEqual(basis.base.notice, "")

    def test_amended_trust_commit_never_falls_back_to_head(self) -> None:
        self.write("topdown.toml", T)
        self.write("a.py", NESTED)
        self.commit_all()
        write_trust(self.root)
        self.write("topdown.toml", T + OFF)
        self.git("add", "topdown.toml", "a.py")
        self.git("commit", "-q", "--amend", "-m", "base")
        basis = basis_for(self.root / "a.py", self._disk())
        self.assertIsNone(basis.base.ref)
        self.assertEqual(basis.origin, "trust")
        self.assertEqual([e.level for e in self._found("a.py")], ["block"])


class OrderFromBaseTests(GitRepoCase):
    """E.20: the order direction comes from the base config; `check` keeps the on-disk one."""

    def _base_then_disk(self, base: str | None, disk: str) -> HookBasis:
        if base is not None:
            self.write("topdown.toml", base)
        self.write("a.py", ORDER_BAD)
        self.commit_all()
        self.write("topdown.toml", disk)
        return basis_for(self.root / "a.py", runner.load_effective_config(self.root, None)[0])

    def test_base_direction_judges_the_edit(self) -> None:
        basis = self._base_then_disk(T + CALLERS_FIRST, T + CALLEES_FIRST)
        self.assertIn("CANON-01/order", _keys(evaluate_under(parse(ORDER_BAD, "a.py"), basis)))
        self.assertNotIn("CANON-01/order", _keys(evaluate_under(parse(ORDER_GOOD, "a.py"), basis)))

    def test_check_keeps_the_on_disk_direction(self) -> None:
        self._base_then_disk(T + CALLERS_FIRST, T + CALLERS_FIRST)
        self.assertIn("CANON-01/order", run_cli("check", "a.py", cwd=self.root).stdout)
        self.write("topdown.toml", T + CALLEES_FIRST)
        self.assertNotIn("CANON-01/order", run_cli("check", "a.py", cwd=self.root).stdout)

    def test_no_base_config_uses_the_built_in_direction(self) -> None:
        basis = self._base_then_disk(None, T + CALLEES_FIRST)
        self.assertEqual(basis.origin, "defaults")
        self.assertIn("CANON-01/order", _keys(evaluate_under(parse(ORDER_BAD, "a.py"), basis)))
