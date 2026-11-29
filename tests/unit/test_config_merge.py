"""[workspace] inheritance and config precedence (Wave 7 Task 1.8).

A package topdown.toml is merged over the nearest ancestor topdown.toml that declares a
[workspace] table: scalar and [rules] keys merge per key (package wins), tables merge per key,
list keys replace unless the package writes extend_<key>, and [workspace] is never inherited.
Explicit user config, including [thresholds.<language>] tables, beats built-in language bands.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from tests.unit._oracle import run_cli
from topdown.core.bands import Band, band_for
from topdown.core.config import TopdownConfig, is_rule_enabled
from topdown.core.config_merge import merge_raw
from topdown.shell.runner import load_effective_config
from topdown.shell.workspace_config import workspace_root_for

VAGUE_MODULE = (
    "def run(data: int) -> int:\n"
    + "".join(f"    _ = {index}\n" for index in range(16))
    + "    return data\n"
)


def _write_project(root: Path, workspace_text: str | None, package_text: str) -> None:
    (root / ".git").mkdir(exist_ok=True)  # the repository root bounds the [workspace] search
    if workspace_text is not None:
        (root / "topdown.toml").write_text(workspace_text, encoding="utf-8")
    (root / "pkg").mkdir()
    (root / "pkg" / "topdown.toml").write_text(package_text, encoding="utf-8")
    (root / "pkg" / "a.py").write_text(VAGUE_MODULE, encoding="utf-8")


def _load_package(
    root: Path, workspace_text: str | None, package_text: str
) -> tuple[TopdownConfig, str | None]:
    _write_project(root, workspace_text, package_text)
    return load_effective_config(root / "pkg", None)


def _vague_paths(json_text: str) -> list[str]:
    rows = json.loads(json_text)["violations"]
    return [row["path"] for row in rows if row["rule"] == "LLM-03"]


class MergeRawTests(unittest.TestCase):
    def test_rules_merge_per_key(self) -> None:
        workspace = {"rules": {"LLM-03": "off", "CANON-02": "block"}}
        package = {"rules": {"LLM-03": "block"}}
        merged = merge_raw(workspace, package)
        self.assertEqual(merged["rules"], {"LLM-03": "block", "CANON-02": "block"})

    def test_list_replaces(self) -> None:
        merged = merge_raw({"exclude_dirs": ["a", "b"]}, {"exclude_dirs": ["c"]})
        self.assertEqual(merged["exclude_dirs"], ["c"])

    def test_extend_list_appends(self) -> None:
        merged = merge_raw({}, {"exclude_dirs": ["a"], "extend_exclude_dirs": ["b"]})
        self.assertEqual(merged["exclude_dirs"], ["a", "b"])
        self.assertNotIn("extend_exclude_dirs", merged)

    def test_extend_appends_to_workspace_list_without_duplicates(self) -> None:
        merged = merge_raw({"exclude_dirs": ["w", "a"]}, {"extend_exclude_dirs": ["a", "b"]})
        self.assertEqual(merged["exclude_dirs"], ["w", "a", "b"])

    def test_workspace_table_not_inherited(self) -> None:
        merged = merge_raw({"workspace": {"inherit": True}}, {"workspace": {}})
        self.assertNotIn("workspace", merged)

    def test_package_top_level_key_beats_inherited_table_entry(self) -> None:
        merged = merge_raw({"thresholds": {"max_function_lines": 60}}, {"max_function_lines": 100})
        self.assertNotIn("max_function_lines", merged.get("thresholds", {}))
        self.assertEqual(merged["thresholds"]["function_lines"]["max"], 100)


class WorkspaceRootTests(unittest.TestCase):
    def test_inherit_false_skips(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            _write_project(root, '[workspace]\ninherit = false\n[rules]\n"LLM-03" = "off"\n', "")
            self.assertIsNone(workspace_root_for(root / "pkg" / "topdown.toml"))
            cfg, error = load_effective_config(root / "pkg", None)
            self.assertIsNone(error)
            self.assertTrue(is_rule_enabled("LLM-03", "vague-name", cfg))

    def test_unparsable_ancestor_is_not_a_workspace(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            _, error = _load_package(root, "[workspace\n", "")
            self.assertIsNone(error)

    def test_nearest_workspace_skips_plain_ancestor(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / ".git").mkdir()
            (root / "topdown.toml").write_text("[workspace]\n", encoding="utf-8")
            (root / "mid" / "pkg").mkdir(parents=True)
            (root / "mid" / "topdown.toml").write_text(
                "require_tier_tags = false\n", encoding="utf-8"
            )
            (root / "mid" / "pkg" / "topdown.toml").write_text("", encoding="utf-8")
            found = workspace_root_for(root / "mid" / "pkg" / "topdown.toml")
            self.assertEqual(found, root)


class InheritanceEndToEndTests(unittest.TestCase):
    def test_end_to_end_inheritance(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_project(root, '[workspace]\n\n[rules]\n"LLM-03" = "off"\n', "")
            result = run_cli("--json", ".", cwd=root)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(_vague_paths(result.stdout), [])

    def test_without_workspace_package_keeps_rule(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_project(root, '[rules]\n"LLM-03" = "off"\n', "")
            result = run_cli("--json", ".", cwd=root)
            self.assertEqual(_vague_paths(result.stdout), ["a.py"])

    def test_package_rule_overrides_inherited_rule(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_project(
                root, '[workspace]\n[rules]\n"LLM-03" = "off"\n', '[rules]\n"LLM-03" = true\n'
            )
            result = run_cli("--json", ".", cwd=root)
            self.assertEqual(_vague_paths(result.stdout), ["a.py"])

    def test_shared_loader_sees_inherited_rules(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            cfg, error = _load_package(root, '[workspace]\n[rules]\n"LLM-03" = "off"\n', "")
            self.assertIsNone(error)
            self.assertFalse(is_rule_enabled("LLM-03", "vague-name", cfg))
            self.assertEqual(cfg.root_posix, (root / "pkg").as_posix())


class BandPrecedenceTests(unittest.TestCase):
    def test_package_language_table_beats_builtin_band(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg, error = _load_package(
                Path(tmp).resolve(),
                None,
                "[thresholds.rust]\nfile_lines = { target = 250, max = 500 }\n",
            )
            self.assertIsNone(error)
            self.assertEqual(band_for(cfg.thresholds.bands, "file_lines", "rust"), Band(250, 500))

    def test_inherited_universal_band_beats_builtin_language_band(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg, error = _load_package(
                Path(tmp).resolve(),
                "[workspace]\n[thresholds]\nfile_lines = { target = 300, max = 600 }\n",
                "",
            )
            self.assertIsNone(error)
            self.assertEqual(band_for(cfg.thresholds.bands, "file_lines", "rust"), Band(300, 600))
            self.assertEqual(band_for(cfg.thresholds.bands, "file_lines", "c"), Band(300, 600))

    def test_package_language_table_beats_inherited_universal_band(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg, error = _load_package(
                Path(tmp).resolve(),
                "[workspace]\n[thresholds]\nfile_lines = { target = 300, max = 600 }\n",
                "[thresholds.rust]\nfile_lines = { target = 250, max = 500 }\n",
            )
            self.assertIsNone(error)
            self.assertEqual(band_for(cfg.thresholds.bands, "file_lines", "rust"), Band(250, 500))
            self.assertEqual(band_for(cfg.thresholds.bands, "file_lines", "c"), Band(300, 600))

    def test_package_top_level_legacy_key_beats_inherited_table(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg, error = _load_package(
                Path(tmp).resolve(),
                "[workspace]\n[thresholds]\nmax_function_lines = 60\n",
                "max_function_lines = 100\n",
            )
            self.assertIsNone(error)
            self.assertEqual(cfg.thresholds.max_function_lines, 100)


if __name__ == "__main__":
    unittest.main()
