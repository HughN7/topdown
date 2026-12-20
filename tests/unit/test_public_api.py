"""Tests for the public Python library API (`topdown.api.check`)."""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import topdown
from topdown import api
from topdown.api import CheckFinding, CheckResult, check
from topdown.core.report.schema import SCHEMA_VERSION

REPO_ROOT = Path(__file__).resolve().parents[2]

CLEAN_PY = """\
# Clean helper
def add(left: int, right: int) -> int:
    return left + right
"""

BLOCKING_PY = """\
# Deeply nested function triggering CANON-05/nesting
def deep(items: list[int]) -> int:
    total = 0
    for item in items:
        if item > 0:
            if item % 2 == 0:
                if item < 100:
                    if item != 42:
                        total += item
    return total
"""

WARN_PY = """\
# Nesting depth 3 emits a warning under default thresholds
def mild(items: list[int]) -> int:
    total = 0
    for item in items:
        if item > 0:
            if item % 2 == 0:
                total += item
    return total
"""

SYNTAX_ERROR_PY = "def broken(:\n    pass\n"

CONFIG_TOML = "require_tier_tags = false\n"


def _init_git_repo(root: Path) -> str:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.com",
    }
    subprocess.run(["git", "init"], cwd=root, env=env, check=True, capture_output=True)
    subprocess.run(["git", "add", "."], cwd=root, env=env, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", "initial"],
        cwd=root,
        env=env,
        check=True,
        capture_output=True,
    )
    proc = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=root,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )
    return proc.stdout.strip()


def _run_captured(*args: object, **kwargs: object) -> tuple[CheckResult, str, str]:
    stdout = io.StringIO()
    stderr = io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        result = check(*args, **kwargs)  # type: ignore[arg-type]
    return result, stdout.getvalue(), stderr.getvalue()


class PublicApiTests(unittest.TestCase):
    def test_exports_and_lazy_attribute(self) -> None:
        self.assertEqual(api.__all__, ["CheckFinding", "CheckResult", "check"])
        self.assertIs(topdown.api, api)
        self.assertIs(topdown.api.check, check)
        self.assertIs(topdown.api.CheckFinding, CheckFinding)
        self.assertIs(topdown.api.CheckResult, CheckResult)

    def test_clean_check_and_path_input_forms(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "topdown.toml").write_text(CONFIG_TOML, encoding="utf-8")
            target = root / "clean.py"
            target.write_text(CLEAN_PY, encoding="utf-8")
            self._assert_clean_inputs(target)

    def _assert_clean_inputs(self, target: Path) -> None:
        for given in (target, str(target), [target], (str(target),)):
            with self.subTest(given=type(given).__name__):
                outcome, out, err = _run_captured(given)
                self.assertEqual(out, "")
                self.assertEqual(err, "")
                self.assertEqual(outcome.schema_version, SCHEMA_VERSION)
                self.assertEqual(outcome.exit_code, 0)
                self.assertTrue(outcome.passed)
                self.assertEqual(outcome.files_checked, 1)
                self.assertEqual(outcome.blocking_count, 0)
                self.assertEqual(outcome.advisory_count, 0)
                self.assertEqual(outcome.findings, ())
                self.assertIsNone(outcome.changed_ref)

    def test_blocking_finding_and_serialization(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "topdown.toml").write_text(CONFIG_TOML, encoding="utf-8")
            (root / "bad.py").write_text(BLOCKING_PY, encoding="utf-8")
            outcome, out, err = _run_captured(root)
            self.assertEqual(out, "")
            self.assertEqual(err, "")
            self.assertEqual(outcome.exit_code, 1)
            self.assertFalse(outcome.passed)
            self.assertEqual(outcome.files_checked, 1)
            self.assertGreaterEqual(outcome.blocking_count, 1)
            self.assertEqual(len(outcome.findings), outcome.blocking_count + outcome.advisory_count)
            first = outcome.findings[0]
            self.assertIsInstance(first, CheckFinding)
            self.assertEqual(first.file, "bad.py")
            self.assertEqual(first.level, "block")
            self.assertFalse(first.waived)
            self.assertIsInstance(first.line, int)
            self.assertIsInstance(first.rule, str)
            self.assertIsInstance(first.category, str)
            self.assertIsInstance(first.message, str)
            as_dict = json.loads(json.dumps(outcome.to_dict()))
            self.assertEqual(as_dict["schema_version"], SCHEMA_VERSION)
            self.assertEqual(as_dict["exit_code"], 1)
            self.assertFalse(as_dict["passed"])
            self.assertEqual(as_dict["blocking_count"], outcome.blocking_count)
            self.assertEqual(as_dict["advisory_count"], outcome.advisory_count)
            self.assertEqual(as_dict["findings"][0], first.to_dict())

    def test_warn_only_passes_with_advisory_count(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "topdown.toml").write_text(CONFIG_TOML, encoding="utf-8")
            (root / "mild.py").write_text(WARN_PY, encoding="utf-8")
            result, out, err = _run_captured(root)
            self.assertEqual(out, "")
            self.assertEqual(err, "")
            self.assertEqual(result.exit_code, 0)
            self.assertTrue(result.passed)
            self.assertEqual(result.blocking_count, 0)
            self.assertGreaterEqual(result.advisory_count, 1)
            self.assertTrue(all(item.level == "warn" for item in result.findings))

    def test_changed_bool_and_ref(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "topdown.toml").write_text(CONFIG_TOML, encoding="utf-8")
            (root / "existing_bad.py").write_text(BLOCKING_PY, encoding="utf-8")
            base_ref = _init_git_repo(root)
            (root / "new_clean.py").write_text(CLEAN_PY, encoding="utf-8")
            res_head, out_h, err_h = _run_captured(".", changed=True, cwd=root)
            self.assertEqual(out_h, "")
            self.assertEqual(err_h, "")
            self.assertEqual(res_head.changed_ref, "HEAD")
            self.assertEqual(res_head.exit_code, 0)
            self.assertTrue(res_head.passed)
            self.assertEqual(res_head.files_checked, 1)
            res_ref, out_r, err_r = _run_captured(".", changed=base_ref, cwd=root)
            self.assertEqual(out_r, "")
            self.assertEqual(err_r, "")
            self.assertEqual(res_ref.changed_ref, base_ref)
            self.assertEqual(res_ref.exit_code, 0)
            res_off, _, _ = _run_captured(".", changed=False, cwd=root)
            self.assertIsNone(res_off.changed_ref)
            self.assertEqual(res_off.exit_code, 1)

    def test_baseline_suppresses_known_findings_and_handles_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "topdown.toml").write_text(CONFIG_TOML, encoding="utf-8")
            (root / "bad.py").write_text(BLOCKING_PY, encoding="utf-8")
            baseline_file = root / "baseline.json"
            proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "topdown",
                    "check",
                    "--write-baseline",
                    str(baseline_file),
                    str(root),
                ],
                cwd=root,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            res, out, err = _run_captured(root, baseline=baseline_file)
            self.assertEqual(out, "")
            self.assertEqual(err, "")
            self.assertEqual(res.exit_code, 0)
            self.assertTrue(res.passed)
            self.assertEqual(res.findings, ())
            missing, out_m, err_m = _run_captured(root, baseline=root / "missing.json")
            self.assertEqual(out_m, "")
            self.assertEqual(err_m, "")
            self.assertEqual(missing.exit_code, 2)
            self.assertFalse(missing.passed)

    def test_config_and_cwd_and_error_paths(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = root / "custom.toml"
            cfg.write_text(CONFIG_TOML, encoding="utf-8")
            (root / "clean.py").write_text(CLEAN_PY, encoding="utf-8")
            original_cwd = Path.cwd()
            res, out, err = _run_captured("clean.py", config="custom.toml", cwd=root)
            self.assertEqual(Path.cwd(), original_cwd)
            self.assertEqual(out, "")
            self.assertEqual(err, "")
            self.assertEqual(res.exit_code, 0)
            missing_cfg, _, _ = _run_captured("clean.py", config="nope.toml", cwd=root)
            self.assertEqual(missing_cfg.exit_code, 2)
            missing_path, _, _ = _run_captured(root / "does_not_exist.py")
            self.assertEqual(missing_path.exit_code, 2)
            missing_cwd, _, _ = _run_captured("clean.py", cwd=root / "no_such_dir")
            self.assertEqual(missing_cwd.exit_code, 2)

    def test_syntax_error_returns_exit_code_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "topdown.toml").write_text(CONFIG_TOML, encoding="utf-8")
            (root / "broken.py").write_text(SYNTAX_ERROR_PY, encoding="utf-8")
            res, out, err = _run_captured(root)
            self.assertEqual(out, "")
            self.assertEqual(err, "")
            self.assertEqual(res.exit_code, 2)
            self.assertFalse(res.passed)

    def test_topdown_import_stays_lazy_without_tree_sitter(self) -> None:
        env = {**os.environ, "PYTHONPATH": str(REPO_ROOT)}
        script = (
            "import sys; "
            "sys.modules['tree_sitter'] = None; "
            "import topdown; "
            "assert 'topdown.shell.check_run' not in sys.modules; "
            "assert 'topdown.api' not in sys.modules; "
            "print(topdown.__version__)"
        )
        proc = subprocess.run(
            [sys.executable, "-c", script],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), topdown.__version__)

    def test_version_json_succeeds_without_tree_sitter(self) -> None:
        env = {**os.environ, "PYTHONPATH": str(REPO_ROOT)}
        script = (
            "import sys; "
            "sys.modules['tree_sitter'] = None; "
            "sys.argv = ['topdown', '--version', '--json']; "
            "from topdown.shell.entry import main; "
            "raise SystemExit(main())"
        )
        proc = subprocess.run(
            [sys.executable, "-c", script],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertEqual(
            payload, {"schema_version": SCHEMA_VERSION, "version": topdown.__version__}
        )


if __name__ == "__main__":
    unittest.main()
