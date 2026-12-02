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

IGNORED = "git-ignored or not committed"
TIER_HINT = "require_tier_tags = false"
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
        self.assertIn("un-ignore and commit topdown.toml", notes[0])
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
        self.write("topdown.toml", "[thresholds]\nrequire_tier_tags = false\n")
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
        self.assertTrue(basis.baseline.thresholds.require_tier_tags)
        self.assertFalse(basis.current.thresholds.require_tier_tags)

    def test_field_case_still_blocks_and_the_hint_is_not_the_disk_value(self) -> None:
        target = self._field_case()
        self.make_remote()
        code, _out, err = self.hook(target)
        self.assertEqual(code, 2)
        self.assertIn("CANON-01/tier-tag", err)
        self.assertNotIn(TIER_HINT, err)
        self.assertIn(IGNORED, err)
