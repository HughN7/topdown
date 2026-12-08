"""Review fixes I5, I6, M2: init and setup never silently drop or reverse a tier-tag choice."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

OPT_OUT = "[thresholds]\nrequire_tier_tags = false\n"


def _run(*args: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    env = {"PYTHONPATH": str(ROOT_DIR)}
    return subprocess.run(
        [sys.executable, "-m", "topdown", *args],
        cwd=str(cwd),
        env={**os.environ, **env},
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def _repo(root: Path, toml_text: str) -> Path:
    (root / "app.py").write_text("def run() -> int:\n    return 1\n", encoding="utf-8")
    (root / "topdown.toml").write_text(toml_text, encoding="utf-8")
    home = root.parent / (root.name + "-home")
    home.mkdir(exist_ok=True)
    return home


class ExistingConfigInitTests(unittest.TestCase):
    def test_yes_keeps_existing_file_byte_identical_and_says_so(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            root.mkdir()
            home = _repo(root, "[rules]\nx = 1\n".replace("x = 1", '"LLM-03" = "off"'))
            before = (root / "topdown.toml").read_bytes()
            result = _run("init", "--yes", "--no-skills", "--home", str(home), cwd=root)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual((root / "topdown.toml").read_bytes(), before)
            self.assertIn("exists (kept", result.stdout)

    def test_no_tier_tags_leaves_existing_file_untouched_with_notice(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            root.mkdir()
            home = _repo(root, '[rules]\n"LLM-03" = "off"\n')
            args = ("init", "--yes", "--no-tier-tags", "--no-skills", "--home", str(home))
            result = _run(*args, cwd=root)
            self.assertEqual(result.returncode, 0, result.stderr)
            text = (root / "topdown.toml").read_text(encoding="utf-8")
            self.assertEqual(text, '[rules]\n"LLM-03" = "off"\n')
            self.assertIn("require_tier_tags", result.stderr)

    def test_manifest_text_says_proposals_were_not_applied(self) -> None:
        from topdown.shell.init_toml import NOT_APPLIED_LINE, scan_text_lines

        manifest = {
            "scan": {"files": 1, "test_files": 0, "test_dirs": [], "kloc": 1.0},
            "proposed_levels": {"CANON-01/order": {"level": "warn", "per_kloc": 9.0}},
            "proposals_applied": False,
        }
        lines = scan_text_lines(manifest)
        self.assertIn(f"  {NOT_APPLIED_LINE}", lines)
        self.assertIn("topdown.toml", NOT_APPLIED_LINE)
        self.assertIn("--force", NOT_APPLIED_LINE)
        self.assertNotIn("edit it manually", NOT_APPLIED_LINE)
        self.assertFalse(any("accepted" in line for line in lines))


if __name__ == "__main__":
    unittest.main()
