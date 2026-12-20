import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))


def run_cli_hook_subprocess(
    payload_text: str,
    *,
    args: list[str] | None = None,
    env: dict[str, str] | None = None,
    cwd: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    merged_env = dict(os.environ if env is None else env)
    for forcing in (
        "GITHUB_ACTIONS",
        "FORCE_COLOR",
        "PY_COLORS",
    ):  # typer forces rich color under CI
        merged_env.pop(forcing, None)
    merged_env["NO_COLOR"] = "1"
    existing_pp = merged_env.get("PYTHONPATH", "")
    merged_env["PYTHONPATH"] = (
        f"{ROOT_DIR}{os.pathsep}{existing_pp}" if existing_pp else str(ROOT_DIR)
    )
    cmd = [sys.executable, "-m", "topdown", "hook", *(args or [])]
    return subprocess.run(
        cmd,
        input=payload_text,
        cwd=str(cwd) if cwd is not None else None,
        env=merged_env,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
    )


class TestHookCmd(unittest.TestCase):
    def test_hook_silently_skips_without_topdown_toml_even_under_lock(self) -> None:
        locked_env = {**os.environ, "TOPDOWN_LOCK_CONFIGS": "1"}
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            bad_py = root / "bad.py"
            bad_py.write_text(
                "def leaf_step(value: int) -> int:\n    return value + 1\n\n"
                "def orchestrate(value: int) -> int:\n    return leaf_step(value)\n",
                encoding="utf-8",
            )
            agents_md = root / "AGENTS.md"
            agents_md.write_text("# Agent rules\n", encoding="utf-8")

            for target in (bad_py, agents_md):
                payload = json.dumps(
                    {
                        "hookEventName": "PostToolUse",
                        "toolCall": {"name": "edit_file", "args": {"Path": str(target)}},
                    }
                )
                proc = run_cli_hook_subprocess(payload, env=locked_env, cwd=root)
                self.assertEqual(
                    proc.returncode, 0, msg=f"Unexpected failure for {target}: {proc.stderr}"
                )
                self.assertEqual(proc.stdout, "{}\n")
                self.assertEqual(proc.stderr, "")

    def test_hook_always_flag_checks_without_topdown_toml_and_blocks_lock(self) -> None:
        locked_env = {**os.environ, "TOPDOWN_LOCK_CONFIGS": "1"}
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            bad_py = root / "bad.py"
            bad_py.write_text(
                "def leaf_step(value: int) -> int:\n    return value + 1\n\n"
                "def orchestrate(value: int) -> int:\n    return leaf_step(value)\n",
                encoding="utf-8",
            )
            agents_md = root / "AGENTS.md"
            agents_md.write_text("# Agent rules\n", encoding="utf-8")

            py_proc = run_cli_hook_subprocess(
                json.dumps({"tool_input": {"file_path": str(bad_py)}}),
                args=["--always"],
                env=locked_env,
                cwd=root,
            )
            self.assertEqual(py_proc.returncode, 2)
            self.assertIn("CANON-", py_proc.stderr)

            lock_proc = run_cli_hook_subprocess(
                json.dumps({"tool_input": {"file_path": str(agents_md)}}),
                args=["--always"],
                env=locked_env,
                cwd=root,
            )
            self.assertEqual(lock_proc.returncode, 2)
            self.assertIn("TOPDOWN_LOCK_CONFIGS=1", lock_proc.stderr)

        for bad_args in (["--unknown"], ["extra.py"]):
            usage_proc = run_cli_hook_subprocess("", args=bad_args)
            self.assertEqual(usage_proc.returncode, 2, msg=str(bad_args))
            self.assertIn("Usage: topdown hook", usage_proc.stderr)

    def test_session_start_prints_digest_only_where_a_topdown_toml_governs_the_cwd(self) -> None:
        digest = (ROOT_DIR / "core" / "digest.md").read_text(encoding="utf-8").rstrip("\n")
        session_args = ["--event", "session-start"]
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir) / "repo"
            nested = root / "pkg"
            nested.mkdir(parents=True)
            payload = json.dumps({"hook_event_name": "SessionStart", "cwd": str(nested)})

            bare = run_cli_hook_subprocess(payload, args=session_args, cwd=nested)
            self.assertEqual((bare.returncode, bare.stdout, bare.stderr), (0, "", ""))

            (root / "topdown.toml").write_text("# Topdown config\n", encoding="utf-8")
            governed = run_cli_hook_subprocess(payload, args=session_args, cwd=nested)
            self.assertEqual(governed.returncode, 0, msg=governed.stderr)
            self.assertEqual(governed.stdout.rstrip("\n"), digest)

            # The payload's cwd decides, not the process cwd (which sits under the config).
            elsewhere = json.dumps({"hook_event_name": "SessionStart", "cwd": tmp_dir})
            unrelated = run_cli_hook_subprocess(elsewhere, args=session_args, cwd=root)
            self.assertEqual((unrelated.returncode, unrelated.stdout), (0, ""))

            (root / "topdown.toml").unlink()
            forced = run_cli_hook_subprocess(payload, args=[*session_args, "--always"], cwd=nested)
            self.assertEqual(forced.returncode, 0, msg=forced.stderr)
            self.assertEqual(forced.stdout.rstrip("\n"), digest)

    def test_hook_enforces_languages_boundaries_excludes_and_caps_with_topdown_toml(self) -> None:
        from topdown.shell.hook import is_locked_config_path, run_hook_payload

        lock_root = ROOT_DIR
        for locked_name in (
            "topdown.toml",
            "Topdown.toml",
            "AGENTS.md",
            "agents.md",
            "CLAUDE.md",
            "claude.md",
            ".cursor/rules/topdown.mdc",
            ".Cursor/Rules/Topdown.mdc",
            "core/base.md",
            "Core/base.md",
        ):
            self.assertTrue(is_locked_config_path(lock_root / locked_name, lock_root), locked_name)
        self.assertFalse(is_locked_config_path(lock_root / "README.md", lock_root))

        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            (root / "topdown.toml").write_text(
                'exclude_dirs = ["ignored_dir"]\n[boundaries]\npure_dirs = ["pure_core"]\n',
                encoding="utf-8",
            )

            clean_py = root / "clean.py"
            clean_py.write_text(
                "# [L0]\n"
                "def run_app(value: int) -> int:\n"
                "    return add_one(value) * 2\n\n"
                "def add_one(value: int) -> int:\n"
                "    return value + 1\n",
                encoding="utf-8",
            )
            clean_proc = run_cli_hook_subprocess(
                json.dumps(
                    {"hookEventName": "PostToolUse", "tool_input": {"file_path": str(clean_py)}}
                ),
                cwd=root,
            )
            self.assertEqual(clean_proc.returncode, 0, msg=clean_proc.stderr)
            self.assertEqual(clean_proc.stdout, "{}\n")

            bad_py = root / "bad.py"
            bad_py.write_text(
                "def leaf_step(value: int) -> int:\n    return value + 1\n\n"
                "def orchestrate(value: int) -> int:\n    return leaf_step(value)\n",
                encoding="utf-8",
            )
            bad_ts = root / "bad.ts"
            bad_ts.write_text(
                "function leafStep(value: number): number {\n  return value + 1;\n}\n"
                "export function orchestrate(value: number): number {\n"
                "  return leafStep(value);\n}\n",
                encoding="utf-8",
            )
            bad_svelte = root / "Bad.svelte"
            bad_svelte.write_text(
                '<script lang="ts">\n'
                "  function leafStep(value: number): number {\n    return value + 1;\n  }\n"
                "  export function orchestrate(value: number): number {\n"
                "    return leafStep(value);\n  }\n"
                "</script>\n",
                encoding="utf-8",
            )
            bad_rust = root / "bad.rs"
            bad_rust.write_text(
                "fn leaf_step(value: i64) -> i64 {\n    value + 1\n}\n"
                "pub fn orchestrate(value: i64) -> i64 {\n    leaf_step(value)\n}\n",
                encoding="utf-8",
            )
            for bad_file in (bad_py, bad_ts, bad_svelte, bad_rust):
                proc = run_cli_hook_subprocess(
                    json.dumps({"tool_input": {"file_path": str(bad_file)}}),
                    cwd=root,
                )
                self.assertEqual(proc.returncode, 2, msg=f"Expected violations for {bad_file}")
                self.assertIn("Topdown violations in", proc.stderr)
                self.assertIn("CANON-01", proc.stderr)
                self.assertIn("\nModule outline:\n", proc.stderr)

            excluded_dir = root / "ignored_dir"
            excluded_dir.mkdir()
            excluded_py = excluded_dir / "bad.py"
            excluded_py.write_text(bad_py.read_text(encoding="utf-8"), encoding="utf-8")
            excluded_proc = run_cli_hook_subprocess(
                json.dumps({"tool_input": {"file_path": str(excluded_py)}}),
                cwd=root,
            )
            self.assertEqual(excluded_proc.returncode, 0, msg=excluded_proc.stderr)

            pure_dir = root / "pure_core"
            pure_dir.mkdir()
            pure_py = pure_dir / "logic.py"
            pure_py.write_text(
                "import requests\n\ndef fetch_data(url: str) -> str:\n    return url\n",
                encoding="utf-8",
            )
            pure_proc = run_cli_hook_subprocess(
                json.dumps({"tool_input": {"file_path": str(pure_py)}}),
                cwd=root,
            )
            self.assertEqual(pure_proc.returncode, 2)
            self.assertIn("CANON-02", pure_proc.stderr)

            # Verify the violation cap (header stays short) and that a long outline is attached
            header_funcs = [
                "def helper_leaf(value: int) -> int:\n    return value + 1\n",
                "def orchestrate(value: int) -> int:\n    return helper_leaf(value)\n",
            ]
            extra_funcs = [
                f"def worker_fn_{idx:02d}(value: int) -> int:\n"
                "    if value > 0:\n"
                "        if value > 1:\n"
                "            if value > 2:\n"
                "                if value > 3:\n"
                f"                    return value + {idx + 2}\n"
                "    return value\n"
                for idx in range(15)
            ]
            many_py = root / "many.py"
            many_py.write_text("\n".join(header_funcs + extra_funcs), encoding="utf-8")
            many_proc = run_cli_hook_subprocess(
                json.dumps({"tool_input": {"file_path": str(many_py)}}),
                cwd=root,
            )
            self.assertEqual(many_proc.returncode, 2)
            self.assertIn("\nModule outline:\n", many_proc.stderr)
            before_outline = many_proc.stderr.split("\nModule outline:\n", 1)[0]
            before_lines = before_outline.splitlines()
            self.assertLessEqual(len(before_lines), 17)
            self.assertTrue(any("more of the same" in line for line in before_lines))

            # Verify all locked paths are blocked when TOPDOWN_LOCK_CONFIGS=1 and topdown.toml
            # exists
            locked_env = {**os.environ, "TOPDOWN_LOCK_CONFIGS": "1"}
            claude_md = root / "CLAUDE.md"
            claude_md.write_text("# Claude\n", encoding="utf-8")
            cursor_rule = root / ".cursor" / "rules" / "topdown.mdc"
            cursor_rule.parent.mkdir(parents=True)
            cursor_rule.write_text("# Cursor rule\n", encoding="utf-8")
            core_md = root / "core" / "base.md"
            core_md.parent.mkdir(parents=True)
            core_md.write_text("# Core\n", encoding="utf-8")
            agents_md = root / "AGENTS.md"
            agents_md.write_text("# Agents\n", encoding="utf-8")
            for locked_file in (root / "topdown.toml", agents_md, claude_md, cursor_rule, core_md):
                payload = json.dumps({"tool_input": {"file_path": str(locked_file)}})
                fake_stderr = io.StringIO()
                with (
                    mock.patch.dict(os.environ, locked_env, clear=True),
                    mock.patch.object(sys, "stderr", fake_stderr),
                ):
                    code = run_hook_payload(payload)
                self.assertEqual(code, 2, msg=f"Expected lock block for {locked_file}")
                self.assertIn("TOPDOWN_LOCK_CONFIGS=1", fake_stderr.getvalue())

    def test_hook_graceful_on_malformed_svelte_json_or_missing_tree_sitter(self) -> None:
        from topdown.shell.hook import run_hook_payload

        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            (root / "topdown.toml").write_text("[boundaries]\npure_dirs = []\n", encoding="utf-8")

            bad_json_proc = run_cli_hook_subprocess("{not-json", cwd=root)
            self.assertEqual(bad_json_proc.returncode, 0)

            missing_file = root / "missing.py"
            missing_proc = run_cli_hook_subprocess(
                json.dumps(
                    {"hookEventName": "PostToolUse", "tool_input": {"file_path": str(missing_file)}}
                ),
                cwd=root,
            )
            self.assertEqual(missing_proc.returncode, 0)
            self.assertEqual(missing_proc.stdout, "{}\n")

            dts_file = root / "types.d.ts"
            dts_file.write_text("export declare const x: number;\n", encoding="utf-8")
            dts_proc = run_cli_hook_subprocess(
                json.dumps({"tool_input": {"file_path": str(dts_file)}}),
                cwd=root,
            )
            self.assertEqual(dts_proc.returncode, 0)

            readme = root / "README.md"
            readme.write_text("# Docs\n", encoding="utf-8")
            md_proc = run_cli_hook_subprocess(
                json.dumps({"tool_input": {"file_path": str(readme)}}),
                cwd=root,
            )
            self.assertEqual(md_proc.returncode, 0)

            malformed_svelte = root / "Malformed.svelte"
            malformed_svelte.write_text('<script lang="ts">\nconst broken = 1;\n', encoding="utf-8")
            svelte_proc = run_cli_hook_subprocess(
                json.dumps(
                    {
                        "hookEventName": "PostToolUse",
                        "tool_input": {"file_path": str(malformed_svelte)},
                    }
                ),
                cwd=root,
            )
            self.assertEqual(svelte_proc.returncode, 0)
            context = json.loads(svelte_proc.stdout)["hookSpecificOutput"]["additionalContext"]
            self.assertIn("could not check", context)
            self.assertIn("could not check", svelte_proc.stderr)

            sample_py = root / "sample.py"
            sample_py.write_text("# [L0]\ndef ok() -> int:\n    return 1\n", encoding="utf-8")

            # Simulate a missing parser stack (ImportError while building the IR)
            payload = json.dumps(
                {"hookEventName": "PostToolUse", "tool_input": {"file_path": str(sample_py)}}
            )
            fake_stdout = io.StringIO()
            fake_stderr = io.StringIO()
            with (
                mock.patch(
                    "topdown.shell.hook_report.build_parsed_file",
                    side_effect=ImportError("tree_sitter_language_pack"),
                ),
                mock.patch.object(sys, "stdout", fake_stdout),
                mock.patch.object(sys, "stderr", fake_stderr),
                contextlib.chdir(root),
            ):
                import_err_code = run_hook_payload(payload)
            self.assertEqual(import_err_code, 0)
            context = json.loads(fake_stdout.getvalue())["hookSpecificOutput"]["additionalContext"]
            self.assertIn("could not check", context)
            self.assertIn("could not check", fake_stderr.getvalue())

            # Broken topdown.toml
            (root / "topdown.toml").write_text("not = [valid toml\n", encoding="utf-8")
            broken_toml_proc = run_cli_hook_subprocess(
                json.dumps(
                    {"hookEventName": "PostToolUse", "tool_input": {"file_path": str(sample_py)}}
                ),
                cwd=root,
            )
            self.assertEqual(broken_toml_proc.returncode, 0)
            context = json.loads(broken_toml_proc.stdout)["hookSpecificOutput"]["additionalContext"]
            self.assertIn("could not check", context)
            self.assertIn("could not check", broken_toml_proc.stderr)

    def test_hook_enforces_exhaustive_dirs_with_shell_dirs_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            (root / "topdown.toml").write_text(
                '[boundaries]\nexhaustive_dirs = true\nshell_dirs = ["app"]\n',
                encoding="utf-8",
            )
            unmapped_dir = root / "misc"
            unmapped_dir.mkdir()
            unmapped_py = unmapped_dir / "helper.py"
            unmapped_py.write_text(
                "# [L3]\ndef add_one(value: int) -> int:\n    return value + 1\n", encoding="utf-8"
            )

            proc = run_cli_hook_subprocess(
                json.dumps({"tool_input": {"file_path": str(unmapped_py)}}),
                cwd=root,
            )
            self.assertEqual(proc.returncode, 2, msg=proc.stderr + proc.stdout)
            self.assertIn("CANON-02/unmapped-dir", proc.stderr)

    def test_hook_swift_violation_and_non_structural_findings_skip_outline(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            (root / "topdown.toml").write_text("[boundaries]\npure_dirs = []\n", encoding="utf-8")
            bad_swift = root / "sample.swift"
            bad_swift.write_text(
                "func applyFee(amountCents: Int) -> Int { return amountCents - 50 }\n\n"
                "func orchestrate(amountCents: Int) -> Int "
                "{ return applyFee(amountCents: amountCents) }\n",
                encoding="utf-8",
            )
            swift_proc = run_cli_hook_subprocess(
                json.dumps({"tool_input": {"file_path": str(bad_swift)}}), cwd=root
            )
            self.assertEqual(swift_proc.returncode, 2, msg=swift_proc.stderr)
            self.assertIn("CANON-01", swift_proc.stderr)

            canon03_only = root / "canon03_only.py"
            canon03_only.write_text(
                "def many_args(first: int, second: int, third: int, fourth: int, fifth: int) "
                "-> int:\n"
                "    return first + second + third + fourth + fifth\n",
                encoding="utf-8",
            )
            py_proc = run_cli_hook_subprocess(
                json.dumps({"tool_input": {"file_path": str(canon03_only)}}), cwd=root
            )
            self.assertEqual(py_proc.returncode, 2, msg=py_proc.stderr)
            self.assertIn("CANON-03", py_proc.stderr)
            self.assertNotIn("\nModule outline:\n", py_proc.stderr)

    def test_hook_config_lock_is_disabled_by_default(self) -> None:
        clean_env = dict(os.environ)
        clean_env.pop("TOPDOWN_LOCK_CONFIGS", None)
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            toml_file = root / "topdown.toml"
            toml_file.write_text("[boundaries]\npure_dirs = []\n", encoding="utf-8")
            zone_file = root / "zones" / "prototype.md"
            zone_file.parent.mkdir(parents=True)
            zone_file.write_text("# Prototype\n", encoding="utf-8")
            for target_file in (toml_file, zone_file, ROOT_DIR / "zones" / "prototype.md"):
                proc = run_cli_hook_subprocess(
                    json.dumps({"tool_input": {"file_path": str(target_file)}}),
                    env=clean_env,
                    cwd=root,
                )
                self.assertEqual(proc.returncode, 0, msg=proc.stderr)

    def test_hook_antigravity_post_tool_use_payload_clean_and_violating(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        scratch_root = Path(scratch.name)

        clean_source = (ROOT_DIR / "examples" / "fixtures" / "python_after.py").read_text("utf-8")
        clean_py = scratch_root / "python_after.py"
        clean_py.write_text(clean_source, encoding="utf-8")
        clean_proc = run_cli_hook_subprocess(
            json.dumps(
                {
                    "hookEventName": "PostToolUse",
                    "toolCall": {"name": "edit_file", "args": {"Path": str(clean_py)}},
                }
            ),
            args=["--always"],
            cwd=scratch_root,
        )
        self.assertEqual(clean_proc.returncode, 0, msg=clean_proc.stderr)
        self.assertEqual(clean_proc.stdout.strip(), "{}")

        bad_source = (ROOT_DIR / "examples" / "fixtures" / "python_before.py").read_text("utf-8")
        bad_py = scratch_root / "python_before.py"
        bad_py.write_text(bad_source, encoding="utf-8")
        bad_proc = run_cli_hook_subprocess(
            json.dumps(
                {
                    "hookEventName": "PostToolUse",
                    "toolCall": {"name": "write_file", "args": {"TargetFile": str(bad_py)}},
                }
            ),
            args=["--always"],
            cwd=scratch_root,
        )
        self.assertEqual(bad_proc.returncode, 2)
        self.assertIn("CANON-", bad_proc.stderr)


if __name__ == "__main__":
    unittest.main()
