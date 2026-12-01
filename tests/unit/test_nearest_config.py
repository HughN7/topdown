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
            self.assertIn("pkg/a.py:1:", result.stdout)
            self.assertIn("[LLM-03/vague-name]", result.stdout)
            self.assertNotIn("b.py:1:", result.stdout)

    def test_baseline_spans_nested_configs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _nested_project(root)
            baseline = root / BASELINE_NAME
            write_result = run_cli("--write-baseline", BASELINE_NAME, ".", cwd=root)
            self.assertEqual(write_result.returncode, 0, write_result.stderr)
            entries = json.loads(baseline.read_text(encoding="utf-8"))["entries"]
            self.assertEqual([entry["path"] for entry in entries], ["pkg/a.py"])
            read_result = run_cli("--baseline", BASELINE_NAME, "--json", ".", cwd=root)
            self.assertEqual(read_result.returncode, 0, read_result.stderr)
            self.assertEqual(_vague_rows(read_result.stdout), [])

    def test_baseline_run_keeps_package_relative_display(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _nested_project(root)
            (root / "pkg" / "b.py").write_text(VAGUE_MODULE, encoding="utf-8")
            run_cli("--write-baseline", BASELINE_NAME, "pkg/a.py", cwd=root)
            result = run_cli("--baseline", BASELINE_NAME, "--json", ".", cwd=root)
            located = [(row["path"], row["root"]) for row in _vague_rows(result.stdout)]
            self.assertEqual(located, [("b.py", "pkg")])

    def test_moved_file_is_not_baseline_growth(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _nested_project(root)
            run_cli("--write-baseline", BASELINE_NAME, ".", cwd=root)
            (root / "pkg" / "sub").mkdir()
            (root / "pkg" / "a.py").rename(root / "pkg" / "sub" / "a.py")
            rewrite = run_cli("--write-baseline", BASELINE_NAME, ".", cwd=root)
            self.assertEqual(rewrite.returncode, 0, rewrite.stderr)
            checked = run_cli("--baseline", BASELINE_NAME, "--json", ".", cwd=root)
            self.assertEqual(_vague_rows(checked.stdout), [])

    def test_init_baseline_works_in_a_monorepo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _nested_project(root)
            home = root / "home"
            home.mkdir()
            args = ("init", "--baseline", "--no-skills", "--home", str(home))
            result = run_cli(*args, cwd=root)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue((root / ".topdown-baseline.json").is_file())


if __name__ == "__main__":
    unittest.main()
