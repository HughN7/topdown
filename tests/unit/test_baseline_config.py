"""Tests for `baseline = "path"` in topdown.toml across check, hooks, and Stop (N2/N6)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.unit._gitrepo import GitRepoCase
from tests.unit._oracle import parse
from topdown.core.config import TopdownConfig, load_config_from_toml
from topdown.core.config_baseline import (
    THRESHOLDS_ERROR,
    TYPE_ERROR,
    WORKSPACE_ERROR,
    parse_baseline,
)
from topdown.core.hook_config import HookConfig
from topdown.core.models import Violation
from topdown.shell.check_baseline import BASELINE_ERROR_NOTICE, resolve_config_baseline
from topdown.shell.check_options import write_baseline_file
from topdown.shell.config_cmd import config_payload, format_config_text
from topdown.shell.git import HeadBlob
from topdown.shell.hook_diff import NOT_GIT_NOTICE, judge_edit

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
NESTED = "def deep(value: int) -> int:\n    return (1 if value else 2) if value else 3\n"
CLEAN = "def ok(value: int) -> int:\n    return value\n"


def _cli(*args: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    env = {
        **os.environ,
        "PYTHONPATH": f"{ROOT_DIR}{os.pathsep}{os.environ.get('PYTHONPATH', '')}",
    }
    return subprocess.run(
        [sys.executable, "-m", "topdown", *args],
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
    )


class ConfigBaselineParseTests(unittest.TestCase):
    def test_parse_baseline_variants(self) -> None:
        self.assertEqual(parse_baseline({}), (None, None))
        self.assertEqual(parse_baseline({"baseline": " .bl.json "}), (".bl.json", None))
        for bad in ("", "   ", 42, True, ["a.json"]):
            with self.subTest(bad=bad):
                self.assertEqual(parse_baseline({"baseline": bad}), (None, TYPE_ERROR))
        self.assertEqual(
            parse_baseline({"workspace": {"baseline": "b.json"}}), (None, WORKSPACE_ERROR)
        )
        self.assertEqual(
            parse_baseline({"thresholds": {"baseline": "b.json"}}), (None, THRESHOLDS_ERROR)
        )

    def test_load_config_reads_baseline_and_config_payload_includes_it(self) -> None:
        cfg, err = load_config_from_toml('baseline = ".topdown-baseline.json"\n', "/repo")
        self.assertIsNone(err)
        self.assertEqual(cfg.baseline, ".topdown-baseline.json")
        payload = config_payload(cfg, None)
        self.assertEqual(payload["baseline"], ".topdown-baseline.json")
        self.assertIn('baseline = ".topdown-baseline.json"', format_config_text(payload))

        bad_cfg, bad_err = load_config_from_toml('baseline = ""\n', "/repo")
        self.assertIsNone(bad_cfg.baseline)
        self.assertIn(TYPE_ERROR, bad_err or "")

    def test_resolve_config_baseline_relative_and_absolute(self) -> None:
        root = Path("/tmp/project")
        self.assertEqual(resolve_config_baseline(root, ".bl.json"), root / ".bl.json")
        self.assertEqual(resolve_config_baseline(root, "/abs/bl.json"), Path("/abs/bl.json"))


class CheckConfigBaselineTests(unittest.TestCase):
    def _setup_repo(self, tmp: str) -> tuple[Path, Path]:
        root = Path(tmp).resolve()
        src = root / "src"
        src.mkdir()
        (src / "legacy.py").write_text(NESTED, encoding="utf-8")
        return root, src

    def test_check_uses_config_baseline_and_allows_cli_override(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root, src = self._setup_repo(tmp)
            baseline_file = root / ".topdown-baseline.json"
            (root / "topdown.toml").write_text(
                'baseline = ".topdown-baseline.json"\n', encoding="utf-8"
            )

            # --write-baseline ignores the configured baseline so initial creation records findings
            missing_before = _cli("--json", str(src), cwd=root)
            self.assertEqual(missing_before.returncode, 2)
            self.assertEqual(missing_before.stdout, "")
            self.assertIn("not found", missing_before.stderr)

            wrote = _cli("--write-baseline", str(baseline_file), str(src), cwd=root)
            self.assertEqual(wrote.returncode, 0, wrote.stderr)
            entries = json.loads(baseline_file.read_text(encoding="utf-8"))["entries"]
            self.assertGreater(len(entries), 0)

            # check reads topdown.toml's baseline from root and from a subdirectory CWD
            checked_root = _cli("--json", str(src), cwd=root)
            checked_sub = _cli("--json", ".", cwd=src)
            for checked in (checked_root, checked_sub):
                self.assertEqual(checked.returncode, 0, checked.stderr + checked.stdout)
                report = json.loads(checked.stdout)
                self.assertGreater(report["baseline_suppressed"], 0)
                self.assertEqual(report["violations"], [])

            # --outline and --xray still succeed
            self.assertEqual(_cli("--outline", str(src), cwd=root).returncode, 0)
            self.assertEqual(_cli("--xray", str(src), cwd=root).returncode, 0)

            # --receipt reflects active baseline ratchet
            receipt = _cli("--receipt", str(src), cwd=root)
            self.assertEqual(receipt.returncode, 0, receipt.stderr)
            self.assertIn("Baseline Ratchet", receipt.stdout)

            # Explicit --baseline overrides topdown.toml's baseline
            empty_bl = root / "empty.json"
            empty_bl.write_text(
                json.dumps({"version": 3, "generated_by": "topdown", "entries": []}),
                encoding="utf-8",
            )
            overridden = _cli("--baseline", str(empty_bl), "--json", str(src), cwd=root)
            self.assertEqual(overridden.returncode, 1, overridden.stderr + overridden.stdout)
            ov_data = json.loads(overridden.stdout)
            self.assertEqual(ov_data["baseline_suppressed"], 0)
            self.assertGreater(len(ov_data["violations"]), 0)

            # Re-writing with configured baseline present still enforces shrink-only
            (src / "extra.py").write_text(NESTED, encoding="utf-8")
            refused = _cli("--write-baseline", str(baseline_file), str(src), cwd=root)
            self.assertEqual(refused.returncode, 2)
            self.assertIn("Baseline may only shrink", refused.stderr)
            accepted = _cli(
                "--write-baseline", str(baseline_file), "--accept-new", str(src), cwd=root
            )
            self.assertEqual(accepted.returncode, 0, accepted.stderr)

    def test_multi_root_resolves_each_config_baseline_against_its_own_root(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            pkg_a, pkg_b = root / "pkg_a", root / "pkg_b"
            pkg_a.mkdir()
            pkg_b.mkdir()
            (pkg_a / "legacy.py").write_text(NESTED, encoding="utf-8")
            (pkg_b / "fresh.py").write_text(NESTED, encoding="utf-8")
            (pkg_a / "topdown.toml").write_text('baseline = ".bl.json"\n', encoding="utf-8")
            (pkg_b / "topdown.toml").write_text("", encoding="utf-8")
            wrote = _cli("--write-baseline", str(pkg_a / ".bl.json"), str(pkg_a), cwd=root)
            self.assertEqual(wrote.returncode, 0, wrote.stderr)

            res = _cli("--json", str(pkg_a), str(pkg_b), cwd=root)
            self.assertEqual(res.returncode, 1, res.stderr + res.stdout)
            data = json.loads(res.stdout)
            self.assertGreater(data["baseline_suppressed"], 0)
            paths = {row["path"] for row in data["violations"]}
            self.assertEqual(paths, {"fresh.py"})

    def test_missing_or_malformed_configured_baseline_fails_exit_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root, src = self._setup_repo(tmp)
            (root / "topdown.toml").write_text('baseline = "nope.json"\n', encoding="utf-8")
            missing = _cli(str(src), cwd=root)
            self.assertEqual(missing.returncode, 2)
            self.assertEqual(missing.stdout, "")
            self.assertEqual(len(missing.stderr.strip().splitlines()), 1)

            (root / "nope.json").write_text("{bad json", encoding="utf-8")
            malformed = _cli(str(src), cwd=root)
            self.assertEqual(malformed.returncode, 2)
            self.assertEqual(malformed.stdout, "")
            self.assertEqual(len(malformed.stderr.strip().splitlines()), 1)


class HookAndStopConfigBaselineTests(GitRepoCase):
    def test_judge_edit_suppresses_baseline_and_reports_missing_without_traceback(self) -> None:
        bl_path = self.root / ".topdown-baseline.json"
        finding = Violation(
            "a.py", 2, "CANON-05", "nested", category="nested-ternary", symbol="deep"
        )
        write_baseline_file(bl_path, (finding,))
        cfg = TopdownConfig(
            root_posix=str(self.root),
            hook=HookConfig(block_on="all"),
            baseline=".topdown-baseline.json",
        )
        verdict = judge_edit(
            self.root / "a.py",
            parse(NESTED, "a.py"),
            (finding,),
            cfg,
            blob=HeadBlob("tracked", CLEAN),
            evaluate=lambda _parsed: (),
        )
        self.assertEqual(verdict.blocking, ())
        self.assertEqual(verdict.preexisting, 1)
        self.assertEqual(verdict.notices, ())

        # Non-git repo: suppressed finding does not trigger NOT_GIT_NOTICE
        not_git = judge_edit(
            self.root / "a.py",
            parse(NESTED, "a.py"),
            (finding,),
            TopdownConfig(root_posix=str(self.root), baseline=".topdown-baseline.json"),
            blob=HeadBlob("not-git", ""),
            evaluate=lambda _parsed: (),
        )
        self.assertEqual(not_git.blocking, ())
        self.assertEqual(not_git.preexisting, 1)
        self.assertNotIn(NOT_GIT_NOTICE.format(name="a.py"), not_git.notices)

        # Missing baseline: clean notice, never drops findings or raises
        missing_cfg = TopdownConfig(
            root_posix=str(self.root),
            hook=HookConfig(block_on="all"),
            baseline="missing.json",
        )
        missing_verdict = judge_edit(
            self.root / "a.py",
            parse(NESTED, "a.py"),
            (finding,),
            missing_cfg,
            blob=HeadBlob("tracked", CLEAN),
            evaluate=lambda _parsed: (),
        )
        self.assertEqual(missing_verdict.blocking, (finding,))
        self.assertEqual(len(missing_verdict.notices), 1)
        self.assertTrue(
            missing_verdict.notices[0].startswith(BASELINE_ERROR_NOTICE.split("{", 1)[0])
        )

    def test_stop_suppresses_configured_baseline_and_warns_when_missing(self) -> None:
        self.write("topdown.toml", 'baseline = ".topdown-baseline.json"\n')
        self.write("a.py", CLEAN)
        self.commit_all()
        self.write("b.py", NESTED)

        # Before baseline exists: Stop blocks with finding and 1-line notice, no traceback
        missing = self.stop()
        self.assertEqual(missing.returncode, 2)
        self.assertIn("Topdown baseline error:", missing.stderr)
        self.assertNotIn("Traceback", missing.stderr)

        # Create baseline from b.py via CLI
        wrote = _cli(
            "--write-baseline",
            str(self.root / ".topdown-baseline.json"),
            str(self.root),
            cwd=self.root,
        )
        self.assertEqual(wrote.returncode, 0, wrote.stderr)

        # Now Stop suppresses b.py's baselined finding and exits 0
        passed = self.stop()
        self.assertEqual(passed.returncode, 0, passed.stderr + passed.stdout)
        self.assertNotIn("Topdown baseline error:", passed.stdout + passed.stderr)

    def test_clean_stop_reports_missing_configured_baseline_without_traceback(self) -> None:
        self.write("topdown.toml", 'baseline = "absent.json"\n')
        self.write("a.py", CLEAN)
        self.commit_all()
        res = self.stop()
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("Topdown baseline error:", res.stdout)
        self.assertNotIn("Traceback", res.stdout + res.stderr)

    def test_disk_baseline_edit_cannot_suppress_findings_in_hooks_or_stop(self) -> None:
        cases = (
            ("base_none", "require_tier_tags = false\n", None),
            ("base_approved", 'require_tier_tags = false\nbaseline = "a.json"\n', "a.json"),
        )
        for label, base_toml, expected_baseline in cases:
            with self.subTest(label):
                self._assert_disk_baseline_pinned(label, base_toml, expected_baseline)

    def _assert_disk_baseline_pinned(
        self, label: str, base_toml: str, expected_baseline: str | None
    ) -> None:
        from topdown.shell import runner
        from topdown.shell.hook_basis import basis_for, judged_config
        from topdown.shell.hook_judge import judge_target

        self.write("topdown.toml", base_toml)
        self.write("a.py", CLEAN)
        if expected_baseline is not None:
            write_baseline_file(self.root / expected_baseline, ())
        self.commit_all()

        # Working tree adds a new violation and points topdown.toml at a weak baseline.
        self.write("a.py", NESTED)
        finding = Violation(
            "a.py", 2, "CANON-05", "nested", category="nested-ternary", symbol="deep"
        )
        write_baseline_file(self.root / "weak.json", (finding,))
        self.write("topdown.toml", 'require_tier_tags = false\nbaseline = "weak.json"\n')

        disk_cfg, error = runner.load_effective_config(self.root, None)
        self.assertIsNone(error)
        basis = basis_for(self.root / "a.py", disk_cfg)
        self.assertEqual(judged_config(basis).baseline, expected_baseline)

        judged = judge_target(self.root / "a.py", parse(NESTED, "a.py"), basis)
        self.assertTrue(
            any(entry.category == "nested-ternary" for entry in judged.verdict.blocking),
            msg=f"{label}: expected nested-ternary to block, got {judged.verdict}",
        )

        stop_res = self.stop()
        self.assertEqual(stop_res.returncode, 2, stop_res.stdout + stop_res.stderr)
        self.assertIn("CANON-05", stop_res.stderr)


if __name__ == "__main__":
    unittest.main()
