import builtins
import io
import os
import re
import shlex
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))


class TestManagedDocsAndPrompts(unittest.TestCase):
    def test_build_and_upsert_managed_block_preserves_surrounding_prose(self) -> None:
        from topdown.shell.managed_docs import (
            END_MARKER,
            START_MARKER,
            build_agents_managed_block,
        )

        block = build_agents_managed_block(
            languages=("python", "typescript"),
            packs=("core/base.md", "languages/python.md", "languages/typescript.md"),
            verify_commands=("pytest -q", "npm test"),
            pure_dirs=("src/core",),
            shell_dirs=("src/api",),
        )
        lines = block.splitlines()
        self.assertEqual((lines[0], lines[-1]), (START_MARKER, END_MARKER))
        self.assertLessEqual(len(lines), 30)
        expected_tokens = (
            "Topdown Architecture Rules",
            "Question & complete first",
            "python, typescript",
            "core/base.md",
            "pure_dirs=src/core",
            "shell_dirs=src/api",
            "pytest -q",
            "topdown --outline <file>",
            "topdown --xray <file>",
            "topdown check --changed .",
            "topdown --receipt .",
            "topdown rules",
            "topdown doctor",
        )
        for expected in expected_tokens:
            self.assertIn(expected, block)
        for escape_token in ("topdown config", "topdown setup", "topdown uninstall"):
            self.assertNotIn(escape_token, block)

        minimal_block = build_agents_managed_block(
            languages=("python",),
            packs=("core/base.md", "languages/python.md"),
            verify_commands=(),
        )
        self.assertLessEqual(len(minimal_block.splitlines()), 30)
        self.assertNotIn("pure_dirs", minimal_block)
        self.assertNotIn("Suggested verify", minimal_block)

    def test_upsert_managed_block_preserves_surrounding_prose(self) -> None:
        from topdown.shell.managed_docs import (
            build_agents_managed_block,
            upsert_managed_agents_block,
        )

        block = build_agents_managed_block(
            languages=("python", "typescript"),
            packs=("core/base.md", "languages/python.md", "languages/typescript.md"),
            verify_commands=("pytest -q", "npm test"),
            pure_dirs=("src/core",),
            shell_dirs=("src/api",),
        )
        with tempfile.TemporaryDirectory() as tmp_dir:
            agents_path = Path(tmp_dir) / "AGENTS.md"
            self.assertEqual(
                upsert_managed_agents_block(agents_path, block, dry_run=True), "would_create"
            )
            self.assertFalse(agents_path.exists())
            self.assertEqual(upsert_managed_agents_block(agents_path, block), "created")
            self.assertEqual(agents_path.read_text("utf-8"), block + "\n")
            self.assertEqual(upsert_managed_agents_block(agents_path, block), "unchanged")

            agents_path.write_text("# Team Guide\n\nKeep commits small.\n", encoding="utf-8")
            self.assertEqual(
                upsert_managed_agents_block(agents_path, block, dry_run=True), "would_update"
            )
            self.assertEqual(
                agents_path.read_text("utf-8"), "# Team Guide\n\nKeep commits small.\n"
            )
            self.assertEqual(upsert_managed_agents_block(agents_path, block), "updated")
            self.assertEqual(
                agents_path.read_text("utf-8"),
                "# Team Guide\n\nKeep commits small.\n\n" + block + "\n",
            )

            surrounded = "# Header\n\nIntro line.\n\n" + block + "\n\n## Footer\n\nTail note.\n"
            agents_path.write_text(surrounded, encoding="utf-8")
            self.assertEqual(upsert_managed_agents_block(agents_path, block), "unchanged")
            updated_block = build_agents_managed_block(
                languages=("python", "rust"),
                packs=("core/base.md", "languages/python.md", "languages/rust.md"),
                verify_commands=("cargo test",),
            )
            self.assertEqual(
                upsert_managed_agents_block(agents_path, updated_block, dry_run=True),
                "would_update",
            )
            self.assertEqual(agents_path.read_text("utf-8"), surrounded)
            self.assertEqual(upsert_managed_agents_block(agents_path, updated_block), "updated")
            after_update = agents_path.read_text("utf-8")
            self.assertTrue(after_update.startswith("# Header\n\nIntro line.\n\n"))
            self.assertTrue(after_update.endswith("\n\n## Footer\n\nTail note.\n"))
            self.assertIn("cargo test", after_update)
            self.assertNotIn("pytest -q", after_update)
            self.assertEqual(upsert_managed_agents_block(agents_path, updated_block), "unchanged")

    def test_managed_block_cli_commands_are_runnable(self) -> None:
        from topdown.shell.managed_docs import build_agents_managed_block

        block = build_agents_managed_block(
            languages=("python",),
            packs=("core/base.md", "languages/python.md"),
            verify_commands=(),
        )
        cli_line = next(line for line in block.splitlines() if line.startswith("- **CLI:**"))
        commands = re.findall(r"`([^`]+)`", cli_line)
        self.assertGreater(len(commands), 0)
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo_dir = Path(tmp_dir)
            sample_file = repo_dir / "sample.py"
            sample_file.write_text("def greet(name: str) -> str:\n    return name\n", "utf-8")
            subprocess.run(["git", "init", "-q"], cwd=repo_dir, check=True)
            subprocess.run(
                ["git", "config", "user.email", "test@example.com"], cwd=repo_dir, check=True
            )
            subprocess.run(["git", "config", "user.name", "Test"], cwd=repo_dir, check=True)
            subprocess.run(["git", "add", "sample.py"], cwd=repo_dir, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=repo_dir, check=True)
            env = {**os.environ, "HOME": tmp_dir}
            for command in commands:
                rendered = command.replace("<file>", str(sample_file))
                parts = shlex.split(rendered)
                self.assertEqual(parts[0], "topdown", msg=command)
                proc = subprocess.run(
                    [sys.executable, "-m", "topdown", *parts[1:]],
                    cwd=repo_dir,
                    env=env,
                    capture_output=True,
                    text=True,
                )
                self.assertIn(
                    proc.returncode,
                    (0, 1),
                    msg=f"{command} exited {proc.returncode}: {proc.stderr or proc.stdout}",
                )

    def test_corrupted_or_reversed_markers_raise_value_error_without_writing(self) -> None:
        from topdown.shell.managed_docs import (
            END_MARKER,
            START_MARKER,
            build_agents_managed_block,
            remove_managed_agents_block,
            upsert_managed_agents_block,
        )

        block = build_agents_managed_block(
            languages=("python",),
            packs=("core/base.md", "languages/python.md"),
            verify_commands=(),
        )
        corrupted_payloads = [
            f"# Notes\n{START_MARKER}\norphan start\n",
            f"# Notes\n{END_MARKER}\norphan end\n",
            f"# Notes\n{END_MARKER}\nreversed\n{START_MARKER}\n",
            f"{START_MARKER}\na\n{END_MARKER}\n{START_MARKER}\nb\n{END_MARKER}\n",
        ]
        with tempfile.TemporaryDirectory() as tmp_dir:
            for idx, bad_content in enumerate(corrupted_payloads):
                self._assert_corrupted_rejected(
                    Path(tmp_dir) / f"AGENTS_{idx}.md",
                    block,
                    bad_content,
                    upsert_fn=upsert_managed_agents_block,
                    remove_fn=remove_managed_agents_block,
                )

    def _assert_corrupted_rejected(
        self, target: Path, block: str, bad_content: str, *, upsert_fn, remove_fn
    ) -> None:
        target.write_bytes(bad_content.encode("utf-8"))
        original_bytes = target.read_bytes()
        with self.assertRaises(ValueError):
            upsert_fn(target, block, dry_run=True)
        with self.assertRaises(ValueError):
            upsert_fn(target, block)
        self.assertEqual(target.read_bytes(), original_bytes)
        with self.assertRaises(ValueError):
            remove_fn(target, dry_run=True)
        with self.assertRaises(ValueError):
            remove_fn(target)
        self.assertEqual(target.read_bytes(), original_bytes)

    def test_remove_managed_agents_block_and_cursor_mdc(self) -> None:
        from topdown.shell.managed_docs import (
            build_agents_managed_block,
            build_cursor_rule_mdc,
            remove_managed_agents_block,
        )

        block = build_agents_managed_block(
            languages=("python",),
            packs=("core/base.md", "languages/python.md"),
            verify_commands=("python -m unittest",),
        )
        with tempfile.TemporaryDirectory() as tmp_dir:
            missing = Path(tmp_dir) / "MISSING.md"
            self.assertEqual(remove_managed_agents_block(missing), "missing")

            plain = Path(tmp_dir) / "PLAIN.md"
            plain.write_text("# Plain Doc\n\nNo markers here.\n", encoding="utf-8")
            self.assertEqual(remove_managed_agents_block(plain), "unchanged")
            self.assertEqual(plain.read_text(encoding="utf-8"), "# Plain Doc\n\nNo markers here.\n")

            mixed = Path(tmp_dir) / "AGENTS.md"
            mixed_text = "# Header\n\nBefore.\n\n" + block + "\n\n## Footer\n\nAfter.\n"
            mixed.write_text(mixed_text, encoding="utf-8")
            self.assertEqual(remove_managed_agents_block(mixed, dry_run=True), "would_remove")
            self.assertEqual(mixed.read_text(encoding="utf-8"), mixed_text)
            self.assertEqual(remove_managed_agents_block(mixed), "removed")
            self.assertEqual(
                mixed.read_text(encoding="utf-8"), "# Header\n\nBefore.\n\n## Footer\n\nAfter.\n"
            )

            only_block = Path(tmp_dir) / "ONLY.md"
            only_block.write_text(block + "\n", encoding="utf-8")
            self.assertEqual(remove_managed_agents_block(only_block), "removed")
            self.assertEqual(only_block.read_text(encoding="utf-8"), "")

        mdc = build_cursor_rule_mdc(("core/base.md", "languages/python.md"))
        self.assertTrue(mdc.startswith("---\n"))
        self.assertIn("alwaysApply: true", mdc)
        self.assertIn("core/base.md", mdc)
        self.assertIn("languages/python.md", mdc)
        self.assertIn("topdown rules", mdc)
        self.assertIn("--outline", mdc)
        self.assertIn("--xray", mdc)
        self.assertIn("--receipt", mdc)


class TestPrompts(unittest.TestCase):
    def test_prompts_fallback_without_questionary(self) -> None:
        sys.modules.pop("questionary", None)
        import topdown.shell.prompts as prompts

        self.assertNotIn("questionary", sys.modules)

        with (
            mock.patch.object(sys.stdin, "isatty", return_value=True),
            mock.patch.object(sys.stdout, "isatty", return_value=False),
        ):
            self.assertFalse(prompts.is_interactive_tty())
        with (
            mock.patch.object(sys.stdin, "isatty", return_value=True),
            mock.patch.object(sys.stdout, "isatty", return_value=True),
        ):
            self.assertTrue(prompts.is_interactive_tty())

        with (
            mock.patch.dict(sys.modules, {"questionary": None}),
            mock.patch.object(builtins, "input", side_effect=["", "n", "maybe", "yes"]),
            mock.patch("sys.stdout", new_callable=io.StringIO),
        ):
            self.assertTrue(prompts.ask_confirm("Continue?", default=True))
            self.assertFalse(prompts.ask_confirm("Continue?", default=True))
            self.assertTrue(prompts.ask_confirm("Continue?", default=False))

        choices = (("local", "Project local"), ("global", "User global"))
        with (
            mock.patch.dict(sys.modules, {"questionary": None}),
            mock.patch.object(builtins, "input", side_effect=["", "2", "9", "²", "1"]),
            mock.patch("sys.stdout", new_callable=io.StringIO),
        ):
            self.assertEqual(prompts.ask_select("Scope?", choices, default="local"), "local")
            self.assertEqual(prompts.ask_select("Scope?", choices, default="local"), "global")
            self.assertEqual(prompts.ask_select("Scope?", choices, default="local"), "local")

        agents = (
            ("antigravity", "Antigravity"),
            ("claude", "Claude Code"),
            ("cursor", "Cursor"),
        )
        with (
            mock.patch.dict(sys.modules, {"questionary": None}),
            mock.patch.object(builtins, "input", side_effect=["", "1,3", "bad", "²", "2"]),
            mock.patch("sys.stdout", new_callable=io.StringIO),
        ):
            self.assertEqual(
                prompts.ask_checkbox("Harnesses?", agents, defaults=("antigravity",)),
                ("antigravity",),
            )
            self.assertEqual(
                prompts.ask_checkbox("Harnesses?", agents, defaults=("antigravity",)),
                ("antigravity", "cursor"),
            )
            self.assertEqual(
                prompts.ask_checkbox("Harnesses?", agents, defaults=("antigravity",)),
                ("claude",),
            )

    def test_prompts_cancel_and_questionary(self) -> None:
        import topdown.shell.prompts as prompts

        choices = (("local", "Project local"), ("global", "User global"))
        agents = (
            ("antigravity", "Antigravity"),
            ("claude", "Claude Code"),
            ("cursor", "Cursor"),
        )
        with (
            mock.patch.dict(sys.modules, {"questionary": None}),
            mock.patch.object(builtins, "input", side_effect=KeyboardInterrupt),
            mock.patch("sys.stdout", new_callable=io.StringIO),
        ):
            self.assertIsNone(prompts.ask_confirm("Cancel?"))
        with (
            mock.patch.dict(sys.modules, {"questionary": None}),
            mock.patch.object(builtins, "input", side_effect=EOFError),
            mock.patch("sys.stdout", new_callable=io.StringIO),
        ):
            self.assertIsNone(prompts.ask_select("Cancel?", choices))
        with (
            mock.patch.dict(sys.modules, {"questionary": None}),
            mock.patch.object(builtins, "input", side_effect=EOFError),
            mock.patch("sys.stdout", new_callable=io.StringIO),
        ):
            self.assertIsNone(prompts.ask_checkbox("Cancel?", agents))

        fake_questionary = types.SimpleNamespace(
            Choice=lambda title, value, checked=False: (title, value, checked),
            confirm=lambda message, default=True: types.SimpleNamespace(ask=lambda: False),
            select=lambda message, choices, default=None: types.SimpleNamespace(
                ask=lambda: "global"
            ),
            checkbox=lambda message, choices: types.SimpleNamespace(ask=lambda: None),
        )
        with mock.patch.dict(sys.modules, {"questionary": fake_questionary}):
            self.assertFalse(prompts.ask_confirm("Use questionary?", default=True))
            self.assertEqual(prompts.ask_select("Scope?", choices, default="local"), "global")
            self.assertIsNone(prompts.ask_checkbox("Harnesses?", agents, defaults=("antigravity",)))


class TestRulingsInManagedBlock(unittest.TestCase):
    def test_block_lists_seven_rulings_and_default_order(self) -> None:
        from topdown.shell.managed_docs import TASTE_RULINGS, build_agents_managed_block

        block = build_agents_managed_block(
            languages=("swift",), packs=("core/base.md",), verify_commands=()
        )
        lines = block.splitlines()
        self.assertEqual(len(TASTE_RULINGS), 7)
        for ruling in TASTE_RULINGS:
            self.assertIn(ruling, lines)
        self.assertIn("this project: callers-first", block)
        self.assertLessEqual(len(lines), 30)

    def test_callees_first_flips_the_line(self) -> None:
        from topdown.shell.managed_docs import build_agents_managed_block

        block = build_agents_managed_block(
            languages=("swift",),
            packs=("core/base.md",),
            verify_commands=(),
            order="callees-first",
        )
        self.assertIn("this project: callees-first", block)
        self.assertIn("orchestrator at the bottom", block)
        self.assertNotIn("callers-first", block)

    def test_unknown_order_raises_key_error(self) -> None:
        from topdown.shell.managed_docs import build_agents_managed_block

        with self.assertRaises(KeyError):
            build_agents_managed_block(
                languages=("swift",), packs=("core/base.md",), verify_commands=(), order="sideways"
            )

    def test_no_stale_numbers(self) -> None:
        from topdown.shell.managed_docs import build_agents_managed_block, build_cursor_rule_mdc

        block = build_agents_managed_block(
            languages=("swift",), packs=("core/base.md",), verify_commands=()
        )
        mdc = build_cursor_rule_mdc(("core/base.md",))
        for text in (block, mdc):
            self.assertNotIn("max nesting 2", text)
            self.assertNotIn("<= 80 lines/fn", text)
            self.assertIn("warn 3, block 4", text)
            self.assertIn("60 code lines target, 80 cap", text)

    def test_no_opt_out_advice(self) -> None:
        from topdown.shell.managed_docs import build_agents_managed_block, build_cursor_rule_mdc

        block = build_agents_managed_block(
            languages=("swift",), packs=("core/base.md",), verify_commands=()
        )
        skill_text = (ROOT_DIR / "skills" / "topdown" / "SKILL.md").read_text(encoding="utf-8")
        texts = {
            "managed block": block,
            "cursor rule": build_cursor_rule_mdc(("core/base.md",)),
            "SKILL.md": skill_text,
        }
        for name, text in texts.items():
            for phrase in ("topdown-ignore(", "disable the rule", "config disable", "waive"):
                self.assertNotIn(phrase, text, f"{name} must not contain {phrase!r}")

    def test_cursor_rule_states_rulings_and_order_pointer(self) -> None:
        from topdown.shell.managed_docs import TASTE_RULINGS, build_cursor_rule_mdc

        mdc_lines = build_cursor_rule_mdc(("core/base.md",)).splitlines()
        for ruling in TASTE_RULINGS:
            self.assertIn(ruling, mdc_lines)
        self.assertIn("`order`", "\n".join(mdc_lines))
        self.assertIn("topdown.toml", "\n".join(mdc_lines))

    def test_skill_lists_rulings_and_order_key(self) -> None:
        skill_text = (ROOT_DIR / "skills" / "topdown" / "SKILL.md").read_text(encoding="utf-8")
        for key in (
            "guard-clause",
            "single-char",
            "nested-ternary",
            "recursion",
            "complex-comprehension",
            "single-use-tiny",
            "vague-name",
        ):
            self.assertIn(key, skill_text)
        self.assertIn("`order`", skill_text)
        self.assertNotIn("config disable", skill_text)
        order_lines = [line for line in skill_text.splitlines() if "Order direction" in line]
        self.assertEqual(len(order_lines), 1)
        self.assertFalse(order_lines[0].startswith(" "), "order is a block rule, not a warn bullet")


if __name__ == "__main__":
    unittest.main()
