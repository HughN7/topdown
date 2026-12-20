"""Unit tests for the thin shell commands: config, init, setup, hook, doctor, and helpers."""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import types
import unittest
from collections.abc import Callable, Iterator
from pathlib import Path
from unittest import mock

import tree_sitter_python
from tree_sitter import Language

from topdown.core.config import load_config_from_toml
from topdown.core.ir import parser_loader
from topdown.core.models import ParsedFile, RuleOutcome, RuleSpec, Violation
from topdown.core.rules.registry import FileRule
from topdown.shell import (
    assets,
    config_cmd,
    doctor,
    hook,
    init_cmd,
    init_propose,
    managed_docs,
    prompts,
    setup_cmd,
    verify_discovery,
)
from topdown.shell.cli import main_entry
from topdown.shell.harness_configs import SUPPORTED_AGENTS, topdown_path_warning
from topdown.shell.init_cmd import InitOptions, run_init
from topdown.shell.setup_cmd import SetupOptions, run_setup, run_uninstall
from topdown.shell.setup_prompts import SKILLS_PROMPT

BAD_PY = "def leaf(v: int) -> int:\n    return v\n"
REPO_ROOT = Path(__file__).resolve().parents[2]


def call(func: Callable[..., int], *args: object, **kwargs: object) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = func(*args, **kwargs)
    return code, out.getvalue(), err.getvalue()


@contextlib.contextmanager
def temp_repo() -> Iterator[Path]:
    with tempfile.TemporaryDirectory() as tmp, contextlib.chdir(tmp):
        yield Path(tmp).resolve()


def stub_rule(rule: str, count: int = 1, *, category: str = "") -> FileRule:
    return FileRule(
        RuleSpec(rule),
        lambda parsed, config: _run_stub_check(
            parsed, config, rule=rule, count=count, category=category
        ),
    )


def _run_stub_check(
    parsed: ParsedFile, _config: object, *, rule: str, count: int, category: str
) -> RuleOutcome:
    found = tuple(
        Violation(parsed.rel_posix_path, idx + 1, rule, f"stub finding {idx}", category=category)
        for idx in range(count)
    )
    return RuleOutcome(found, frozenset())


def payload_for(path: Path, *, event: bool = False) -> str:
    body: dict[str, object] = {"tool_input": {"file_path": str(path)}}
    if event:
        body["hookEventName"] = "PostToolUse"
    return json.dumps(body)


class ConfigCmdTests(unittest.TestCase):
    def test_unknown_rule_ids_exit_2_without_writing(self) -> None:
        with temp_repo() as root:
            for action in ("enable", "disable", "reset"):
                code, _, err = call(config_cmd.run_config, action, "CANON-99")
                self.assertEqual(code, 2, action)
                self.assertIn("Unknown rule or category", err)
            code, _, _ = call(config_cmd.run_config, "disable", "CANON-05/typo")
            self.assertEqual(code, 2)
            code, _, err = call(config_cmd.run_config, "set", "bogus_key", "1")
            self.assertEqual(code, 2)
            self.assertFalse((root / "topdown.toml").exists())

    def test_disable_enable_set_reset_roundtrip(self) -> None:
        with temp_repo() as root:
            self.assertEqual(call(config_cmd.run_config, "disable", "CANON-05")[0], 0)
            self.assertEqual(call(config_cmd.run_config, "disable", "LLM-03/vague-name")[0], 0)
            self.assertEqual(call(config_cmd.run_config, "set", "max_function_lines", "100")[0], 0)
            cfg, err = load_config_from_toml((root / "topdown.toml").read_text("utf-8"), "")
            self.assertIsNone(err)
            self.assertFalse(cfg.rules.overrides["CANON-05"])
            self.assertEqual(cfg.thresholds.max_function_lines, 100)
            call(config_cmd.run_config, "enable", "CANON-05")
            call(config_cmd.run_config, "reset", "LLM-03/vague-name")
            cfg, _ = load_config_from_toml((root / "topdown.toml").read_text("utf-8"), "")
            self.assertEqual(cfg.rules.overrides, {"CANON-05": True})

    def test_set_requires_value_and_show_json_reports_effective_config(self) -> None:
        with temp_repo() as root:
            self.assertEqual(call(config_cmd.run_config, "set", "max_complexity")[0], 2)
            self.assertEqual(call(config_cmd.run_config, "frobnicate")[0], 2)
            (root / "topdown.toml").write_text('[rules]\n"LLM-03" = false\n', "utf-8")
            code, out, _ = call(config_cmd.run_config, "show", as_json=True)
            self.assertEqual(code, 0)
            payload = json.loads(out)
            self.assertEqual(payload["rules"], {"LLM-03": False})
            self.assertEqual(payload["thresholds"]["max_nesting_depth"], 2)
            code, text, _ = call(config_cmd.run_config, "show")
            self.assertIn("[thresholds]", text)

    def test_show_reports_invalid_toml_as_exit_2(self) -> None:
        with temp_repo() as root:
            (root / "topdown.toml").write_text("not = [valid\n", "utf-8")
            code, _, err = call(config_cmd.run_config, "show")
            self.assertEqual(code, 2)
            self.assertIn("Invalid topdown.toml", err)


class HookTests(unittest.TestCase):
    def test_lock_is_anchored_to_repo_root(self) -> None:
        with temp_repo() as root:
            locked = (
                "topdown.toml",
                "sub/topdown.toml",
                "AGENTS.md",
                "claude.md",
                ".Cursor/Rules/Topdown.mdc",
                "core/base.md",
                "Languages/python.md",
                "zones/frontend-ui.md",
            )
            free = ("docs/core/overview.md", "docs/AGENTS.md", "README.md", "core/impl.py")
            for rel in locked:
                self.assertTrue(hook.is_locked_config_path(root / rel, root), rel)
            for rel in free:
                self.assertFalse(hook.is_locked_config_path(root / rel, root), rel)
            outside = root.parent / "elsewhere" / "AGENTS.md"
            self.assertFalse(hook.is_locked_config_path(outside, root))

    def test_lock_env_blocks_locked_files_but_not_docs_core(self) -> None:
        with temp_repo() as root, mock.patch.dict(os.environ, {"TOPDOWN_LOCK_CONFIGS": "1"}):
            (root / "topdown.toml").write_text("", "utf-8")
            (root / "docs" / "core").mkdir(parents=True)
            overview = root / "docs" / "core" / "overview.md"
            overview.write_text("# docs\n", "utf-8")
            agents = root / "AGENTS.md"
            agents.write_text("# agents\n", "utf-8")
            code, _, err = call(hook.run_hook_payload, payload_for(agents))
            self.assertEqual(code, 2)
            self.assertIn("TOPDOWN_LOCK_CONFIGS=1", err)
            self.assertEqual(call(hook.run_hook_payload, payload_for(overview))[0], 0)

    def test_silent_without_config_unless_always(self) -> None:
        with temp_repo() as root:
            bad = root / "bad.py"
            bad.write_text(BAD_PY, "utf-8")
            rules = {"file_rules": (stub_rule("CANON-01"),), "block_rules": ()}
            code, out, err = call(hook.run_hook_payload, payload_for(bad, event=True), **rules)
            self.assertEqual((code, out, err), (0, "{}\n", ""))
            code, _, err = call(hook.run_hook_payload, payload_for(bad), always=True, **rules)
            self.assertEqual(code, 2)
            self.assertIn("CANON-01", err)

    def test_reports_violations_with_outline_and_caps(self) -> None:
        with temp_repo() as root:
            (root / "topdown.toml").write_text("", "utf-8")
            bad = root / "bad.py"
            bad.write_text(BAD_PY, "utf-8")
            outline = types.ModuleType("topdown.core.report.outline")
            outline.render_outline_text = lambda parsed: "\n".join(f"fn_{idx}" for idx in range(40))
            package = types.ModuleType("topdown.core.report")
            fakes = {"topdown.core.report": package, "topdown.core.report.outline": outline}
            rules = {
                "file_rules": (stub_rule("CANON-01", 20, category="order"),),
                "block_rules": (),
            }
            with mock.patch.dict(sys.modules, fakes):
                code, _, err = call(hook.run_hook_payload, payload_for(bad), **rules)
            self.assertEqual(code, 2)
            head, outline_part = err.split("\nModule outline:\n", 1)
            head_lines = head.splitlines()
            self.assertEqual(len(head_lines), 1 + 3 + 1 + 1)
            self.assertIn("+17 more of the same", head_lines[4])
            outline_lines = outline_part.rstrip().splitlines()
            expected_outline = [f"fn_{index}" for index in range(20)] + ["... (truncated)"]
            self.assertEqual(outline_lines, expected_outline)

    def test_outline_only_for_order_call_depth_and_llm08(self) -> None:
        cases = (
            ("CANON-01", "fn-lines", False),
            ("CANON-01", "order", True),
            ("CANON-01", "call-depth", True),
            ("LLM-08", "", True),
        )
        outline = types.ModuleType("topdown.core.report.outline")
        outline.render_outline_text = lambda parsed: "\n".join(f"fn_{idx}" for idx in range(25))
        package = types.ModuleType("topdown.core.report")
        fakes = {"topdown.core.report": package, "topdown.core.report.outline": outline}
        expected = [f"fn_{index}" for index in range(20)] + ["... (truncated)"]
        for rule, category, wants_outline in cases:
            self._assert_outline_case(
                rule, category, wants_outline=wants_outline, fakes=fakes, expected=expected
            )

    def _assert_outline_case(
        self,
        rule: str,
        category: str,
        *,
        wants_outline: bool,
        fakes: dict[str, types.ModuleType],
        expected: list[str],
    ) -> None:
        with (
            self.subTest(rule=rule, category=category),
            temp_repo() as root,
            mock.patch.dict(sys.modules, fakes),
        ):
            (root / "topdown.toml").write_text("", "utf-8")
            bad = root / "bad.py"
            bad.write_text(BAD_PY, "utf-8")
            rules = {"file_rules": (stub_rule(rule, category=category),), "block_rules": ()}
            code, _, err = call(hook.run_hook_payload, payload_for(bad), **rules)
            self.assertEqual(code, 2)
            self.assertEqual("\nModule outline:\n" in err, wants_outline)
            if wants_outline:
                _, outline_part = err.split("\nModule outline:\n", 1)
                self.assertEqual(outline_part.rstrip().splitlines(), expected)

    def test_boundary_findings_gated_on_declared_boundaries(self) -> None:
        rules = {"file_rules": (stub_rule("CANON-02"),), "block_rules": ()}
        with temp_repo() as root:
            (root / "topdown.toml").write_text("", "utf-8")
            target = root / "mod.py"
            target.write_text(BAD_PY, "utf-8")
            self.assertEqual(call(hook.run_hook_payload, payload_for(target), **rules)[0], 0)
            (root / "topdown.toml").write_text('[boundaries]\npure_dirs = ["pure"]\n', "utf-8")
            code, _, err = call(hook.run_hook_payload, payload_for(target), **rules)
            self.assertEqual(code, 2)
            self.assertIn("CANON-02", err)

    def test_graceful_skips(self) -> None:
        rules = {"file_rules": (stub_rule("CANON-01"),), "block_rules": ()}
        with temp_repo() as root:
            (root / "topdown.toml").write_text('exclude_dirs = ["skip"]\n', "utf-8")
            (root / "skip").mkdir()
            excluded = root / "skip" / "bad.py"
            excluded.write_text(BAD_PY, "utf-8")
            readme = root / "README.md"
            readme.write_text("# hi\n", "utf-8")
            dts = root / "types.d.ts"
            dts.write_text("export declare const x: number;\n", "utf-8")
            for target in (excluded, readme, dts, root / "missing.py"):
                self.assertEqual(call(hook.run_hook_payload, payload_for(target), **rules)[0], 0)
            self.assertEqual(call(hook.run_hook_payload, "{not-json", **rules)[0], 0)
            ok_target = root / "ok.py"
            ok_target.write_text(BAD_PY, "utf-8")
            (root / "topdown.toml").write_text("not = [valid\n", "utf-8")
            code, out, err = call(
                hook.run_hook_payload, payload_for(ok_target, event=True), **rules
            )
            self.assertEqual(code, 0)
            context = json.loads(out)["hookSpecificOutput"]["additionalContext"]
            self.assertIn("could not check", context)
            self.assertIn("could not check", err)


class InitTests(unittest.TestCase):
    def _seed_repo(self, root: Path) -> None:
        for rel in ("src/core/model.py", "src/adapters/db.py", "src/misc/util.py", "main.py"):
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("x = 1\n", "utf-8")

    def test_default_run_writes_starter_toml_and_proposes_without_activating(self) -> None:
        with temp_repo() as root:
            self._seed_repo(root)
            code, out, _ = call(run_init, InitOptions(target_dir=root, as_json=True))
            self.assertEqual(code, 0)
            manifest = json.loads(out)
            self.assertEqual(manifest["boundaries"]["candidate_pure_dirs"], ["src/core"])
            self.assertEqual(manifest["boundaries"]["candidate_shell_dirs"], ["src/adapters"])
            text = (root / "topdown.toml").read_text("utf-8")
            self.assertIn("[rules]\n", text)
            self.assertIn('# "LLM-03" = "block"', text)
            self.assertIn("max_function_lines = 80", text)
            self.assertIn('# pure_dirs = ["src/core"]', text)
            cfg, err = load_config_from_toml(text, "")
            self.assertIsNone(err)
            self.assertEqual(cfg.boundaries.pure_dirs, ())
            self.assertEqual(cfg.rules.overrides, {})

    def test_next_steps_never_reference_legacy_hook_script(self) -> None:
        with temp_repo() as root:
            self._seed_repo(root)
            (root / "App.svelte").write_text("<script>let a = 1;</script>\n", "utf-8")
            _, out, _ = call(run_init, InitOptions(target_dir=root, as_json=True))
            steps = " ".join(json.loads(out)["next_steps"])
            for needle in ("topdown setup", "topdown hook", "topdown config"):
                self.assertIn(needle, steps)
            self.assertIn("A human changes rule levels", steps)
            self.assertNotIn("Tune rules", steps)
            self.assertIn("A human sets", steps)
            self.assertIn("pure_dirs/shell_dirs", steps)
            for banned in ("run_hook.py", "enforcement/", "engine.cli"):
                self.assertNotIn(banned, steps)
            for skill in ("topdown-review", "topdown-refactor"):
                self.assertIn(skill, steps)

    def test_explicit_dir_flags_activate_boundaries_with_exhaustive(self) -> None:
        with temp_repo() as root:
            self._seed_repo(root)
            options = InitOptions(
                target_dir=root, pure_dirs=("src/core/",), shell_dirs=("src/adapters,main",)
            )
            self.assertEqual(call(run_init, options)[0], 0)
            cfg, err = load_config_from_toml((root / "topdown.toml").read_text("utf-8"), "")
            self.assertIsNone(err)
            self.assertEqual(cfg.boundaries.pure_dirs, ("src/core",))
            self.assertEqual(cfg.boundaries.shell_dirs, ("src/adapters", "main"))
            self.assertTrue(cfg.boundaries.exhaustive_dirs)

    def test_invalid_flag_combinations_exit_2(self) -> None:
        with temp_repo() as root:
            cases = (
                InitOptions(target_dir=root / "missing"),
                InitOptions(target_dir=root, interactive=True, as_json=True),
                InitOptions(target_dir=root, scope="planet"),
                InitOptions(target_dir=root, agents=("vim",)),
                InitOptions(target_dir=root, pure_dirs=("a",), shell_dirs=("a",)),
                InitOptions(target_dir=root, agents_file="  "),
                InitOptions(target_dir=root, yes=True, install_hooks=False, install_skills=False),
            )
            for options in cases:
                self.assertEqual(call(run_init, options)[0], 2, options)
            self.assertFalse((root / "topdown.toml").exists())

    def test_dry_run_and_existing_toml_are_non_destructive(self) -> None:
        with temp_repo() as root:
            self._seed_repo(root)
            _, out, _ = call(run_init, InitOptions(target_dir=root, dry_run=True, as_json=True))
            self.assertEqual(json.loads(out)["topdown_toml_status"], "would_create")
            self.assertFalse((root / "topdown.toml").exists())
            (root / "topdown.toml").write_text("# mine\n", "utf-8")
            _, out, _ = call(run_init, InitOptions(target_dir=root, as_json=True))
            self.assertIn("exists", json.loads(out)["topdown_toml_status"])
            self.assertEqual((root / "topdown.toml").read_text("utf-8"), "# mine\n")

    def test_yes_applies_agents_block_and_local_setup(self) -> None:
        with temp_repo() as root, tempfile.TemporaryDirectory() as home:
            self._seed_repo(root)
            options = InitOptions(
                target_dir=root, yes=True, agents=("claude",), home_dir=Path(home), as_json=True
            )
            code, out, _ = call(run_init, options)
            self.assertEqual(code, 0)
            manifest = json.loads(out)
            self.assertEqual(manifest["agents_md_status"], "created")
            self.assertTrue((root / "AGENTS.md").read_text("utf-8").count("TOPDOWN_START") == 1)
            settings = json.loads((root / ".claude" / "settings.json").read_text("utf-8"))
            self.assertIn("topdown hook", json.dumps(settings))
            for skill in assets.SKILL_NAMES:
                self.assertTrue((root / ".claude" / "skills" / skill / "SKILL.md").is_file())

    def test_interactive_walkthrough_proposes_boundaries_and_cancels_cleanly(self) -> None:
        with temp_repo() as root:
            self._seed_repo(root)
            plan_options = InitOptions(target_dir=root, interactive=True, install_skills=False)
            picks = [("src/core",), ("src/adapters",)]
            confirm = mock.Mock(
                side_effect=[True, True, True, None]
            )  # dirs, tiers, loop names, AGENTS
            with (
                mock.patch.object(init_propose, "ask_checkbox", side_effect=picks) as checkbox,
                mock.patch.object(init_propose, "ask_confirm", confirm),
                mock.patch.object(init_propose, "ask_select", return_value="callers-first"),
                mock.patch.object(init_cmd, "ask_confirm", confirm),
            ):
                code, out, _ = call(run_init, plan_options)
            self.assertEqual(code, 0)
            self.assertIn("cancelled", out)
            self.assertEqual(checkbox.call_args_list[0].kwargs["defaults"], ("src/core",))
            cfg, err = load_config_from_toml((root / "topdown.toml").read_text("utf-8"), "")
            self.assertIsNone(err)
            self.assertEqual(cfg.boundaries.pure_dirs, ("src/core",))
            self.assertEqual(cfg.boundaries.shell_dirs, ("src/adapters",))
            self.assertEqual(cfg.rules.overrides, {})


class SetupTests(unittest.TestCase):
    def _options(self, root: Path, home: Path, **kwargs: object) -> SetupOptions:
        return SetupOptions(target_dir=root, home_dir=home, **kwargs)  # type: ignore[arg-type]

    def test_prompt_names_all_three_skills(self) -> None:
        for skill in ("topdown", "topdown-review", "topdown-refactor"):
            self.assertIn(skill, SKILLS_PROMPT)

    def test_path_warning_when_topdown_missing(self) -> None:
        with mock.patch("topdown.shell.harness_configs.shutil.which", return_value=None):
            self.assertIn("not on PATH", topdown_path_warning() or "")
            with temp_repo() as root, tempfile.TemporaryDirectory() as home:
                options = self._options(root, Path(home), agents=("claude",), as_json=True)
                _, out, _ = call(run_setup, options)
                self.assertTrue(any("PATH" in note for note in json.loads(out)["notes"]))
        with mock.patch("topdown.shell.harness_configs.shutil.which", return_value="/bin/topdown"):
            self.assertIsNone(topdown_path_warning())

    def test_local_and_global_install_then_full_uninstall(self) -> None:
        with temp_repo() as root, tempfile.TemporaryDirectory() as home_dir:
            home = Path(home_dir)
            for scope in ("local", "global"):
                options = self._options(root, home, scope=scope, agents=SUPPORTED_AGENTS)
                self.assertEqual(call(run_setup, options)[0], 0, scope)
            self.assertTrue((root / ".claude" / "settings.json").is_file())
            self.assertTrue((home / ".claude" / "settings.json").is_file())
            self.assertTrue((root / ".cursor" / "rules" / "topdown.mdc").is_file())
            self.assertTrue((home / ".gemini" / "config" / "hooks.json").is_file())
            for skill in assets.SKILL_NAMES:
                self.assertTrue((root / ".agents" / "skills" / skill / "SKILL.md").is_file())
            again = self._options(root, home, scope="local", agents=("claude",), as_json=True)
            _, out, _ = call(run_setup, again)
            self.assertTrue(
                all(action["status"] == "unchanged" for action in json.loads(out)["actions"])
            )
            uninstall = self._options(root, home, yes=True, remove_config=True)
            self.assertEqual(call(run_uninstall, uninstall)[0], 0)
            self.assertFalse((root / ".claude" / "skills" / "topdown").exists())
            self.assertFalse((home / ".gemini" / "config" / "hooks.json").exists())
            settings = json.loads((root / ".claude" / "settings.json").read_text("utf-8"))
            self.assertNotIn("topdown hook", json.dumps(settings))

    def test_guards_and_validation(self) -> None:
        with temp_repo() as root, tempfile.TemporaryDirectory() as home_dir:
            home = Path(home_dir)
            self.assertEqual(call(run_setup, self._options(root, home))[0], 2)
            self.assertEqual(call(run_uninstall, self._options(root, home))[0], 2)
            bad = (
                self._options(root / "nope", home, yes=True),
                self._options(root, home, scope="all", yes=True),
                self._options(root, home, agents=("vim",)),
                self._options(root, home, yes=True, install_hooks=False, install_skills=False),
            )
            for options in bad:
                self.assertEqual(call(run_setup, options)[0], 2, options)
            claude_dir = root / ".claude"
            claude_dir.mkdir()
            (claude_dir / "settings.json").write_text("{broken", "utf-8")
            code, _, err = call(run_setup, self._options(root, home, agents=("claude",)))
            self.assertEqual(code, 2)
            self.assertIn("Malformed JSON", err)
            self.assertEqual((claude_dir / "settings.json").read_text("utf-8"), "{broken")
            self.assertFalse((claude_dir / "skills").exists())

    def test_dry_run_writes_nothing(self) -> None:
        with temp_repo() as root, tempfile.TemporaryDirectory() as home_dir:
            options = self._options(root, Path(home_dir), agents=("claude",), dry_run=True)
            code, out, _ = call(run_setup, options)
            self.assertEqual(code, 0)
            self.assertIn("would_create", out)
            self.assertFalse((root / ".claude").exists())

    def test_resolve_home_prefers_explicit_then_env(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"TOPDOWN_HOME": tmp}):
                self.assertEqual(setup_cmd.resolve_home_dir(None), Path(tmp).resolve())
                other = Path(tmp) / "x"
                self.assertEqual(setup_cmd.resolve_home_dir(other), other.resolve())


class AssetTests(unittest.TestCase):
    def test_source_checkout_assets_and_traversal_guard(self) -> None:
        self.assertEqual(assets.resolve_assets_root(), REPO_ROOT)
        self.assertIn("topdown", assets.read_asset_text("core/base.md").lower())
        listed = assets.list_asset_files()
        self.assertIn("skills/topdown-refactor/SKILL.md", listed)
        for bad in ("../pyproject.toml", "/etc/passwd", "a\\b", "core/../../x"):
            with self.assertRaises(ValueError):
                assets.read_asset_text(bad)
        with self.assertRaises(FileNotFoundError):
            assets.read_asset_text("core/nope.md")

    def test_bundled_wheel_layout_wins_over_checkout(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "topdown" / "_assets" / "core"
            bundle.mkdir(parents=True)
            (bundle / "base.md").write_text("bundled\n", "utf-8")
            fake_file = Path(tmp) / "topdown" / "shell" / "assets.py"
            with mock.patch.object(assets, "__file__", str(fake_file)):
                self.assertEqual(
                    assets.resolve_assets_root(), Path(tmp).resolve() / "topdown" / "_assets"
                )

    def test_rules_cli(self) -> None:
        code, out, _ = call(assets.run_rules_cli, ["--list"])
        self.assertEqual(code, 0)
        self.assertIn("core/base.md", out)
        self.assertEqual(call(assets.run_rules_cli, ["nope"])[0], 2)
        self.assertEqual(call(assets.run_rules_cli, ["--bad"])[0], 2)
        self.assertEqual(call(assets.run_rules_cli, ["--list", "python"])[0], 2)
        code, out, _ = call(assets.run_rules_cli, ["python"])
        self.assertEqual(code, 0)

    def test_skill_bundle_sync_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            parent = Path(tmp)
            self.assertEqual(
                assets.copy_skill_bundle("topdown", parent, dry_run=True), "would_install"
            )
            self.assertEqual(assets.copy_skill_bundle("topdown", parent), "installed")
            self.assertEqual(assets.copy_skill_bundle("topdown", parent), "unchanged")
            self.assertTrue((parent / "topdown" / "references" / "core" / "base.md").is_file())
            with self.assertRaises(ValueError):
                assets.copy_skill_bundle("other", parent)


class ManagedDocsAndPromptsTests(unittest.TestCase):
    def test_managed_block_upsert_remove_and_corruption(self) -> None:
        block = managed_docs.build_agents_managed_block(
            languages=("python",), packs=("core/base.md",), verify_commands=("pytest",)
        )
        self.assertLessEqual(len(block.splitlines()), 30)
        self.assertNotIn("`topdown config`", block)
        with tempfile.TemporaryDirectory() as tmp:
            doc = Path(tmp) / "AGENTS.md"
            doc.write_text("# Mine\n\nprose\n", "utf-8")
            self.assertEqual(managed_docs.upsert_managed_agents_block(doc, block), "updated")
            self.assertEqual(managed_docs.upsert_managed_agents_block(doc, block), "unchanged")
            self.assertEqual(managed_docs.remove_managed_agents_block(doc), "removed")
            self.assertEqual(doc.read_text("utf-8"), "# Mine\n\nprose\n")
            doc.write_text(f"{managed_docs.END_MARKER}\n{managed_docs.START_MARKER}\n", "utf-8")
            with self.assertRaises(ValueError):
                managed_docs.upsert_managed_agents_block(doc, block)

    def test_prompt_parsers(self) -> None:
        choices = (("a", "A"), ("b", "B"))
        self.assertTrue(prompts.parse_confirm_input("", default=True))
        self.assertFalse(prompts.parse_confirm_input("no", default=True))
        self.assertIsNone(prompts.parse_confirm_input("maybe", default=True))
        self.assertEqual(prompts.parse_select_input("2", choices, default=None), "b")
        self.assertIsNone(prompts.parse_select_input("3", choices, default=None))
        self.assertEqual(prompts.parse_checkbox_input("2, 1,2", choices, defaults=()), ("b", "a"))
        self.assertIsNone(prompts.parse_checkbox_input("x", choices, defaults=()))
        self.assertEqual(prompts.parse_checkbox_input("", choices, defaults=("a",)), ("a",))

    def test_fallback_prompt_reads_stdin_without_questionary(self) -> None:
        with (
            mock.patch.object(prompts, "_load_questionary", return_value=None),
            mock.patch("builtins.input", side_effect=["y"]),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertTrue(prompts.ask_confirm("Go?", default=False))
        with (
            mock.patch.object(prompts, "_load_questionary", return_value=None),
            mock.patch("builtins.input", side_effect=EOFError),
        ):
            self.assertIsNone(prompts.ask_confirm("Go?"))


class VerifyDiscoveryTests(unittest.TestCase):
    def test_discovers_across_languages(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "pyproject.toml").write_text("[tool.ruff]\n[tool.vulture]\n", "utf-8")
            (root / "package.json").write_text(
                json.dumps({"scripts": {"test": "vitest", "lint": "eslint ."}}), "utf-8"
            )
            (root / "Cargo.toml").write_text("[package]\n", "utf-8")
            (root / "go.mod").write_text("module x\n", "utf-8")
            (root / ".golangci.yml").write_text("", "utf-8")
            commands = verify_discovery.discover_verify_commands(root)
            for expected in ("ruff check .", "npm run test", "vitest run", "cargo test"):
                self.assertIn(expected, commands)
            self.assertIn("go vet ./...", commands)
            dead = verify_discovery.discover_dead_code_commands(root)
            self.assertEqual(
                set(dead), {"vulture .", "cargo clippy --all-targets", "golangci-lint run"}
            )

    def test_node_variants_and_malformed_manifests(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "package.json").write_text(
                json.dumps({"scripts": {"test": "vitest run", "knip": "knip"}}), "utf-8"
            )
            (root / ".oxlintrc.json").write_text("{}", "utf-8")
            commands, dead = verify_discovery.discover_node_commands(root)
            self.assertEqual(commands, ("npm run test", "npx oxlint .", "npm run knip"))
            self.assertEqual(dead, ("npm run knip",))
            (root / "package.json").write_text("[1]", "utf-8")
            self.assertEqual(verify_discovery.discover_node_commands(root), ((), ()))
            (root / "pyproject.toml").write_text("= broken", "utf-8")
            self.assertEqual(verify_discovery.discover_python_commands(root), ((), ()))


class DoctorTests(unittest.TestCase):
    def test_reports_ok_when_wheels_present_and_path_only_warns(self) -> None:
        with (
            temp_repo() as root,
            mock.patch("pathlib.Path.home", return_value=root),
            mock.patch("topdown.shell.doctor.shutil.which", return_value=None),
        ):
            code, out, _ = call(doctor.run_doctor)
        self.assertEqual(code, 0)
        self.assertIn("[WARN] path", out)
        self.assertIn("grammar python: wheel", out)

    def test_missing_grammars_and_bad_toml_fail_with_exit_2(self) -> None:
        with (
            temp_repo() as root,
            mock.patch("pathlib.Path.home", return_value=root),
            mock.patch("topdown.shell.grammar_probe.module_available", return_value=False),
            mock.patch.object(parser_loader, "_pack_language", side_effect=RuntimeError("offline")),
        ):
            (root / "topdown.toml").write_text("bad = [", "utf-8")
            code, out, _ = call(doctor.run_doctor, as_json=True)
            self.assertEqual(code, 2)
            statuses = {check["name"]: check["status"] for check in json.loads(out)["checks"]}
            self.assertEqual(statuses["grammar python"], "fail")
            self.assertEqual(statuses["config"], "fail")
            self.assertEqual(statuses["python"], "ok")

    def test_language_pack_counts_as_grammar_source(self) -> None:
        pack_stand_in = Language(tree_sitter_python.language())
        with (
            temp_repo() as root,
            mock.patch("pathlib.Path.home", return_value=root),
            mock.patch(
                "topdown.shell.grammar_probe.module_available",
                side_effect=lambda name: name == parser_loader.PACK_MODULE,
            ),
            mock.patch.object(parser_loader, "_pack_language", return_value=pack_stand_in),
        ):
            code, out, _ = call(doctor.run_doctor)
        self.assertEqual(code, 0)
        self.assertIn("grammar python: pack", out)

    def test_missing_tree_sitter_core_fails_doctor(self) -> None:
        with (
            temp_repo() as root,
            mock.patch("pathlib.Path.home", return_value=root),
            mock.patch.object(
                doctor, "module_available", side_effect=lambda name: name != doctor.CORE_MODULE
            ),
        ):
            code, out, _ = call(doctor.run_doctor)
        self.assertEqual(code, 2)
        self.assertIn("[FAIL] tree-sitter", out)


class PipedOutputEncodingTests(unittest.TestCase):
    def test_piped_text_output_is_utf8_without_python_encoding_env(self) -> None:
        env = {
            key: value
            for key, value in os.environ.items()
            if key not in ("PYTHONIOENCODING", "PYTHONUTF8")
        }
        env["PYTHONPATH"] = str(REPO_ROOT)
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "a.py").write_text("def total(count: int) -> int:\n    return count\n")
            proc = subprocess.run(
                [sys.executable, "-m", "topdown", "--refactor-plan", "a.py"],
                cwd=tmp,
                env=env,
                capture_output=True,
                check=False,
            )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        self.assertIn("—".encode(), proc.stdout)
        proc.stdout.decode("utf-8")


class CheckLevelTests(unittest.TestCase):
    def test_warn_only_exits_zero(self) -> None:
        with temp_repo() as root:
            (root / "topdown.toml").write_text("[thresholds]\nrequire_tier_tags = false\n", "utf-8")
            (root / "a.py").write_text(
                "def f(data):\n" + "    pass\n" * 16 + "    return data\n", "utf-8"
            )
            code, out, _ = call(main_entry, ["--json", "a.py"])
            self.assertEqual(code, 0)
            rows = json.loads(out)["violations"]
            vague = [row for row in rows if row["category"] == "vague-name"]
            self.assertEqual(len(vague), 1)
            self.assertEqual(vague[0]["level"], "warn")
            code, out, _ = call(main_entry, ["--strict", "a.py"])
            self.assertEqual(code, 1)
            self.assertIn("[LLM-03/vague-name]", out)
            self.assertNotIn("[warn]", out)


if __name__ == "__main__":
    unittest.main()
