"""Focused tests for `setup --dry-run --json` hook preview and local-scope home isolation."""

from __future__ import annotations

import io
import json
import subprocess
import sys
import tempfile
import unittest
from functools import partial
from pathlib import Path
from unittest import mock

from topdown.shell.harness_hooks import merge_hooks
from topdown.shell.setup_cmd import SetupOptions, run_setup

ROOT_DIR = Path(__file__).resolve().parents[2]
REAL_EXISTS = Path.exists


def _run_cli(args: list[str]) -> dict[str, object]:
    proc = subprocess.run(
        [sys.executable, "-m", "topdown", *args],
        cwd=str(ROOT_DIR),
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    if proc.returncode != 0:
        raise AssertionError(f"rc={proc.returncode}\nstderr={proc.stderr}\nstdout={proc.stdout}")
    return json.loads(proc.stdout)


def _exists_without_home(
    self_path: Path, *, blocked_home: Path, follow_symlinks: bool = True
) -> bool:
    if blocked_home in self_path.parents or self_path == blocked_home:
        raise PermissionError(f"Global home should not be probed: {self_path}")
    return REAL_EXISTS(self_path, follow_symlinks=follow_symlinks)


class TestSetupDryRunPreview(unittest.TestCase):
    def test_dry_run_json_includes_exact_hook_entry_preview(self) -> None:
        with tempfile.TemporaryDirectory() as repo_tmp, tempfile.TemporaryDirectory() as home_tmp:
            repo_dir = Path(repo_tmp)
            home_dir = Path(home_tmp)
            self._check_digest_preview(repo_dir, home_dir, digest_flag=[], digest_enabled=True)
            self._check_digest_preview(
                repo_dir, home_dir, digest_flag=["--no-digest"], digest_enabled=False
            )

    def _check_digest_preview(
        self, repo_dir: Path, home_dir: Path, *, digest_flag: list[str], digest_enabled: bool
    ) -> None:
        payload = _run_cli(
            [
                "setup",
                str(repo_dir),
                "--scope",
                "local",
                "--agent",
                "antigravity,claude",
                "--home",
                str(home_dir),
                "--dry-run",
                "--json",
                *digest_flag,
            ]
        )
        self.assertEqual(
            set(payload.keys()),
            {"schema_version", "scope", "agents", "dry_run", "uninstall", "actions", "notes"},
        )
        self.assertEqual(payload["schema_version"], 1)
        self.assertTrue(payload["dry_run"])
        self.assertFalse(payload["uninstall"])
        actions = payload["actions"]
        assert isinstance(actions, list)
        hook_rows = {row["agent"]: row for row in actions if row["kind"] == "hooks"}
        self.assertEqual(set(hook_rows), {"antigravity", "claude"})
        self.assertEqual(
            hook_rows["antigravity"]["hook_entry"],
            merge_hooks("antigravity", {}, uninstall=False, digest=digest_enabled),
        )
        self.assertEqual(
            hook_rows["claude"]["hook_entry"],
            merge_hooks("claude", {}, uninstall=False, digest=digest_enabled),
        )
        self.assertEqual(list(repo_dir.iterdir()), [])
        self.assertEqual(list(home_dir.iterdir()), [])

    def test_uninstall_dry_run_json_omits_hook_entry_preview(self) -> None:
        with tempfile.TemporaryDirectory() as repo_tmp, tempfile.TemporaryDirectory() as home_tmp:
            repo_dir = Path(repo_tmp)
            home_dir = Path(home_tmp)
            payload = _run_cli(
                [
                    "uninstall",
                    str(repo_dir),
                    "--scope",
                    "local",
                    "--agent",
                    "antigravity",
                    "--home",
                    str(home_dir),
                    "--dry-run",
                    "--json",
                ]
            )
            actions = payload["actions"]
            assert isinstance(actions, list)
            hooks = [row for row in actions if row["kind"] == "hooks"]
            self.assertEqual(len(hooks), 1)
            self.assertNotIn("hook_entry", hooks[0])

    def test_dry_run_local_skips_global_home_probe(self) -> None:
        with tempfile.TemporaryDirectory() as repo_tmp, tempfile.TemporaryDirectory() as home_tmp:
            repo_dir = Path(repo_tmp)
            home_dir = Path(home_tmp)
            (repo_dir / ".claude").mkdir()
            guarded = partial(_exists_without_home, blocked_home=home_dir)

            auto_buf = io.StringIO()
            with (
                mock.patch.object(Path, "exists", autospec=True, side_effect=guarded),
                mock.patch("sys.stdout", auto_buf),
            ):
                auto_code = run_setup(
                    SetupOptions(
                        target_dir=repo_dir,
                        home_dir=home_dir,
                        scope="local",
                        dry_run=True,
                        as_json=True,
                    )
                )
            self.assertEqual(auto_code, 0)
            auto_payload = json.loads(auto_buf.getvalue())
            self.assertEqual(auto_payload["scope"], "local")
            self.assertEqual(auto_payload["agents"], ["claude"])

            explicit_buf = io.StringIO()
            with (
                mock.patch.object(Path, "exists", autospec=True, side_effect=guarded),
                mock.patch("sys.stdout", explicit_buf),
            ):
                explicit_code = run_setup(
                    SetupOptions(
                        target_dir=repo_dir,
                        home_dir=home_dir,
                        scope="local",
                        agents=("antigravity",),
                        dry_run=True,
                        as_json=True,
                    )
                )
            self.assertEqual(explicit_code, 0)
            explicit_payload = json.loads(explicit_buf.getvalue())
            self.assertEqual(explicit_payload["agents"], ["antigravity"])


if __name__ == "__main__":
    unittest.main()
