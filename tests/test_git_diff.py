"""Tests for incremental git-changed filtering (`topdown/shell/git.py` and `--changed`)."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
# Temp dirs must never resolve to an enclosing repo
os.environ.setdefault("GIT_CEILING_DIRECTORIES", tempfile.gettempdir())
sys.path.insert(0, str(ROOT_DIR))

HAS_TREE_SITTER = (
    importlib.util.find_spec("tree_sitter") is not None
    and importlib.util.find_spec("tree_sitter_language_pack") is not None
)

VIOLATING_PY = (
    "def bad_leaf(amount_cents: int) -> int:\n"
    "    return amount_cents - 1\n\n"
    "def bad_caller(amount_cents: int) -> int:\n"
    "    return bad_leaf(amount_cents)\n"
)

CLEAN_PY = (
    "# [L0] Entry\n"
    "def run_step(amount_cents: int) -> int:\n"
    "    return calc_fee(amount_cents) * 2\n\n"
    "# [L3] Leaf\n"
    "def calc_fee(amount_cents: int) -> int:\n"
    "    return amount_cents + 10\n"
)


@unittest.skipUnless(HAS_TREE_SITTER, "Optional tree-sitter engine dependencies not installed")
class TestGitDiffFiltering(unittest.TestCase):
    def _init_git_repo(self, repo_root: Path) -> None:
        subprocess.run(["git", "init"], cwd=str(repo_root), check=True, capture_output=True)
        subprocess.run(
            ["git", "config", "user.email", "test@example.com"], cwd=str(repo_root), check=True
        )
        subprocess.run(
            ["git", "config", "user.name", "Topdown Test"], cwd=str(repo_root), check=True
        )

    def _run_cli(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-m", "topdown", *args],
            cwd=str(ROOT_DIR),
            capture_output=True,
            text=True,
            encoding="utf-8",
        )

    def test_changed_head_skips_untouched_legacy_and_preserves_standard_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo_root = Path(tmp_dir)
            self._init_git_repo(repo_root)
            (repo_root / "legacy.py").write_text(VIOLATING_PY, encoding="utf-8")
            touched_file = repo_root / "touched.py"
            touched_file.write_text(CLEAN_PY, encoding="utf-8")
            subprocess.run(["git", "add", "."], cwd=str(repo_root), check=True, capture_output=True)
            subprocess.run(
                ["git", "commit", "-m", "initial"],
                cwd=str(repo_root),
                check=True,
                capture_output=True,
            )

            full_proc = self._run_cli("--json", str(repo_root))
            self.assertEqual(full_proc.returncode, 1, msg=full_proc.stderr + full_proc.stdout)
            full_payload = json.loads(full_proc.stdout)
            self.assertNotIn("changed_filter", full_payload)
            self.assertEqual(full_payload["coverage"]["files_checked"], 2)

            untouched_file_proc = self._run_cli("--changed", str(touched_file))
            self.assertEqual(untouched_file_proc.returncode, 0, msg=untouched_file_proc.stderr)
            self.assertEqual(untouched_file_proc.stdout, "")
            self.assertIn("0 checked", untouched_file_proc.stderr)
            self.assertIn("(changed filter: HEAD)", untouched_file_proc.stderr)

            touched_file.write_text(CLEAN_PY.replace("+ 10", "+ 20"), encoding="utf-8")
            changed_proc = self._run_cli("--changed", str(repo_root))
            self.assertEqual(
                changed_proc.returncode, 0, msg=changed_proc.stderr + changed_proc.stdout
            )
            self.assertEqual(changed_proc.stdout, "")
            self.assertIn("1 checked", changed_proc.stderr)
            self.assertIn("(changed filter: HEAD)", changed_proc.stderr)

            changed_json = self._run_cli("--changed", "--json", str(repo_root))
            self.assertEqual(
                changed_json.returncode, 0, msg=changed_json.stderr + changed_json.stdout
            )
            changed_payload = json.loads(changed_json.stdout)
            self.assertEqual(changed_payload["changed_filter"], "HEAD")
            self.assertEqual(changed_payload["violations"], [])
            self.assertEqual(changed_payload["coverage"]["files_checked"], 1)
            self.assertEqual(set(changed_payload["coverage"]), set(full_payload["coverage"]))

    def test_changed_base_ref_covers_branch_and_working_tree_across_all_modes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo_root = Path(tmp_dir)
            self._init_git_repo(repo_root)
            (repo_root / "legacy.py").write_text(VIOLATING_PY, encoding="utf-8")
            subprocess.run(
                ["git", "add", "legacy.py"], cwd=str(repo_root), check=True, capture_output=True
            )
            subprocess.run(
                ["git", "commit", "-m", "base"], cwd=str(repo_root), check=True, capture_output=True
            )
            subprocess.run(
                ["git", "branch", "-M", "base"], cwd=str(repo_root), check=True, capture_output=True
            )
            subprocess.run(
                ["git", "checkout", "-b", "feature"],
                cwd=str(repo_root),
                check=True,
                capture_output=True,
            )

            (repo_root / "committed.py").write_text(CLEAN_PY, encoding="utf-8")
            subprocess.run(
                ["git", "add", "committed.py"], cwd=str(repo_root), check=True, capture_output=True
            )
            subprocess.run(
                ["git", "commit", "-m", "feature commit"],
                cwd=str(repo_root),
                check=True,
                capture_output=True,
            )
            (repo_root / "local_new.py").write_text(
                "import httpx\n\n# [L0] Fetch\nasync def pull_feed() -> None:\n"
                "    await httpx.get('https://x')\n",
                encoding="utf-8",
            )

            default_proc = self._run_cli("--changed=base", str(repo_root))
            self.assertEqual(
                default_proc.returncode, 0, msg=default_proc.stderr + default_proc.stdout
            )
            self.assertIn("2 checked", default_proc.stderr)
            self.assertIn("(changed filter: base)", default_proc.stderr)

            json_proc = self._run_cli("--changed=base", "--json", str(repo_root))
            self.assertEqual(json_proc.returncode, 0, msg=json_proc.stderr)
            json_payload = json.loads(json_proc.stdout)
            self.assertEqual(json_payload["changed_filter"], "base")
            self.assertEqual(json_payload["coverage"]["files_checked"], 2)

            outline_proc = self._run_cli("--changed=base", "--outline", str(repo_root))
            self.assertEqual(outline_proc.returncode, 0, msg=outline_proc.stderr)
            self.assertIn("committed.py", outline_proc.stdout)
            self.assertIn("local_new.py", outline_proc.stdout)
            self.assertNotIn("legacy.py", outline_proc.stdout)
            self.assertIn("(changed filter: base)", outline_proc.stderr)

            receipt_proc = self._run_cli("--changed=base", "--receipt", str(repo_root))
            self.assertEqual(receipt_proc.returncode, 0, msg=receipt_proc.stderr)
            structure_row = next(
                line
                for line in receipt_proc.stdout.splitlines()
                if "**Structural Compliance**" in line
            )
            self.assertIn("| PASS |", structure_row)
            self.assertIn("2 files checked", structure_row)
            self.assertIn("(changed filter: base)", structure_row)
            self.assertIn("0 block", structure_row)

            xray_proc = self._run_cli("--changed=base", "--xray", "--json", str(repo_root))
            self.assertEqual(xray_proc.returncode, 0, msg=xray_proc.stderr)
            xray_payload = json.loads(xray_proc.stdout)
            self.assertEqual(xray_payload["changed_filter"], "base")
            self.assertEqual(len(xray_payload["files"]), 2)
            self.assertTrue(all("legacy.py" not in row["path"] for row in xray_payload["files"]))

            xray_text = self._run_cli("--changed=base", "--xray", str(repo_root))
            self.assertEqual(xray_text.returncode, 0, msg=xray_text.stderr)
            self.assertIn("(changed filter: base)", xray_text.stderr)

    def test_spaces_renames_unicode_and_unborn_repo(self) -> None:
        from topdown.shell.git import _parse_porcelain_z_paths as parse_porcelain_z_paths

        porcelain_sample = (
            b" M dir/with spaces.py\x00"
            b"R  new name.py\x00old name.py\x00"
            b"A  caf\xc3\xa9.py\x00"
            b"?? sub/extra file.py\x00"
        )
        self.assertEqual(
            parse_porcelain_z_paths(porcelain_sample),
            ("dir/with spaces.py", "new name.py", "café.py", "sub/extra file.py"),
        )

        with tempfile.TemporaryDirectory() as unborn_dir:
            unborn_root = Path(unborn_dir)
            self._init_git_repo(unborn_root)
            (unborn_root / ".gitignore").write_text("ignored.py\n", encoding="utf-8")
            (unborn_root / "ignored.py").write_text(VIOLATING_PY, encoding="utf-8")
            (unborn_root / "staged space.py").write_text(CLEAN_PY, encoding="utf-8")
            nested_file = unborn_root / "nested" / "untracked file.py"
            nested_file.parent.mkdir()
            nested_file.write_text(CLEAN_PY, encoding="utf-8")
            subprocess.run(
                ["git", "add", "staged space.py"],
                cwd=str(unborn_root),
                check=True,
                capture_output=True,
            )

            unborn_proc = self._run_cli("--changed", "--json", str(unborn_root))
            self.assertEqual(unborn_proc.returncode, 0, msg=unborn_proc.stderr + unborn_proc.stdout)
            unborn_payload = json.loads(unborn_proc.stdout)
            self.assertEqual(unborn_payload["changed_filter"], "HEAD")
            self.assertEqual(unborn_payload["coverage"]["files_checked"], 2)

        with tempfile.TemporaryDirectory() as rename_dir:
            rename_root = Path(rename_dir)
            self._init_git_repo(rename_root)
            (rename_root / "legacy.py").write_text(VIOLATING_PY, encoding="utf-8")
            (rename_root / "old space.py").write_text(CLEAN_PY, encoding="utf-8")
            (rename_root / "café orig.py").write_text(CLEAN_PY, encoding="utf-8")
            subprocess.run(
                ["git", "add", "."], cwd=str(rename_root), check=True, capture_output=True
            )
            subprocess.run(
                ["git", "commit", "-m", "init"],
                cwd=str(rename_root),
                check=True,
                capture_output=True,
            )

            subprocess.run(
                ["git", "mv", "old space.py", "new space.py"],
                cwd=str(rename_root),
                check=True,
                capture_output=True,
            )
            (rename_root / "café orig.py").rename(rename_root / "café renamed.py")

            rename_proc = self._run_cli("--changed", "--json", str(rename_root))
            self.assertEqual(rename_proc.returncode, 0, msg=rename_proc.stderr + rename_proc.stdout)
            rename_payload = json.loads(rename_proc.stdout)
            self.assertEqual(rename_payload["coverage"]["files_checked"], 2)
            self.assertEqual(rename_payload["violations"], [])

    def test_docs_only_change_and_filter_targets_recompute_partials(self) -> None:
        from topdown.shell.discovery import ScanTargets, filter_targets_to_changed

        with tempfile.TemporaryDirectory() as tmp_dir:
            repo_root = Path(tmp_dir).resolve()
            self._init_git_repo(repo_root)
            legacy_py = repo_root / "legacy.py"
            widget_sv = repo_root / "Widget.svelte"
            readme_md = repo_root / "README.md"
            legacy_py.write_text(VIOLATING_PY, encoding="utf-8")
            widget_sv.write_text(
                '<script lang="ts">\nconst count = 1;\n</script>\n', encoding="utf-8"
            )
            readme_md.write_text("# Initial\n", encoding="utf-8")
            subprocess.run(["git", "add", "."], cwd=str(repo_root), check=True, capture_output=True)
            subprocess.run(
                ["git", "commit", "-m", "init"], cwd=str(repo_root), check=True, capture_output=True
            )

            raw_targets = ScanTargets(
                files=(legacy_py, widget_sv),
                partial_files=1,
                partial_scopes=("svelte-script-only: markup/CSS/runes not analyzed",),
                excluded_count=3,
                unsupported_files=1,
                unsupported_extensions=(".md",),
            )
            filtered_empty = filter_targets_to_changed(raw_targets, frozenset({readme_md}))
            self.assertEqual(filtered_empty.files, ())
            self.assertEqual(filtered_empty.partial_files, 0)
            self.assertEqual(filtered_empty.partial_scopes, ())
            self.assertEqual(filtered_empty.excluded_count, 3)
            self.assertEqual(filtered_empty.unsupported_files, 1)

            readme_md.write_text("# Docs update\n", encoding="utf-8")
            for flags in (
                [],
                ["--json"],
                ["--outline"],
                ["--outline", "--json"],
                ["--receipt"],
                ["--xray"],
                ["--xray", "--json"],
            ):
                self._assert_docs_only_mode_output(repo_root, flags)

    def _assert_docs_only_mode_output(self, repo_root: Path, flags: list[str]) -> None:
        proc = self._run_cli("--changed", *flags, str(repo_root))
        self.assertEqual(proc.returncode, 0, msg=f"flags={flags} stderr={proc.stderr}")
        if "--receipt" in flags:
            structure_row = next(
                line for line in proc.stdout.splitlines() if "**Structural Compliance**" in line
            )
            self.assertIn("| PASS |", structure_row)
            self.assertIn("0 files checked", structure_row)
            self.assertIn("(changed filter: HEAD)", structure_row)
            return
        if "--json" not in flags:
            self.assertEqual(proc.stdout, "")
            self.assertIn("0 checked", proc.stderr)
            self.assertIn("(changed filter: HEAD)", proc.stderr)
            return
        parsed = json.loads(proc.stdout)
        if flags == ["--outline", "--json"]:
            self.assertEqual(parsed, {"schema_version": 1, "files": []})
            return
        self.assertEqual(parsed["changed_filter"], "HEAD")
        self.assertEqual(parsed["coverage"]["files_checked"], 0)
        self.assertEqual(parsed["coverage"]["files_partial"], 0)
        self.assertEqual(parsed["coverage"]["files_unsupported"], 1)

    def test_changed_error_cases_and_cli_grammar(self) -> None:

        with tempfile.TemporaryDirectory() as plain_dir:
            plain_root = Path(plain_dir)
            (plain_root / "clean.py").write_text(CLEAN_PY, encoding="utf-8")
            non_git_proc = self._run_cli("--changed", str(plain_root))
            self.assertEqual(non_git_proc.returncode, 2)
            self.assertIn("git", non_git_proc.stderr.lower())

        with tempfile.TemporaryDirectory() as git_dir:
            git_root = Path(git_dir)
            self._init_git_repo(git_root)
            (git_root / "clean.py").write_text(CLEAN_PY, encoding="utf-8")
            (git_root / "README.md").write_text("# Docs\n", encoding="utf-8")
            subprocess.run(["git", "add", "."], cwd=str(git_root), check=True, capture_output=True)
            subprocess.run(
                ["git", "commit", "-m", "init"], cwd=str(git_root), check=True, capture_output=True
            )

            bad_ref = self._run_cli("--changed=does-not-exist", str(git_root))
            self.assertEqual(bad_ref.returncode, 2)
            self.assertIn("does-not-exist", bad_ref.stderr)

            empty_ref = self._run_cli("--changed=", str(git_root))
            self.assertEqual(empty_ref.returncode, 2)
            self.assertIn("Invalid git ref for --changed", empty_ref.stderr)

            missing_path = self._run_cli("--changed", str(git_root / "missing.py"))
            self.assertEqual(missing_path.returncode, 2)

            unsupported_file = self._run_cli("--changed", str(git_root / "README.md"))
            self.assertEqual(unsupported_file.returncode, 2)
            self.assertIn("README.md", unsupported_file.stderr)

        probe = (
            "import sys; sys.modules['tree_sitter_language_pack'] = None; "
            "import topdown.shell.cli as cli; import topdown.shell.git as git; "
            "from topdown.shell.discovery import filter_targets_to_changed; "
            "assert callable(git.resolve_changed_paths) and callable(filter_targets_to_changed) "
            "and callable(cli.main_entry)"
        )
        lazy_proc = subprocess.run(
            [sys.executable, "-c", probe], cwd=str(ROOT_DIR), capture_output=True, text=True
        )
        self.assertEqual(lazy_proc.returncode, 0, msg=lazy_proc.stderr)

    def test_changed_exits_one_and_reports_only_modified_file_violations(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo_root = Path(tmp_dir)
            self._init_git_repo(repo_root)
            (repo_root / "legacy.py").write_text(VIOLATING_PY, encoding="utf-8")
            modified_file = repo_root / "modified.py"
            modified_file.write_text(CLEAN_PY, encoding="utf-8")
            subprocess.run(["git", "add", "."], cwd=str(repo_root), check=True, capture_output=True)
            subprocess.run(
                ["git", "commit", "-m", "initial"],
                cwd=str(repo_root),
                check=True,
                capture_output=True,
            )

            modified_file.write_text(VIOLATING_PY, encoding="utf-8")

            text_proc = self._run_cli("--changed", str(repo_root))
            self.assertEqual(text_proc.returncode, 1, msg=text_proc.stderr + text_proc.stdout)
            self.assertIn("modified.py", text_proc.stdout)
            self.assertIn("[CANON-01/order]", text_proc.stdout)
            self.assertNotIn("legacy.py", text_proc.stdout)
            self.assertIn("1 checked", text_proc.stderr)
            self.assertIn("(changed filter: HEAD)", text_proc.stderr)

            json_proc = self._run_cli("--changed", "--json", str(repo_root))
            self.assertEqual(json_proc.returncode, 1, msg=json_proc.stderr + json_proc.stdout)
            payload = json.loads(json_proc.stdout)
            self.assertEqual(payload["changed_filter"], "HEAD")
            self.assertEqual(payload["coverage"]["files_checked"], 1)
            self.assertGreater(len(payload["violations"]), 0)
            self.assertTrue(all("modified.py" in entry["path"] for entry in payload["violations"]))
            self.assertFalse(any("legacy.py" in entry["path"] for entry in payload["violations"]))


if __name__ == "__main__":
    unittest.main()
