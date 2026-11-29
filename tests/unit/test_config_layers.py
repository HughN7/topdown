"""Phase 1 review fixes I1, I2, I4: override roots, legacy spellings across layers, repo bound."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from tests.unit._oracle import run_cli
from topdown.core.bands import Band, band_for
from topdown.core.config import TopdownConfig
from topdown.shell.runner import load_effective_config

VAGUE_MODULE = (
    "def run(data: int) -> int:\n"
    + "".join(f"    _ = {index}\n" for index in range(16))
    + "    return data\n"
)
OPT_OUT = "[thresholds]\nrequire_tier_tags = false\n"
BLOCK_OTHER = '[[overrides]]\npaths = ["src/other.py"]\nrules = { "LLM-03" = "block" }\n'
OFF_LEGACY = '[[overrides]]\npaths = ["src/legacy.py"]\nrules = { "LLM-03" = "off" }\n'


def _mono(root: Path, workspace_text: str, package_text: str = OPT_OUT) -> Path:
    (root / ".git").mkdir(exist_ok=True)
    (root / "topdown.toml").write_text(workspace_text, encoding="utf-8")
    package = root / "packages" / "core"
    (package / "src").mkdir(parents=True)
    (package / "topdown.toml").write_text(package_text, encoding="utf-8")
    for name in ("legacy.py", "legacy2.py", "other.py"):
        (package / "src" / name).write_text(VAGUE_MODULE, encoding="utf-8")
    return package


def _load(root: Path, workspace_text: str, package_text: str) -> TopdownConfig:
    package = _mono(root, workspace_text, package_text)
    config, error = load_effective_config(package, None)
    assert error is None, error
    return config


def _vague_files(stdout: str) -> list[str]:
    rows = json.loads(stdout)["violations"]
    return sorted(Path(row["path"]).name for row in rows if row["rule"] == "LLM-03")


class InheritedOverrideRootTests(unittest.TestCase):
    WORKSPACE = (
        '[workspace]\n[rules]\n"LLM-03" = "off"\n'
        '[[overrides]]\npaths = ["packages/core/src/legacy.py"]\nrules = { "LLM-03" = "block" }\n'
        '[[overrides]]\npaths = ["**/legacy2.py"]\nrules = { "LLM-03" = "block" }\n'
    )

    def test_root_relative_workspace_glob_applies_to_package_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            _mono(root, self.WORKSPACE)
            result = run_cli("check", "--json", ".", cwd=root)
            self.assertEqual(_vague_files(result.stdout), ["legacy.py", "legacy2.py"])

    def test_config_show_lists_workspace_override_with_origin(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            _mono(root, self.WORKSPACE)
            result = run_cli("config", "show", "packages/core/src/legacy.py", cwd=root)
            self.assertIn("packages/core/src/legacy.py (workspace)", result.stdout)

    def test_package_overrides_append_to_workspace_overrides(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            _mono(root, self.WORKSPACE, OPT_OUT + BLOCK_OTHER)
            result = run_cli("check", "--json", ".", cwd=root)
            expected = ["legacy.py", "legacy2.py", "other.py"]
            self.assertEqual(_vague_files(result.stdout), expected)
            shown = run_cli("config", "show", "packages/core/src/other.py", cwd=root)
            self.assertIn("src/other.py (package)", shown.stdout)

    def test_later_package_override_beats_workspace_entry(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            _mono(root, self.WORKSPACE, OPT_OUT + OFF_LEGACY)
            result = run_cli("check", "--json", ".", cwd=root)
            self.assertEqual(_vague_files(result.stdout), ["legacy2.py"])


class LegacySpellingAcrossLayersTests(unittest.TestCase):
    def test_package_legacy_band_beats_workspace_band_table(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            config = _load(
                Path(tmp).resolve(),
                "[workspace]\n[thresholds]\nfunction_lines = { target = 30, max = 60 }\n",
                "[thresholds]\nrequire_tier_tags = false\nmax_function_lines = 200\n",
            )
            self.assertEqual(config.thresholds.max_function_lines, 200)
            self.assertEqual(band_for(config.thresholds.bands, "function_lines", "python").max, 200)
            self.assertEqual(config.notices, ())

    def test_package_complexity_mode_beats_workspace_rule_level(self) -> None:
        for workspace_rules in ('"CANON-05/complexity" = "warn"', '"CANON-05" = "off"'):
            with self.subTest(workspace_rules=workspace_rules):
                with tempfile.TemporaryDirectory() as tmp:
                    config = _load(
                        Path(tmp).resolve(),
                        f"[workspace]\n[rules]\n{workspace_rules}\n",
                        'complexity_mode = "error"\n' + OPT_OUT,
                    )
                    self.assertEqual(config.rules.overrides["CANON-05/complexity"], "block")
                    self.assertEqual(config.thresholds.complexity_mode, "error")

    def test_package_bare_rule_clears_workspace_category_entry(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            config = _load(
                Path(tmp).resolve(),
                '[workspace]\n[rules]\n"CANON-01/order" = "off"\n',
                OPT_OUT + '[rules]\n"CANON-01" = "block"\n',
            )
            self.assertNotIn("CANON-01/order", config.rules.overrides)
            self.assertEqual(config.rules.overrides["CANON-01"], "block")

    def test_workspace_legacy_band_still_inherited(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            config = _load(Path(tmp).resolve(), "max_nesting_depth = 4\n[workspace]\n", OPT_OUT)
            depth = band_for(config.thresholds.bands, "nesting_depth", "python")
            self.assertEqual(depth, Band(4, 5))


class RepositoryBoundTests(unittest.TestCase):
    def _repo_below(self, outer: Path) -> Path:
        repo = outer / "repo"
        repo.mkdir()
        (repo / ".git").mkdir()
        (repo / "topdown.toml").write_text(OPT_OUT, encoding="utf-8")
        (repo / "a.py").write_text(VAGUE_MODULE, encoding="utf-8")
        return repo

    def test_broken_config_above_repo_is_ignored(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            outer = Path(tmp).resolve()
            (outer / "topdown.toml").write_text("broken [", encoding="utf-8")
            repo = self._repo_below(outer)
            result = run_cli("check", "--json", ".", cwd=repo)
            self.assertNotEqual(result.returncode, 2, result.stderr)
            self.assertNotIn("Invalid config", result.stderr)

    def test_workspace_above_repo_is_not_inherited(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            outer = Path(tmp).resolve()
            (outer / "topdown.toml").write_text(
                '[workspace]\n[rules]\n"LLM-03" = "off"\n', encoding="utf-8"
            )
            repo = self._repo_below(outer)
            result = run_cli("check", "--json", ".", cwd=repo)
            self.assertEqual(_vague_files(result.stdout), ["a.py"])
            shown = run_cli("config", "show", "a.py", cwd=repo)
            self.assertNotIn("inherits:", shown.stdout)

    def test_no_repository_means_no_workspace(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            package = _mono(root, '[workspace]\n[rules]\n"LLM-03" = "off"\n')
            (root / ".git").rmdir()
            config, error = load_effective_config(package, None)
            self.assertIsNone(error)
            self.assertNotIn("LLM-03", config.rules.overrides)


if __name__ == "__main__":
    unittest.main()
