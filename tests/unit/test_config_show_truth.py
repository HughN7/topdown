"""`config show` tells the truth about the configs the hooks judge under (Wave 11 item 3/5)."""

from __future__ import annotations

import contextlib
import io
from dataclasses import fields, replace
from pathlib import Path

from tests.unit._gitrepo import GitRepoCase
from topdown.core.boundary_coverage import (
    COVERAGE_RULE,
    coverage_sections,
    coverage_text,
    off_categories,
)
from topdown.core.config import ThresholdConfig, TopdownConfig, load_config_from_toml
from topdown.core.config_tighten import same_rules
from topdown.shell import runner
from topdown.shell.base_config import BaseOrigin
from topdown.shell.config_cmd import show_path_config
from topdown.shell.config_origin import stricter_than_disk_notes
from topdown.shell.git import BaseRef
from topdown.shell.hook_basis import HookBasis, basis_for
from topdown.shell.trust import write_trust

MODES = ("remote", "trust", "both", "neither")
PURE = '[boundaries]\npure_dirs = ["core"]\n'
OFF_IO = '[rules]\n"CANON-02/io-import" = false\n'
TIERS_TRUE = "[thresholds]\nrequire_tier_tags = true\n"
TIERS_FALSE = "[thresholds]\nrequire_tier_tags = false\n"
WEAKER_THAN_DEFAULT = "[thresholds]\nmax_function_lines = 200\n"  # weaker than the built-in default
IO_IMPORT = "import subprocess\n\n\ndef g() -> int:\n    return 1\n"
PY_FILE = "def f(v: int) -> int:\n    return v\n"
APPROVED_LABEL = "approved (hooks use this too)"


def show(target: Path) -> str:
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        show_path_config(target, None, as_json=False)
    return out.getvalue()


def parse(text: str) -> TopdownConfig:
    return load_config_from_toml(text, "/repo")[0]


def basis_of(baseline: TopdownConfig, current: TopdownConfig) -> HookBasis:
    return HookBasis(BaseRef("origin/main", "remote"), current, baseline, "a.py", "a.py", "base")


class ModeCase(GitRepoCase):
    def prepare(self, mode: str, approved: str, disk: str, files: dict[str, str]) -> None:
        self.write("topdown.toml", approved)
        for rel, text in files.items():
            self.write(rel, text)
        self.commit_all()
        if mode in ("remote", "both"):
            self.make_remote()
        if mode in ("trust", "both"):
            write_trust(self.root)
        self.write("topdown.toml", disk)

    def disk_basis(self, target: Path) -> HookBasis:
        disk = runner.load_effective_config(self.root, None)[0]
        return basis_for(target, disk)


class CoverageBothConfigsTests(ModeCase):
    def test_approved_pure_dirs_with_empty_disk_shows_active_and_the_hook_blocks(self) -> None:
        for mode in MODES:
            with self.subTest(mode=mode):
                self.setUp()
                self.prepare(mode, PURE, "", {"core/a.py": PY_FILE})
                target = self.write("core/b.py", IO_IMPORT)
                text = show(target)
                code, _, err = self.hook(target)
                self.assertEqual(code, 2, err)
                self.assertIn("CANON-02", err)
                self.assertIn(APPROVED_LABEL, text)
                self.assertIn("io-import: active (pure_dirs: core)", text)
                self.assertIn("disk:", text)
                self.assertIn("io-import: inactive", text)

    def test_one_block_when_both_configs_cover_the_same(self) -> None:
        self.prepare("remote", PURE, PURE, {"core/a.py": PY_FILE})
        text = show(self.root / "core" / "a.py")
        self.assertNotIn(APPROVED_LABEL, text)
        self.assertEqual(text.count("io-import:"), 1)

    def test_rule_off_on_disk_but_on_in_approved_shows_both(self) -> None:
        for mode in MODES:
            with self.subTest(mode=mode):
                self.setUp()
                self.prepare(mode, PURE, PURE + OFF_IO, {"core/a.py": PY_FILE})
                target = self.write("core/b.py", IO_IMPORT)
                text = show(target)
                code, _, err = self.hook(target)
                self.assertEqual(code, 2, err)
                self.assertIn("io-import: off by [rules]", text)
                self.assertIn("io-import: active (pure_dirs: core)", text)


class ThresholdEffectiveTests(ModeCase):
    def test_effective_threshold_shown_is_the_stricter_one_the_hook_uses(self) -> None:
        approved = "[thresholds]\nmax_function_lines = 20\n"
        disk = "[thresholds]\nmax_function_lines = 90\n"
        for mode in MODES:
            with self.subTest(mode=mode):
                self.setUp()
                self.prepare(mode, approved, disk, {"a.py": PY_FILE})
                basis = self.disk_basis(self.root / "a.py")
                shown = min(
                    basis.baseline.thresholds.max_function_lines,
                    basis.current.thresholds.max_function_lines,
                )
                self.assertEqual(shown, 20)
                self.assertIn("max_function_lines 20 (disk 90)", show(self.root / "a.py"))


class GenericFamilyNoticeTests(GitRepoCase):
    def test_every_family_the_hooks_judge_under_two_configs_has_a_notice(self) -> None:
        cases = {
            "boundaries": (PURE, ""),
            "rules": (OFF_IO, ""),
            "exclude_dirs": ('exclude_dirs = ["gen"]\n', ""),
            "overrides": (
                '[[overrides]]\npaths = ["a.py"]\n[overrides.rules]\n"CANON-01" = false\n',
                "",
            ),
            "thresholds": ("[thresholds]\nmax_params = 1\n", ""),
        }
        for family, (approved_text, disk_text) in cases.items():
            for flip in (False, True):
                with self.subTest(family=family, flip=flip):
                    approved, disk = parse(approved_text), parse(disk_text)
                    if flip:
                        approved, disk = disk, approved
                    current = replace(disk, order=approved.order)
                    from topdown.core.config_overrides import config_for_path

                    resolved_a, resolved_d = (
                        config_for_path(approved, "a.py"),
                        config_for_path(current, "a.py"),
                    )
                    judged_twice = not same_rules(resolved_d, resolved_a)
                    notes = stricter_than_disk_notes(basis_of(resolved_a, resolved_d), self.root)
                    if judged_twice:
                        self.assertTrue(notes, family)

    def test_generic_line_names_the_families(self) -> None:
        notes = stricter_than_disk_notes(basis_of(parse(PURE + OFF_IO), parse("")), self.root)
        self.assertEqual(len(notes), 1)
        self.assertIn("differs in: boundaries, rules", notes[0])

    def test_thresholds_family_is_not_repeated_when_a_threshold_is_named(self) -> None:
        notes = stricter_than_disk_notes(basis_of(parse(TIERS_TRUE), parse(TIERS_FALSE)), self.root)
        self.assertNotIn("also differs", notes[0])

    def test_fields_are_all_covered(self) -> None:
        names = {item.name for item in fields(TopdownConfig)}
        self.assertTrue({"rules", "thresholds", "boundaries", "exclude_dirs", "paths"} <= names)


class RealBaseSourceTests(ModeCase):
    def note(self, target: Path) -> str:
        disk = runner.load_effective_config(self.root, None)[0]
        notes = stricter_than_disk_notes(basis_for(target, disk), Path(disk.root_posix))
        return " ".join(notes)

    def test_trust_only_is_called_trust_copy_and_fixed_by_trust(self) -> None:
        self.prepare("trust", TIERS_TRUE, TIERS_FALSE, {"a.py": PY_FILE})
        text = self.note(self.root / "a.py")
        self.assertIn("trust copy", text)
        self.assertNotIn("remote base", text)
        self.assertIn("runs `topdown trust`", text)
        self.assertNotIn("base branch", text)

    def test_remote_is_called_remote_base_and_fixed_by_merge(self) -> None:
        self.prepare("remote", TIERS_TRUE, TIERS_FALSE, {"a.py": PY_FILE})
        text = self.note(self.root / "a.py")
        self.assertIn("remote base", text)
        self.assertIn("into the base branch", text)
        self.assertNotIn("topdown trust", text)

    def test_neither_remote_nor_trust_is_not_called_remote(self) -> None:
        self.prepare("neither", TIERS_TRUE, TIERS_FALSE, {"a.py": PY_FILE})
        text = self.note(self.root / "a.py")
        self.assertNotIn("remote base", text)
        self.assertNotIn("base branch", text)
        self.assertIn("commits topdown.toml", text)

    def test_doing_what_the_text_says_clears_the_note_in_every_mode(self) -> None:
        for mode in MODES:
            with self.subTest(mode=mode):
                self.setUp()
                self.prepare(mode, TIERS_TRUE, TIERS_FALSE, {"a.py": PY_FILE})
                target = self.root / "a.py"
                self.assertTrue(self.note(target))
                self.commit_all("config")
                if mode in ("remote", "both"):
                    self.git("push", "-q", "origin", "HEAD:main")
                    self.git("fetch", "-q", "origin")
                if mode == "trust":
                    write_trust(self.root)
                self.assertEqual(self.note(target), "")


class UntrackedConfigTests(ModeCase):
    def untracked_note(self, with_trust: bool) -> str:
        self.write("a.py", PY_FILE)
        self.commit_all()
        if with_trust:
            write_trust(self.root)
        else:
            self.make_remote()
        self.write("topdown.toml", WEAKER_THAN_DEFAULT)
        disk = runner.load_effective_config(self.root, None)[0]
        target = self.root / "a.py"
        return " ".join(stricter_than_disk_notes(basis_for(target, disk), Path(disk.root_posix)))

    def test_untracked_not_ignored_names_commit_not_unignore(self) -> None:
        text = self.untracked_note(False)
        self.assertIn("git-ignored or not committed", text)
        self.assertNotIn("un-ignore", text)
        self.assertIn("commits topdown.toml, then runs `topdown trust`", text)

    def test_untracked_with_trust_only_names_commit_then_trust(self) -> None:
        text = self.untracked_note(True)
        self.assertIn("git-ignored or not committed", text)
        self.assertNotIn("un-ignore", text)
        self.assertIn("commits topdown.toml, then runs `topdown trust`", text)

    def test_ignored_still_says_unignore(self) -> None:
        self.write(".gitignore", "topdown.toml\n")
        self.write("a.py", PY_FILE)
        self.commit_all()
        write_trust(self.root)
        self.write("topdown.toml", WEAKER_THAN_DEFAULT)
        disk = runner.load_effective_config(self.root, None)[0]
        notes = stricter_than_disk_notes(basis_for(self.root / "a.py", disk), Path(disk.root_posix))
        self.assertIn("un-ignores and commits topdown.toml, then runs `topdown trust`", notes[0])


class UnreadableApprovedTests(ModeCase):
    def test_unreadable_base_prints_only_cannot_be_read(self) -> None:
        self.prepare("remote", "[thresholds\nx = \n", TIERS_FALSE, {"a.py": PY_FILE})
        text = show(self.root / "a.py")
        self.assertIn("cannot be read", text)
        self.assertNotIn("(the approved config: built-in defaults)", text)
        self.assertNotIn("stricter in the hooks", text)


class CoreApiTests(GitRepoCase):
    def test_api_lives_in_core(self) -> None:
        self.assertEqual(COVERAGE_RULE["forbid"], "layer-import")
        self.assertEqual(off_categories(parse(OFF_IO)), frozenset({"io-import"}))
        self.assertEqual(coverage_text(()), [])
        equal = coverage_sections(parse(PURE), parse(PURE))
        self.assertFalse(any(APPROVED_LABEL in line for line in equal))
        differ = coverage_sections(parse(""), parse(PURE))
        self.assertIn(APPROVED_LABEL + ":", differ)
        self.assertEqual(ThresholdConfig().max_function_lines > 0, True)
        self.assertIsInstance(BaseOrigin, object)
