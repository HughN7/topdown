from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from topdown.core.config import load_config_from_toml
from topdown.shell.init_propose import ORDER_CHOICES, ask_order
from topdown.shell.init_scan import scan_repo_layout
from topdown.shell.init_toml import (
    StarterSettings,
    build_init_manifest,
    format_init_text,
    workspace_text_lines,
)

ROOT_DIR = Path(__file__).resolve().parents[1]
FUNCS = (
    "def f0() -> int:\n    return 0\n",
    "def f1() -> int:\n    return f0()\n",
    "def f2() -> int:\n    return f0() + f1()\n",
    "def f3() -> int:\n    return f0() + f1() + f2()\n",
    "def f4() -> int:\n    return f0() + f1() + f2() + f3()\n",
)


def write_repo(root: Path, *, reverse: bool = False) -> None:
    (root / "src").mkdir()
    funcs = FUNCS[::-1] if reverse else FUNCS
    (root / "src" / "app.py").write_text("\n\n".join(funcs), encoding="utf-8")


def run_init(root: Path, home: Path, *flags: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "topdown", "init", str(root), *flags]
        + ["--home", str(home), "--json"],
        cwd=str(ROOT_DIR),
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


class InitOrderTests(unittest.TestCase):
    def test_yes_writes_detected_callees_first(self) -> None:
        with tempfile.TemporaryDirectory() as repo, tempfile.TemporaryDirectory() as home:
            root = Path(repo)
            write_repo(root)
            proc = run_init(root, Path(home), "--yes")
            self.assertEqual(proc.returncode, 0, msg=proc.stderr + proc.stdout)
            manifest = json.loads(proc.stdout)
            self.assertEqual(
                manifest["order"],
                {
                    "proposed": "callees-first",
                    "callee_above": 10,
                    "callee_below": 0,
                    "written": "callees-first",
                },
            )
            text = (root / "topdown.toml").read_text(encoding="utf-8")
            lines = text.splitlines()
            first_table = next(i for i, ln in enumerate(lines) if ln.startswith("["))
            self.assertIn('order = "callees-first"', lines[:first_table])
            self.assertEqual(load_config_from_toml(text, "")[0].order, "callees-first")

    def test_without_yes_writes_default_and_reports_proposal(self) -> None:
        with tempfile.TemporaryDirectory() as repo, tempfile.TemporaryDirectory() as home:
            root = Path(repo)
            write_repo(root)
            proc = run_init(root, Path(home), "--dry-run")
            self.assertEqual(proc.returncode, 0, msg=proc.stderr + proc.stdout)
            order = json.loads(proc.stdout)["order"]
            self.assertEqual(order["proposed"], "callees-first")
            self.assertEqual(order["written"], "callers-first")

    def test_callers_first_repo(self) -> None:
        with tempfile.TemporaryDirectory() as repo, tempfile.TemporaryDirectory() as home:
            root = Path(repo)
            write_repo(root, reverse=True)
            proc = run_init(root, Path(home), "--yes")
            self.assertEqual(proc.returncode, 0, msg=proc.stderr + proc.stdout)
            order = json.loads(proc.stdout)["order"]
            self.assertEqual(order["proposed"], "callers-first")
            self.assertEqual(order["callee_below"], 10)

    def test_text_line(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_repo(root)
            scan = scan_repo_layout(root)
            manifest = build_init_manifest(scan, "created", StarterSettings())
            order = {"proposed": "callees-first", "callee_above": 10, "callee_below": 0}
            manifest["order"] = {**order, "written": "callees-first"}
            self.assertIn(
                "Order direction: proposed callees-first (10 of 10 call edges have the callee "
                'above its caller); topdown.toml: order = "callees-first"',
                format_init_text(manifest),
            )
            manifest["order"] = {**order, "written": None}
            self.assertIn(
                "its caller); topdown.toml exists, order not changed", format_init_text(manifest)
            )

    def test_workspace_hint_mentions_order(self) -> None:
        lines = workspace_text_lines({"workspace_packages": ["pkg"]})
        hint = "package topdown.toml files do not inherit order; set it in each one"
        self.assertTrue(any(hint in line for line in lines))

    def test_ask_order_offers_both_with_proposal_default(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_repo(root)
            scan = scan_repo_layout(root)
            with mock.patch(
                "topdown.shell.init_propose.ask_select", return_value="callees-first"
            ) as asked:
                self.assertEqual(ask_order(scan), "callees-first")
            asked.assert_called_once_with(
                "Order direction for CANON-01/order (existing code suggests callees-first):",
                ORDER_CHOICES,
                default="callees-first",
            )
            with mock.patch("topdown.shell.init_propose.ask_select", return_value=None):
                self.assertIsNone(ask_order(scan))


if __name__ == "__main__":
    unittest.main()
