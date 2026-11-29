"""Per-file nearest topdown.toml in `topdown check` (Wave 7 Task 1.7).

Each file is governed by its nearest ancestor topdown.toml; findings paths stay relative to that
governing root, and multi-root runs say which root each finding belongs to.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from tests.unit._oracle import run_cli

VAGUE_MODULE = (
    "def run(data: int) -> int:\n"
    + "".join(f"    _ = {index}\n" for index in range(16))
    + "    return data\n"
)
BASELINE_NAME = "base.json"
MULTI_ROOT_MESSAGE = "--baseline needs a single governing topdown.toml; run it per package."


def _nested_project(root: Path) -> None:
    """Root disables LLM-03; `pkg/` has its own empty config, so LLM-03 stays on there."""
    (root / "topdown.toml").write_text('[rules]\n"LLM-03" = "off"\n', encoding="utf-8")
    (root / "pkg").mkdir()
    (root / "pkg" / "topdown.toml").write_text("", encoding="utf-8")
    (root / "pkg" / "a.py").write_text(VAGUE_MODULE, encoding="utf-8")
    (root / "b.py").write_text(VAGUE_MODULE, encoding="utf-8")


def _vague_rows(json_text: str) -> list[dict[str, object]]:
    rows = json.loads(json_text)["violations"]
    return [row for row in rows if row["rule"] == "LLM-03"]


class NearestConfigTests(unittest.TestCase):
    def test_nested_package_uses_own_config(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _nested_project(root)
            result = run_cli("--json", ".", cwd=root)
            self.assertEqual(result.returncode, 0, result.stderr)
            paths = [row["path"] for row in _vague_rows(result.stdout)]
            self.assertEqual(paths, ["a.py"])

    def test_paths_relative_to_package(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _nested_project(root)
            result = run_cli("--json", ".", cwd=root)
            located = [(row["path"], row["root"]) for row in _vague_rows(result.stdout)]
            self.assertEqual(located, [("a.py", "pkg")])

    def test_text_output_prefixes_package_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _nested_project(root)
            result = run_cli(".", cwd=root)
            self.assertIn("pkg/a.py:1: [LLM-03/vague-name]", result.stdout)
            self.assertNotIn("b.py:1:", result.stdout)

    def test_baseline_multi_group_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _nested_project(root)
            baseline = root / BASELINE_NAME
            read_result = run_cli("--baseline", BASELINE_NAME, ".", cwd=root)
            write_result = run_cli("--write-baseline", BASELINE_NAME, ".", cwd=root)
            self.assertEqual(read_result.returncode, 2)
            self.assertIn(MULTI_ROOT_MESSAGE, read_result.stderr)
            self.assertEqual(write_result.returncode, 2)
            self.assertIn(MULTI_ROOT_MESSAGE, write_result.stderr)
            self.assertFalse(baseline.exists())


if __name__ == "__main__":
    unittest.main()
