"""Path-scoped [[overrides]] and `topdown config show <path>` (Wave 7 Task 1.9).

Layers, lowest first: built-in bands and rules, the [workspace] root config, the nearest package
config, then every matching [[overrides]] entry in file order (a later entry wins). Entries match
root-relative paths only: a file outside the governing root matches none, the same rule that keeps
exclude_dirs under the root.
"""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from collections.abc import Mapping
from pathlib import Path

from tests.unit._oracle import run_cli
from topdown.core.bands import Band, band_for
from topdown.core.config import TopdownConfig, load_config_from_toml
from topdown.core.config_overrides import config_for_path, matching_overrides
from topdown.core.rule_levels import rule_level
from topdown.shell.hook import evaluate_hook_target
from topdown.shell.runner import _config_excludes

ORDER_SOURCE = (
    "function callee(): number {\n  return 1;\n}\n\n"
    "export function caller(): number {\n  return callee() + 1;\n}\n"
)
ROOT_POSIX = "/proj"


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _config(toml_text: str, workspace: Mapping[str, object] | None = None) -> TopdownConfig:
    config, error = load_config_from_toml(toml_text, ROOT_POSIX, workspace)
    if error is not None:
        raise AssertionError(error)
    return config


def _order_levels(root: Path) -> dict[str, str]:
    proc = run_cli("--json", ".", cwd=root)
    rows = json.loads(proc.stdout)["violations"]
    return {
        row["path"]: row["level"]
        for row in rows
        if row["rule"] == "CANON-01" and row["category"] == "order"
    }


class OverrideLevelTests(unittest.TestCase):
    def test_override_sets_level(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write(
                root / "topdown.toml",
                '[[overrides]]\npaths = ["**/*.svelte.ts"]\n'
                'rules = { "CANON-01/order" = "warn" }\n',
            )
            _write(root / "src" / "a.svelte.ts", ORDER_SOURCE)
            _write(root / "src" / "a.ts", ORDER_SOURCE)
            levels = _order_levels(root)
        self.assertEqual(levels, {"src/a.svelte.ts": "warn", "src/a.ts": "block"})

    def test_hook_applies_path_override(self) -> None:
        def outcome_for(toml_text: str) -> int:
            with tempfile.TemporaryDirectory() as tmp, io.StringIO() as sink:
                root = Path(tmp)
                _write(root / "topdown.toml", toml_text)
                _write(root / "src" / "a.ts", ORDER_SOURCE)
                with contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
                    outcome = evaluate_hook_target(
                        root / "src" / "a.ts", always=True, block_rules=None, file_rules=None
                    )
                return outcome.code

        base = "require_tier_tags = false\n"
        self.assertEqual(outcome_for(base), 2)
        override = (
            base + '[[overrides]]\npaths = ["src/**"]\nrules = { "CANON-01/order" = "warn" }\n'
        )
        self.assertEqual(outcome_for(override), 0)


class OverrideThresholdTests(unittest.TestCase):
    def test_override_thresholds(self) -> None:
        config = _config(
            '[[overrides]]\npaths = ["src/**"]\n'
            "thresholds = { function_lines = { target = 4, max = 6 }, max_complexity = 5 }\n"
        )
        inside = config_for_path(config, "src/a.py")
        outside = config_for_path(config, "lib/a.py")
        self.assertEqual(band_for(inside.thresholds.bands, "function_lines", "python"), Band(4, 6))
        self.assertEqual(inside.thresholds.max_complexity, 5)
        self.assertEqual(inside.thresholds.max_function_lines, 6)
        self.assertEqual(
            band_for(outside.thresholds.bands, "function_lines", "python"), Band(60, 80)
        )
        self.assertEqual(outside.thresholds.max_complexity, 15)

    def test_universal_override_band_replaces_language_default(self) -> None:
        config = _config(
            '[[overrides]]\npaths = ["src/**"]\n'
            "thresholds = { type_lines = { target = 100, max = 200 } }\n"
        )
        effective = config_for_path(config, "src/lib.rs")
        self.assertEqual(band_for(effective.thresholds.bands, "type_lines", "rust"), Band(100, 200))

    def test_override_requires_paths(self) -> None:
        _config_result, error = load_config_from_toml(
            '[[overrides]]\nrules = { "LLM-03/vague-name" = "block" }\n', ROOT_POSIX
        )
        self.assertIsNotNone(error)
        self.assertIn(
            '[[overrides]] entry 1 needs a non-empty "paths" list of strings.', error or ""
        )

    def test_override_rejects_unknown_rule_and_threshold(self) -> None:
        _rules_config, rule_error = load_config_from_toml(
            '[[overrides]]\npaths = ["src/**"]\nrules = { "NOPE-99" = "warn" }\n', ROOT_POSIX
        )
        _threshold_config, threshold_error = load_config_from_toml(
            '[[overrides]]\npaths = ["src/**"]\nthresholds = { complexity_mode = "error" }\n',
            ROOT_POSIX,
        )
        self.assertIn("entry 1", rule_error or "")
        self.assertIn("NOPE-99", rule_error or "")
        self.assertIn("complexity_mode", threshold_error or "")


class OverridePrecedenceTests(unittest.TestCase):
    def test_overrides_beat_workspace_and_package(self) -> None:
        workspace = {
            "rules": {"LLM-03/vague-name": "warn", "CANON-01/order": "block"},
            "thresholds": {"function_lines": {"target": 10, "max": 20}},
        }
        config = _config(
            '[rules]\n"LLM-03/vague-name" = "off"\n'
            '[[overrides]]\npaths = ["src/**"]\nrules = { "CANON-01/order" = "warn" }\n'
            "thresholds = { function_lines = { target = 4, max = 6 } }\n",
            workspace,
        )
        lib = config_for_path(config, "lib/a.py")
        src = config_for_path(config, "src/a.py")
        self.assertEqual(rule_level("LLM-03", "vague-name", lib.rules.overrides), "off")
        self.assertEqual(rule_level("CANON-01", "order", lib.rules.overrides), "block")
        self.assertEqual(band_for(lib.thresholds.bands, "function_lines", "python"), Band(10, 20))
        self.assertEqual(rule_level("CANON-01", "order", src.rules.overrides), "warn")
        self.assertEqual(rule_level("LLM-03", "vague-name", src.rules.overrides), "off")
        self.assertEqual(band_for(src.thresholds.bands, "function_lines", "python"), Band(4, 6))

    def test_later_matching_entry_wins(self) -> None:
        broad = '[[overrides]]\npaths = ["**/*.py"]\nrules = { "CANON-01/order" = "warn" }\n'
        narrow = '[[overrides]]\npaths = ["src/**"]\nrules = { "CANON-01/order" = "block" }\n'
        forward = config_for_path(_config(broad + narrow), "src/a.py")
        reverse = config_for_path(_config(narrow + broad), "src/a.py")
        self.assertEqual(rule_level("CANON-01", "order", forward.rules.overrides), "block")
        self.assertEqual(rule_level("CANON-01", "order", reverse.rules.overrides), "warn")

    def test_bare_rule_clears_earlier_category_entry(self) -> None:
        config = _config(
            '[[overrides]]\npaths = ["**/*.py"]\nrules = { "CANON-01/order" = "off" }\n'
            '[[overrides]]\npaths = ["src/**"]\nrules = { "CANON-01" = "warn" }\n'
        )
        effective = config_for_path(config, "src/a.py")
        self.assertEqual(rule_level("CANON-01", "order", effective.rules.overrides), "warn")


class OutsideRootTests(unittest.TestCase):
    def test_outside_root_matches_no_override(self) -> None:
        config = _config(
            '[[overrides]]\npaths = ["**/*.py"]\nrules = { "CANON-01/order" = "warn" }\n'
        )
        self.assertEqual(matching_overrides(config, "../other/a.py"), ())
        effective = config_for_path(config, "../other/a.py")
        self.assertEqual(rule_level("CANON-01", "order", effective.rules.overrides), "block")

    def test_exclude_dirs_outside_root_are_not_excluded(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            # Why: production roots are resolved (macOS tempdirs live under a /var symlink).
            root = (Path(tmp) / "proj").resolve()
            inside = root / "other" / "a.py"
            outside = Path(tmp) / "other" / "a.py"
            self.assertTrue(_config_excludes(inside, root=root, exclude_dirs=("other",)))
            self.assertFalse(_config_excludes(outside, root=root, exclude_dirs=("other",)))


class ConfigShowPathTests(unittest.TestCase):
    def test_config_show_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write(
                root / "topdown.toml",
                '[[overrides]]\npaths = ["src/**"]\nrules = { "LLM-03/vague-name" = "block" }\n',
            )
            _write(root / "src" / "a.ts", ORDER_SOURCE)
            proc = run_cli("config", "show", "src/a.ts", cwd=root)
            governing = (root / "topdown.toml").resolve()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn(f"governed by: {governing}", proc.stdout)
        self.assertIn("overrides: src/**", proc.stdout)
        self.assertNotIn("inherits:", proc.stdout)

    def test_config_show_path_json_names_governing_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write(
                root / "topdown.toml",
                '[[overrides]]\npaths = ["src/**"]\nrules = { "LLM-03/vague-name" = "block" }\n',
            )
            _write(root / "src" / "a.ts", ORDER_SOURCE)
            proc = run_cli("config", "show", "--json", "src/a.ts", cwd=root)
            governing = (root / "topdown.toml").resolve()
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["governing"], str(governing))
        self.assertIsNone(payload["workspace"])
        self.assertEqual(payload["overrides_applied"], ["src/**"])
        self.assertEqual(payload["rules"]["LLM-03/vague-name"], "block")


if __name__ == "__main__":
    unittest.main()
