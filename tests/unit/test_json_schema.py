"""Contract tests for `schema_version` across Topdown `--json` CLI outputs."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import topdown
from topdown.core.report.schema import SCHEMA_VERSION, version_json_payload
from topdown.shell.cli import main_entry

REPO_ROOT = Path(__file__).resolve().parents[2]
SAMPLE_PY = "# [entry] Add\ndef add(left: int, right: int) -> int:\n    return left + right\n"


def _run_cli(args: list[str], *, cwd: Path, **extra_env: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "topdown", *args],
        cwd=cwd,
        env=_env(**extra_env),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


def _run_entry_blocked(module_name: str, argv: list[str]) -> subprocess.CompletedProcess[str]:
    script = (
        "import sys; "
        f"sys.modules[{module_name!r}] = None; "
        f"sys.argv = ['topdown', *{argv!r}]; "
        "from topdown.shell.entry import main; "
        "raise SystemExit(main())"
    )
    return subprocess.run(
        [sys.executable, "-c", script],
        env=_env(),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


def _env(**extra: str) -> dict[str, str]:
    existing = os.environ.get("PYTHONPATH", "")
    pythonpath = f"{REPO_ROOT}{os.pathsep}{existing}" if existing else str(REPO_ROOT)
    return {**os.environ, "PYTHONPATH": pythonpath, **extra}


class VersionJsonTests(unittest.TestCase):
    def test_version_payload_helper(self) -> None:
        self.assertEqual(
            version_json_payload("1.2.3"),
            {"schema_version": SCHEMA_VERSION, "version": "1.2.3"},
        )

    def test_version_json_both_flag_orders_without_tree_sitter(self) -> None:
        for argv in (["--version", "--json"], ["--json", "--version"]):
            with self.subTest(argv=argv):
                proc = _run_entry_blocked("tree_sitter", argv)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(
                    json.loads(proc.stdout),
                    {"schema_version": SCHEMA_VERSION, "version": topdown.__version__},
                )
                self.assertNotIn("Traceback", proc.stderr)

    def test_version_json_succeeds_with_broken_topdown_toml(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "topdown.toml").write_text("not valid = [toml", encoding="utf-8")
            proc = _run_cli(["--version", "--json"], cwd=Path(tmp))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(
            json.loads(proc.stdout),
            {"schema_version": SCHEMA_VERSION, "version": topdown.__version__},
        )

    def test_version_json_via_typer_main_entry(self) -> None:
        for argv in (["--version", "--json"], ["--json", "--version"]):
            self._assert_typer_version_json(argv)

    def _assert_typer_version_json(self, argv: list[str]) -> None:
        import io
        from contextlib import redirect_stdout

        with self.subTest(argv=argv):
            buffer = io.StringIO()
            with redirect_stdout(buffer):
                code = main_entry(argv)
            self.assertEqual(code, 0)
            self.assertEqual(
                json.loads(buffer.getvalue()),
                {"schema_version": SCHEMA_VERSION, "version": topdown.__version__},
            )


class JsonSchemaVersionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        src = self.root / "src"
        src.mkdir()
        (src / "sample.py").write_text(SAMPLE_PY, encoding="utf-8")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _assert_schema_version(self, args: list[str], *, allow_codes: set[int] = {0}) -> dict:
        proc = _run_cli(args, cwd=self.root, HOME=str(self.root))
        self.assertIn(proc.returncode, allow_codes, f"args={args} stderr={proc.stderr}")
        payload = json.loads(proc.stdout)
        self.assertIsInstance(payload, dict, f"args={args} emitted {type(payload).__name__}")
        self.assertEqual(payload.get("schema_version"), SCHEMA_VERSION, f"args={args}")
        return payload

    def test_check_and_inspection_modes_emit_schema_version(self) -> None:
        self._assert_schema_version(["check", "--json", "src"])
        outline = self._assert_schema_version(["check", "--outline", "--json", "src"])
        self.assertEqual(outline["files"][0]["path"], "src/sample.py")
        xray = self._assert_schema_version(["check", "--xray", "--json", "src"])
        self.assertEqual(xray["files"][0]["path"], "src/sample.py")
        receipt = self._assert_schema_version(["check", "--receipt", "--json", "src"])
        self.assertEqual(receipt["version"], 1)
        plan = self._assert_schema_version(["check", "--refactor-plan", "--json", "src"])
        self.assertIn("queue", plan)

    def test_subcommands_emit_schema_version(self) -> None:
        doctor = self._assert_schema_version(["doctor", "--json"], allow_codes={0, 2})
        self.assertIn("checks", doctor)
        cfg = self._assert_schema_version(["config", "show", "--json"])
        self.assertIn("rules", cfg)
        cfg_path = self._assert_schema_version(["config", "show", "--json", "src/sample.py"])
        self.assertIn("governing", cfg_path)
        report = self._assert_schema_version(["report", "--json", "src"])
        self.assertIn("rules", report)
        rules = self._assert_schema_version(["rules", "--table", "--json"])
        self.assertIn("rules", rules)
        self.assertGreater(len(rules["rules"]), 0)
        init_manifest = self._assert_schema_version(["init", "--dry-run", "--json", "."])
        self.assertIn("topdown_toml_status", init_manifest)
        setup_manifest = self._assert_schema_version(
            [
                "setup",
                ".",
                "--scope",
                "local",
                "--agent",
                "antigravity",
                "--home",
                str(self.root),
                "--dry-run",
                "--json",
            ]
        )
        self.assertIn("actions", setup_manifest)

    def test_audit_json_emits_schema_version(self) -> None:
        env = _env(
            GIT_AUTHOR_NAME="Test",
            GIT_AUTHOR_EMAIL="test@example.com",
            GIT_COMMITTER_NAME="Test",
            GIT_COMMITTER_EMAIL="test@example.com",
        )
        for cmd in (["git", "init"], ["git", "add", "."], ["git", "commit", "-m", "init"]):
            subprocess.run(cmd, cwd=self.root, env=env, check=True, capture_output=True)
        audit = self._assert_schema_version(["audit", "--since", "HEAD", "--json", "."])
        self.assertEqual(audit["exit_code"], 0)


if __name__ == "__main__":
    unittest.main()
