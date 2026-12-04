from __future__ import annotations

from unittest import mock

from tests.unit._gitrepo import GitRepoCase
from topdown.core.config import TopdownConfig, rule_level
from topdown.shell.base_config import base_config_for
from topdown.shell.git import BaseRef, resolve_base_ref
from topdown.shell.init_toml import workspace_lines
from topdown.shell.runner import load_effective_config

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
        gone = self.root / "gone"
        result = base_config_for(gone, resolve_base_ref(gone), self._disk())
        self.assertEqual(result.origin, "base")
        self.assertEqual(self._level(result.config), "block")

    def test_nested_absent_uses_parent(self) -> None:
        self.write("topdown.toml", T + BLOCK)
        self.commit_all()
        nested = self.write("src/my gen/topdown.toml", '[rules]\n"CANON-05" = false\n').parent
        result = base_config_for(nested, resolve_base_ref(self.root), self._disk(nested))
        self.assertEqual(result.origin, "base")
        self.assertEqual(result.config.root_posix, self.root.resolve().as_posix())
        self.assertEqual(self._level(result.config), "block")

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

    def test_uncommitted_or_broken_base_uses_defaults(self) -> None:
        self.write("README.md", "x\n")
        self.commit_all()
        self.write("topdown.toml", T)
        disk = self._disk()
        result = base_config_for(self.root, resolve_base_ref(self.root), disk)
        self.assertEqual(result.origin, "defaults")
        self.assertEqual(result.config, TopdownConfig(root_posix=disk.root_posix))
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

    def test_git_root_failure_fails_closed(self) -> None:
        self.write("topdown.toml", T + OFF)
        self.commit_all()
        disk = self._disk()
        with mock.patch("topdown.shell.base_config.git_root_of", return_value=None):
            result = base_config_for(self.root, BaseRef("HEAD", "head", "HEAD"), disk)
        self.assertEqual(result.origin, "defaults")
        self.assertEqual(result.config, TopdownConfig(root_posix=disk.root_posix))

    def test_unparseable_nested_base_falls_to_parent(self) -> None:
        self.write("topdown.toml", T + BLOCK)
        self.write("src/bad/topdown.toml", "[[[")
        self.commit_all()
        nested = self.write("src/bad/topdown.toml", OFF).parent
        result = base_config_for(nested, resolve_base_ref(self.root), self._disk(nested))
        self.assertEqual(result.origin, "base")
        self.assertEqual(self._level(result.config), "block")
        self.assertEqual(result.config.root_posix, self.root.resolve().as_posix())
