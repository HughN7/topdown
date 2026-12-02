"""Hook config provenance: name where a stricter approved config came from (design item 3)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from unittest import mock

from tests.unit._gitrepo import GitRepoCase
from tests.unit._phrases import BANNED_PHRASES
from topdown.core.config import ThresholdConfig, TopdownConfig
from topdown.core.hook_config import HookConfig
from topdown.shell import runner
from topdown.shell.base_config import BaseOrigin
from topdown.shell.config_origin import origin_phrase, stricter_than_disk_notes
from topdown.shell.git import BaseRef, is_git_ignored
from topdown.shell.hook_basis import HookBasis, basis_for, judged_config
from topdown.shell.trust import write_trust

IGNORED = "git-ignored or not committed"
TIER_HINT = "require_tier_tags = false"
WEAKER_THAN_DEFAULT = "[thresholds]\nmax_function_lines = 200\n"  # weaker than the built-in default
TWO_FUNCTIONS = "def g(v: int) -> int:\n    return v\n\n\ndef h(v: int) -> int:\n    return g(v)\n"


def _basis(
    baseline: TopdownConfig, current: TopdownConfig, origin: BaseOrigin = "base"
) -> HookBasis:
    return HookBasis(BaseRef("origin/main", "remote"), current, baseline, "a.py", "a.py", origin)


def _tiers(value: bool) -> TopdownConfig:
    return TopdownConfig(thresholds=ThresholdConfig(require_tier_tags=value))


class OriginNoteTests(GitRepoCase):
    def test_remote_base_names_origin(self) -> None:
        baseline = replace(TopdownConfig(), order="callees-first")
        current = replace(TopdownConfig(), order="callers-first")
        notes = stricter_than_disk_notes(_basis(baseline, current, "base"), self.root)
        self.assertEqual(len(notes), 1)
        self.assertIn("remote base", notes[0])
        self.assertIn("callees-first", notes[0])

    def test_trust_copy_names_origin(self) -> None:
        notes = stricter_than_disk_notes(_basis(_tiers(True), _tiers(False), "trust"), self.root)
        self.assertEqual(len(notes), 1)
        self.assertIn("trust copy", notes[0])
        self.assertIn("require_tier_tags", notes[0])

    def test_defaults_origin_with_ignored_toml(self) -> None:
        with mock.patch("topdown.shell.config_origin.is_git_ignored", return_value=True):
            notes = stricter_than_disk_notes(
                _basis(_tiers(True), _tiers(False), "defaults"), self.root
            )
        self.assertEqual(len(notes), 1)
        self.assertIn(IGNORED, notes[0])
        self.assertIn(
            "a human un-ignores and commits topdown.toml, then runs `topdown trust`", notes[0]
        )
        self.assertIn("topdown trust", notes[0])
        self.assertIn("a human", notes[0])

    def test_ignored_toml_is_detected_by_git(self) -> None:
        self.write(".gitignore", "topdown.toml\n")
        self.write("topdown.toml", "[thresholds]\nrequire_tier_tags = false\n")
        self.commit_all()
        self.assertTrue(is_git_ignored(self.root, "topdown.toml"))
        notes = stricter_than_disk_notes(_basis(_tiers(True), _tiers(False), "defaults"), self.root)
        self.assertIn(IGNORED, notes[0])

    def test_ignored_hint_never_when_value_equal(self) -> None:
        with mock.patch("topdown.shell.config_origin.is_git_ignored", return_value=True):
            for origin in ("base", "trust", "defaults"):
                with self.subTest(origin=origin):
                    equal = _basis(_tiers(False), _tiers(False), origin)  # type: ignore[arg-type]
                    self.assertEqual(stricter_than_disk_notes(equal, self.root), ())

    def test_origin_same_has_no_note(self) -> None:
        notes = stricter_than_disk_notes(_basis(_tiers(True), _tiers(False), "same"), self.root)
        self.assertEqual(notes, ())

    def test_value_already_set_gets_no_hint(self) -> None:
        with mock.patch("topdown.shell.config_origin.is_git_ignored", return_value=True):
            notes = stricter_than_disk_notes(
                _basis(_tiers(True), _tiers(False), "defaults"), self.root
            )
        for line in notes:
            self.assertNotIn(TIER_HINT, line)
            self.assertNotIn("require_tier_tags = true", line)

    def test_a_looser_approved_value_is_not_a_note(self) -> None:
        notes = stricter_than_disk_notes(_basis(_tiers(False), _tiers(True), "base"), self.root)
        self.assertEqual(notes, ())

    def test_hook_table_differences_are_named(self) -> None:
        baseline = replace(
            TopdownConfig(), hook=HookConfig(block_on="all", budget_ms=900, log=True)
        )
        current = replace(
            TopdownConfig(), hook=HookConfig(block_on="new", budget_ms=500, log=False)
        )
        text = " ".join(stricter_than_disk_notes(_basis(baseline, current, "base"), self.root))
        for name in ("block_on", "budget_ms", "log"):
            self.assertIn(name, text)

    def test_git_check_ignore_failure_is_not_ignored(self) -> None:
        with mock.patch("topdown.shell.git._run_git", return_value=(None, 1)):
            self.assertFalse(is_git_ignored(self.root, "topdown.toml"))
            notes = stricter_than_disk_notes(
                _basis(_tiers(True), _tiers(False), "defaults"), self.root
            )
        self.assertIn("built-in defaults", notes[0])
        self.assertNotIn(IGNORED, notes[0])

    def test_origin_phrase_covers_every_origin(self) -> None:
        self.assertEqual(origin_phrase("base", config_ignored=False), "remote base")
        self.assertEqual(origin_phrase("trust", config_ignored=True), "trust copy")
        self.assertEqual(origin_phrase("defaults", config_ignored=False), "built-in defaults")
        self.assertIn(IGNORED, origin_phrase("defaults", config_ignored=True))

    def test_notes_are_not_hints_to_edit_the_disk(self) -> None:
        for origin in ("base", "trust", "defaults"):
            with mock.patch("topdown.shell.config_origin.is_git_ignored", return_value=True):
                notes = stricter_than_disk_notes(
                    _basis(_tiers(True), _tiers(False), origin),  # type: ignore[arg-type]
                    self.root,
                )
            for line in notes:
                lowered = line.lower()
                self.assertNotRegex(line, r"\b\w+ = (true|false)\b")
                for phrase in BANNED_PHRASES:
                    self.assertNotIn(phrase, lowered)


class EnforcementUnchangedTests(GitRepoCase):
    def _field_case(self) -> Path:
        self.write(".gitignore", "topdown.toml\n.topdown/\n")
        self.write("topdown.toml", WEAKER_THAN_DEFAULT)
        self.write("a.py", "def f(v: int) -> int:\n    return v\n")
        self.commit_all()
        return self.write("b.py", TWO_FUNCTIONS)

    def test_enforcement_unchanged(self) -> None:
        target = self._field_case()
        disk = runner.load_effective_config(self.root, None)[0]
        basis = basis_for(target, disk)
        before = judged_config(basis)
        stricter_than_disk_notes(basis, self.root)
        self.assertEqual(judged_config(basis), before)
        self.assertEqual(basis.baseline.thresholds.max_function_lines, 80)
        self.assertEqual(basis.current.thresholds.max_function_lines, 200)

    def test_approved_true_still_blocks_after_the_disk_says_false(self) -> None:
        self.write("topdown.toml", "[thresholds]\nrequire_tier_tags = true\n")
        self.write("a.py", "# [L0]\ndef f(v: int) -> int:\n    return v\n")
        self.commit_all()
        self.make_remote()
        self.write("topdown.toml", "[thresholds]\nrequire_tier_tags = false\n")
        target = self.write("b.py", TWO_FUNCTIONS)
        code, _out, err = self.hook(target)
        self.assertEqual(code, 2)
        self.assertIn("CANON-01/tier-tag", err)
        self.assertNotIn(TIER_HINT, err)
        self.assertIn("require_tier_tags true (disk false)", err)

    def test_field_case_still_blocks_and_the_hint_is_not_the_disk_value(self) -> None:
        self._field_case()
        self.make_remote()
        long_body = "".join(f"    total += {n}\n" for n in range(90))
        target = self.write(
            "c.py", f"def f(v: int) -> int:\n    total = v\n{long_body}    return total\n"
        )
        code, _out, err = self.hook(target)
        self.assertEqual(code, 2)
        self.assertIn("CANON-01/fn-lines", err)
        self.assertNotIn(TIER_HINT, err)
        self.assertIn(IGNORED, err)


BASE_FIX = "a human merges topdown.toml into the base branch"
BASE_FIX_IGNORED = "a human merges an un-ignored topdown.toml into the base branch"
TRUST_FIX = "a human commits topdown.toml, then runs `topdown trust`"


class FixWordingTests(GitRepoCase):
    def test_remote_base_names_the_merge_never_trust(self) -> None:
        notes = stricter_than_disk_notes(_basis(_tiers(True), _tiers(False), "base"), self.root)
        self.assertIn(BASE_FIX, notes[0])
        self.assertNotIn("topdown trust", notes[0])

    def test_other_origins_name_unignore_commit_trust(self) -> None:
        for origin in ("trust", "defaults"):
            with self.subTest(origin=origin):
                notes = stricter_than_disk_notes(
                    _basis(_tiers(True), _tiers(False), origin),  # type: ignore[arg-type]
                    self.root,
                )
                self.assertIn(TRUST_FIX, notes[0])
                self.assertNotIn("merges", notes[0])

    def test_base_that_misses_the_governing_config_is_not_called_remote_base(self) -> None:
        baseline = replace(_tiers(True), root_posix="/repo")
        current = replace(_tiers(False), root_posix="/repo/pkg")
        notes = stricter_than_disk_notes(_basis(baseline, current, "base"), self.root)
        self.assertNotIn("(the approved config: remote base)", notes[0])
        self.assertIn("does not hold the governing topdown.toml", notes[0])
        self.assertIn(BASE_FIX, notes[0])

    def test_replay_ignored_root_config_fix_clears_the_note(self) -> None:
        self.write(".gitignore", "topdown.toml\n")
        self.write("topdown.toml", WEAKER_THAN_DEFAULT)
        self.write("a.py", "def f(v: int) -> int:\n    return v\n")
        self.commit_all()
        self.make_remote()
        target = self.root / "a.py"
        disk = runner.load_effective_config(self.root, None)[0]
        self.assertTrue(stricter_than_disk_notes(basis_for(target, disk), self.root))
        self.write(".gitignore", "")  # the human's fix: un-ignore, commit, trust
        self.commit_all("config")
        write_trust(self.root)
        disk = runner.load_effective_config(self.root, None)[0]
        self.assertEqual(stricter_than_disk_notes(basis_for(target, disk), self.root), ())

    def test_replay_nested_config_missing_from_base_fix_clears_the_note(self) -> None:
        self.write("topdown.toml", "[thresholds]\nrequire_tier_tags = true\n")
        self.write(".gitignore", "pkg/topdown.toml\n")
        self.write("pkg/topdown.toml", "[thresholds]\nrequire_tier_tags = false\n")
        self.write("pkg/a.py", "def f(v: int) -> int:\n    return v\n")
        self.commit_all()
        self.make_remote()
        target = self.root / "pkg" / "a.py"
        disk = runner.load_effective_config(self.root / "pkg", None)[0]
        notes = stricter_than_disk_notes(basis_for(target, disk), Path(disk.root_posix))
        self.assertTrue(notes)
        self.assertNotIn("(the approved config: remote base)", notes[0])
        self.assertIn(BASE_FIX_IGNORED, notes[0])
        self.write(".gitignore", "")  # the human's fix: merge it un-ignored into the base branch
        self.commit_all("config")
        self.git("push", "-q", "origin", "HEAD:main")
        self.git("fetch", "-q", "origin")
        disk = runner.load_effective_config(self.root / "pkg", None)[0]
        again = stricter_than_disk_notes(basis_for(target, disk), Path(disk.root_posix))
        self.assertEqual(again, ())

    def test_stop_names_the_same_origin_root_as_the_edit_hook(self) -> None:
        from topdown.shell import stop_judge

        basis = _basis(_tiers(True), replace(_tiers(False), root_posix="/repo/pkg"))
        run = object.__new__(stop_judge._Run)
        run.root = Path("/repo")
        run.order_notes = []
        with mock.patch("topdown.shell.stop_judge.stricter_than_disk_notes") as notes:
            notes.return_value = ()
            run.note_order(basis)
        notes.assert_called_once_with(basis, Path("/repo/pkg"))

    def test_several_differences_share_one_compact_line(self) -> None:
        baseline = replace(
            TopdownConfig(),
            thresholds=ThresholdConfig(require_tier_tags=True, max_function_lines=40),
            hook=HookConfig(block_on="all", budget_ms=900, log=True),
        )
        current = replace(
            TopdownConfig(),
            thresholds=ThresholdConfig(require_tier_tags=False, max_function_lines=60),
            hook=HookConfig(block_on="new", budget_ms=500, log=False),
        )
        notes = stricter_than_disk_notes(_basis(baseline, current, "base"), self.root)
        self.assertEqual(len(notes), 1)
        for name in ("require_tier_tags", "max_function_lines", "block_on", "budget_ms", "log"):
            self.assertIn(name, notes[0])
        self.assertEqual(notes[0].count(BASE_FIX), 1)
        self.assertNotIn("\n", notes[0])

    def test_order_and_settings_make_at_most_two_lines(self) -> None:
        baseline = replace(_tiers(True), order="callees-first")
        current = replace(_tiers(False), order="callers-first")
        notes = stricter_than_disk_notes(_basis(baseline, current, "trust"), self.root)
        self.assertEqual(len(notes), 2)

    def test_order_note_names_the_fix_for_its_origin(self) -> None:
        baseline = replace(_tiers(False), order="callees-first")
        current = replace(_tiers(False), order="callers-first")
        base = stricter_than_disk_notes(_basis(baseline, current, "base"), self.root)
        trust = stricter_than_disk_notes(_basis(baseline, current, "trust"), self.root)
        self.assertTrue(base[0].endswith(BASE_FIX + "."))
        self.assertNotIn("topdown trust", base[0])
        self.assertTrue(trust[0].endswith(TRUST_FIX + "."))

    def test_a_hint_that_is_not_spent_is_kept(self) -> None:
        from topdown.core.models import Violation
        from topdown.shell.config_origin import OFF_HINT_TAIL, without_spent_tier_hint

        finding = Violation("a.py", 1, "CANON-01", "missing tag -> add" + OFF_HINT_TAIL)
        for approved, disk in ((False, False), (False, True), (True, True)):
            with self.subTest(approved=approved, disk=disk):
                basis = _basis(_tiers(approved), _tiers(disk))
                self.assertEqual(without_spent_tier_hint([finding], basis), (finding,))
        spent = without_spent_tier_hint([finding], _basis(_tiers(True), _tiers(False)))
        self.assertNotIn(OFF_HINT_TAIL, spent[0].message)
