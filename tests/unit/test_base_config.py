from __future__ import annotations

from unittest import mock

from tests.unit._gitrepo import GitRepoCase
from topdown.core.config import TopdownConfig, rule_level
from topdown.core.config_tighten import same_rules
from topdown.shell.base_config import base_config_for
from topdown.shell.git import BaseRef, resolve_base_ref
from topdown.shell.init_toml import workspace_lines
from topdown.shell.runner import load_effective_config
from topdown.shell.trust import write_trust

T = "require_tier_tags = false\n"
BLOCK = '[rules]\n"CANON-05" = "block"\n'
OFF = '[rules]\n"CANON-05" = "off"\n'


class BaseConfigTests(GitRepoCase):
    def _disk(self, directory=None) -> TopdownConfig:
        return load_effective_config(directory or self.root, None)[0]

    def _level(self, cfg: TopdownConfig) -> str:
        return rule_level("CANON-05", "nested-ternary", cfg.rules.overrides)

    def test_from_ref(self) -> None:
        self.write("topdown.toml", T + BLOCK)
        self.commit_all()
        self.write("topdown.toml", T + OFF)
        result = base_config_for(self.root, resolve_base_ref(self.root), self._disk())
        self.assertEqual(result.origin, "base")
        self.assertEqual(self._level(result.config), "block")

    def test_nested_absent_uses_parent(self) -> None:
        self.write("topdown.toml", T + BLOCK)
        self.commit_all()
        nested = self.write("src/my gen/topdown.toml", '[rules]\n"CANON-05" = false\n').parent
        result = base_config_for(nested, resolve_base_ref(self.root), self._disk(nested))
        self.assertEqual(result.origin, "base")
        self.assertEqual(result.config.root_posix, self.root.resolve().as_posix())

    def test_workspace_from_ref(self) -> None:
        ws = "\n".join(workspace_lines(("pkg",)))
        self.write("topdown.toml", T + ws + "\n" + BLOCK)
        self.write("pkg/topdown.toml", "[thresholds]\nmax_complexity = 10\n")
        self.commit_all()
        pkg = self.root / "pkg"
        result = base_config_for(pkg, resolve_base_ref(self.root), self._disk(pkg))
        self.assertEqual(result.origin, "base")
        self.assertEqual(result.config.thresholds.max_complexity, 10)
        self.assertEqual(self._level(result.config), "block")

    def test_trust_copy_unchanged_equals_disk(self) -> None:
        self.write("README.md", "x\n")
        self.commit_all()
        self.write("topdown.toml", T)
        write_trust(self.root)
        result = base_config_for(self.root, resolve_base_ref(self.root), self._disk())
        self.assertEqual(result.origin, "trust")
        self.assertTrue(same_rules(result.config, self._disk()))

    def test_trust_copy_is_the_floor_after_change(self) -> None:
        self.write("README.md", "x\n")
        self.commit_all()
        self.write("topdown.toml", T + BLOCK)
        write_trust(self.root)
        self.write("topdown.toml", T + OFF)
        result = base_config_for(self.root, resolve_base_ref(self.root), self._disk())
        self.assertEqual(result.origin, "trust")
        self.assertEqual(self._level(result.config), "block")

    def test_trust_copy_covers_new_nested_config(self) -> None:
        self.write("README.md", "x\n")
        self.commit_all()
        self.write("topdown.toml", T + BLOCK)
        write_trust(self.root)
        nested = self.write("src/gen/topdown.toml", '[rules]\n"CANON-05" = false\n').parent
        result = base_config_for(nested, resolve_base_ref(self.root), self._disk(nested))
        self.assertEqual(result.origin, "trust")
        self.assertEqual(result.config.root_posix, self.root.resolve().as_posix())

    def test_no_trust_uses_defaults(self) -> None:
        self.write("README.md", "x\n")
        self.commit_all()
        self.write("topdown.toml", T)
        disk = self._disk()
        result = base_config_for(self.root, resolve_base_ref(self.root), disk)
        self.assertEqual(result.origin, "defaults")
        self.assertEqual(result.config, TopdownConfig(root_posix=disk.root_posix))

    def test_invalid_base_is_absent(self) -> None:
        self.write("topdown.toml", "[[[")
        self.commit_all()
        self.write("topdown.toml", T)
        result = base_config_for(self.root, resolve_base_ref(self.root), self._disk())
        self.assertEqual(result.origin, "defaults")

    def test_not_git_is_same(self) -> None:
        disk = self._disk()
        result = base_config_for(self.root, BaseRef("HEAD", "none"), disk)
        self.assertEqual((result.config, result.origin), (disk, "same"))

    def test_non_ascii_dir(self) -> None:
        self.write("topdown.toml", T)
        self.write("src/données/topdown.toml", T + "[thresholds]\nmax_nesting_depth = 3\n")
        self.commit_all()
        nested = self.root / "src" / "données"
        (nested / "topdown.toml").unlink()
        result = base_config_for(nested, resolve_base_ref(self.root), self._disk(nested))
        self.assertEqual(result.origin, "base")
        self.assertEqual(result.config.thresholds.max_nesting_depth, 3)

    def test_empty_base_config_is_a_real_config(self) -> None:
        self.write("topdown.toml", T + OFF)
        self.write("src/strict/topdown.toml", "")
        self.commit_all()
        nested = self.write("src/strict/topdown.toml", OFF).parent
        result = base_config_for(nested, resolve_base_ref(self.root), self._disk(nested))
        self.assertEqual(result.origin, "base")
        self.assertEqual(self._level(result.config), "block")
        self.assertEqual(result.config.root_posix, nested.resolve().as_posix())

    def test_missing_target_dir_does_not_fall_to_same(self) -> None:
        self.write("topdown.toml", T + BLOCK)
        self.commit_all()
        self.write("topdown.toml", T + OFF)
        gone = self.root / "gone"
        base = resolve_base_ref(gone)
        result = base_config_for(gone, base, self._disk())
        self.assertEqual(result.origin, "base")
        self.assertEqual(self._level(result.config), "block")

    def test_git_root_failure_fails_closed(self) -> None:
        self.write("topdown.toml", T + OFF)
        self.commit_all()
        disk = self._disk()
        with mock.patch("topdown.shell.base_config.git_root_of", return_value=None):
            result = base_config_for(self.root, BaseRef("HEAD", "head", "HEAD"), disk)
        self.assertEqual(result.origin, "defaults")
        self.assertEqual(result.config, TopdownConfig(root_posix=disk.root_posix))

    def test_tampered_trust_copy_is_absent(self) -> None:
        self.write("README.md", "x")
        self.commit_all()
        self.write("topdown.toml", T + BLOCK)
        write_trust(self.root)
        trust = self.root / ".topdown" / "trust.toml"
        text = trust.read_text(encoding="utf-8")
        self.assertIn("block", text)
        trust.write_text(text.replace("block", "off"), encoding="utf-8")
        result = base_config_for(self.root, resolve_base_ref(self.root), self._disk())
        self.assertEqual(result.origin, "defaults")

    def test_nested_trust_file_is_ignored(self) -> None:
        self.write("README.md", "x")
        self.commit_all()
        self.write("src/gen/topdown.toml", T + BLOCK)
        gen = self.root / "src" / "gen"
        (gen / ".topdown").mkdir()
        (gen / ".topdown" / "trust.toml").write_text("commit = 1", encoding="utf-8")
        result = base_config_for(gen, resolve_base_ref(self.root), self._disk(gen))
        self.assertEqual(result.origin, "defaults")

    def test_trust_of_nested_only_config_lands_at_root_and_is_used(self) -> None:
        self.write("README.md", "x")
        self.commit_all()
        nested = self.write("src/app/topdown.toml", T + BLOCK).parent
        _, reason = write_trust(nested)
        self.assertIsNone(reason)
        self.assertTrue((self.root / ".topdown" / "trust.toml").is_file())
        self.assertFalse((nested / ".topdown").exists())
        self.write("src/app/topdown.toml", T + OFF)
        result = base_config_for(nested, resolve_base_ref(self.root), self._disk(nested))
        self.assertEqual(result.origin, "trust")
        self.assertEqual(self._level(result.config), "block")

    def test_new_nested_config_is_held_to_the_parent_level(self) -> None:
        self.write("topdown.toml", T + BLOCK)
        self.commit_all()
        nested = self.write("src/new/topdown.toml", OFF).parent
        result = base_config_for(nested, resolve_base_ref(self.root), self._disk(nested))
        self.assertEqual(self._level(result.config), "block")

    def test_unparseable_nested_base_falls_to_parent(self) -> None:
        self.write("topdown.toml", T + BLOCK)
        self.write("src/bad/topdown.toml", "[[[")
        self.commit_all()
        nested = self.write("src/bad/topdown.toml", OFF).parent
        result = base_config_for(nested, resolve_base_ref(self.root), self._disk(nested))
        self.assertEqual(result.origin, "base")
        self.assertEqual(self._level(result.config), "block")
        self.assertEqual(result.config.root_posix, self.root.resolve().as_posix())
