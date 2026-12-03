"""allow_loop_index_names: i/j/k declared in a loop header stop being single-char findings."""

# ruff: noqa: E501

from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from topdown.core.audit.moves import _scalar_items
from topdown.core.config import (
    THRESHOLD_DEFAULTS,
    ThresholdConfig,
    TopdownConfig,
    load_config_from_toml,
)
from topdown.core.config_overrides import config_for_path
from topdown.core.config_tighten import same_rules
from topdown.core.rules.registry import evaluate_parsed_file
from topdown.shell.config_origin import stricter_than_disk_notes
from topdown.shell.git import BaseRef
from topdown.shell.hook_basis import HookBasis, evaluate_under
from topdown.shell.init_toml import LOOP_NAME_QUESTION, set_loop_names_text

from ._oracle import NO_TIER_TAGS_TOML, check_source, parse

ALLOW = NO_TIER_TAGS_TOML + "allow_loop_index_names = true\n"
DENY = NO_TIER_TAGS_TOML + "allow_loop_index_names = false\n"
OVERRIDE_ALLOW = '\n[[overrides]]\npaths = ["scripts/**"]\n[overrides.thresholds]\nallow_loop_index_names = true\n'


def single_names(source: str, path: str, toml_text: str) -> list[str]:
    found = check_source(source, path, toml_text)
    return sorted(
        entry.message.split("'")[1]
        for entry in found
        if (entry.rule, entry.category) == ("LLM-03", "single-char")
    )


TS_LOOPS = """export function run(items: number[], limit: number): number {
  let total = 0;
  for (let i = 0, j = 1; i < items.length; i++) { total += items[i] + j; }
  for (const k of items) { total += k; }
  for (const i in items) { total += 1; }
  return total + limit;
}
"""


class LoopNameRuleTests(unittest.TestCase):
    def test_default_keeps_warning_for_loop_index(self) -> None:
        self.assertEqual(single_names(TS_LOOPS, "a.ts", NO_TIER_TAGS_TOML), ["i", "i", "j", "k"])
        self.assertEqual(single_names(TS_LOOPS, "a.ts", DENY), ["i", "i", "j", "k"])

    def test_allowed_setting_silences_only_loop_header_names(self) -> None:
        source = (
            "export function run(items: number[], k: number): number {\n"
            "  let j = 0;\n"
            "  for (let i = 0; i < items.length; i++) { const q = items[i]; j += q; }\n"
            "  items.forEach((i) => { j += i; });\n"
            "  return j + k;\n"
            "}\n"
        )
        # header `i` is silent; the body `let j`, `const q`, the parameter `k`, the closure `i` stay
        self.assertEqual(single_names(source, "a.ts", ALLOW), ["i", "j", "k", "q"])

    def test_i_j_k_declared_in_a_loop_body_stay_flagged(self) -> None:
        ts = (
            "export function run(items: number[]): number {\n  let total = 0;\n"
            "  for (const item of items) { let j = item; total += j; }\n  return total;\n}\n"
        )
        self.assertEqual(single_names(ts, "a.ts", ALLOW), ["j"])
        python = "def run(items):\n    total = 0\n    for item in items:\n        k = item\n        total += k\n    return total\n"
        self.assertEqual(single_names(python, "a.py", ALLOW), ["k"])
        go = (
            "package a\n\nfunc Run(items []int) int {\n\ttotal := 0\n\tfor _, item := range items {\n"
            "\t\ti := item\n\t\ttotal += i\n\t}\n\treturn total\n}\n"
        )
        self.assertEqual(single_names(go, "a.go", ALLOW), ["i"])

    def test_closure_inside_a_header_is_not_a_header_name(self) -> None:
        source = (
            "export function run(n: number): number {\n"
            "  let total = 0;\n"
            "  for (let i = 0, f = (k: number) => k; i < n; i++) { total += f(i); }\n"
            "  return total;\n"
            "}\n"
        )
        self.assertEqual(single_names(source, "a.ts", ALLOW), ["f", "k", "n"])

    def test_other_single_char_names_unaffected(self) -> None:
        source = "export function run(): number {\n  const q = 1;\n  for (let n = 0; n < q; n++) {}\n  return q;\n}\n"
        self.assertEqual(single_names(source, "a.ts", ALLOW), ["n", "q"])

    def test_python_and_go_loop_headers(self) -> None:
        python = (
            "def run(items, k):\n"
            "    total = 0\n"
            "    for i, j in enumerate(items):\n"
            "        total += i + j\n"
            "    squares = [i for i in items]\n"
            "    i = 3\n"
            "    return total + len(squares) + i + k\n"
        )
        self.assertEqual(single_names(python, "a.py", ALLOW), ["i", "k"])
        go = (
            "package a\n\nfunc Run(items []int, k int) int {\n\ttotal := 0\n"
            "\tfor i := 0; i < len(items); i++ {\n\t\ttotal += items[i]\n\t}\n"
            "\tfor i, j := range items {\n\t\ttotal += i + j\n\t}\n"
            "\tj := 2\n\treturn total + j + k\n}\n"
        )
        self.assertEqual(single_names(go, "a.go", ALLOW), ["j", "k"])

    def test_rust_swift_c_and_zig_loop_headers(self) -> None:
        rust = (
            "fn run(items: &[u32], k: u32) -> u32 {\n    let mut total = 0;\n"
            "    for (i, j) in items.iter().enumerate() { total += *j + i as u32; }\n"
            "    let j = 1;\n    total + j + k\n}\n"
        )
        self.assertEqual(single_names(rust, "a.rs", ALLOW), ["j", "k"])
        swift = (
            "func run(items: [Int], k: Int) -> Int {\n    var total = 0\n"
            "    for i in items { total += i }\n    let j = 1\n    return total + j + k\n}\n"
        )
        self.assertEqual(single_names(swift, "a.swift", ALLOW), ["j", "k"])
        c_source = (
            "int run(int *items, int count) {\n  int total = 0;\n"
            "  for (int i = 0, j = 1; i < count; i++) { total += items[i] + j; }\n"
            "  int q = 1;\n  return total + q;\n}\n"
        )
        self.assertEqual(single_names(c_source, "a.c", ALLOW), ["q"])
        zig = (
            "pub fn run(items: []const u32, k: u32) u32 {\n    var total: u32 = 0;\n"
            "    for (items) |i| { total += i; }\n"
            "    if (k > 0) |j| { total += j; }\n    return total;\n}\n"
        )
        self.assertEqual(single_names(zig, "a.zig", ALLOW), ["j", "k"])

    def test_override_table_may_set_it_per_path(self) -> None:
        config, error = load_config_from_toml(DENY + OVERRIDE_ALLOW, "/repo")
        self.assertIsNone(error)
        for path, expected in (("src/a.ts", ["i", "i", "j", "k"]), ("scripts/a.ts", [])):
            judged = evaluate_parsed_file(parse(TS_LOOPS, path), config_for_path(config, path))
            names = [v.message.split("'")[1] for v in judged if v.category == "single-char"]
            self.assertEqual(sorted(names), expected)

    def test_non_bool_value_is_config_error(self) -> None:
        for bad in ('"yes"', "1"):
            config, error = load_config_from_toml(
                f"[thresholds]\nallow_loop_index_names = {bad}\n", "/repo"
            )
            self.assertIsNotNone(error)
            self.assertIn("allow_loop_index_names", error)
        _config, override_error = load_config_from_toml(
            '[[overrides]]\npaths = ["a/**"]\n[overrides.thresholds]\nallow_loop_index_names = "yes"\n',
            "/repo",
        )
        self.assertIsNotNone(override_error)


class LoopNameConfigTests(unittest.TestCase):
    def test_default_is_false_and_listed_in_defaults(self) -> None:
        self.assertIs(THRESHOLD_DEFAULTS["allow_loop_index_names"], False)
        self.assertIs(ThresholdConfig().allow_loop_index_names, False)

    def test_tighten_prefers_false(self) -> None:
        deny = TopdownConfig(thresholds=ThresholdConfig(allow_loop_index_names=False))
        allow = TopdownConfig(thresholds=ThresholdConfig(allow_loop_index_names=True))
        self.assertFalse(same_rules(deny, allow))

    def test_audit_lists_loosening(self) -> None:
        deny, allow = ThresholdConfig(), ThresholdConfig(allow_loop_index_names=True)
        loosened = [move.detail for move in _scalar_items(deny, allow)]
        self.assertEqual(loosened, ["allow_loop_index_names: false -> true"])
        self.assertEqual(_scalar_items(allow, deny), [])
        self.assertEqual(_scalar_items(deny, deny), [])

    def test_config_for_path_applies_override(self) -> None:
        config, error = load_config_from_toml(
            '[[overrides]]\npaths = ["x/**"]\n[overrides.thresholds]\nallow_loop_index_names = true\n',
            "/repo",
        )
        self.assertIsNone(error)
        self.assertFalse(config_for_path(config, "y/a.ts").thresholds.allow_loop_index_names)
        self.assertTrue(config_for_path(config, "x/a.ts").thresholds.allow_loop_index_names)

    def test_set_loop_names_text_keeps_other_text(self) -> None:
        self.assertEqual(
            set_loop_names_text("", enabled=True), "[thresholds]\nallow_loop_index_names = true\n"
        )
        self.assertEqual(
            set_loop_names_text(
                "[thresholds]\nallow_loop_index_names = true\nx = 1\n", enabled=False
            ),
            "[thresholds]\nallow_loop_index_names = false\nx = 1\n",
        )
        self.assertEqual(
            set_loop_names_text("[rules]\nx = 1\n", enabled=True),
            "[rules]\nx = 1\n\n[thresholds]\nallow_loop_index_names = true\n",
        )


class LoopNameCommandTests(unittest.TestCase):
    def _init(self, root: Path, *args: str) -> tuple[int, str]:
        from topdown.shell.init_cmd import InitOptions, run_init

        flags = {"--loop-names": True, "--no-loop-names": False}
        loop = next((flags[arg] for arg in args if arg in flags), None)
        options = InitOptions(
            target_dir=root,
            yes="--yes" in args,
            as_json=False,
            install_skills=False,
            install_digest=False,
            home_dir=root / "home",
            loop_names=loop,
        )
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = run_init(options)
        return code, buffer.getvalue()

    def _repo(self, tmp: str, toml_text: str | None = None) -> Path:
        root = Path(tmp)
        (root / "app.py").write_text("def run() -> int:\n    return 1\n", encoding="utf-8")
        if toml_text is not None:
            (root / "topdown.toml").write_text(toml_text, encoding="utf-8")
        return root

    def test_init_flag_writes_key_and_no_flag_leaves_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = self._repo(tmp, "[thresholds]\nmax_complexity = 9\n")
            before = (root / "topdown.toml").read_text(encoding="utf-8")
            self._init(root, "--yes")
            self.assertEqual((root / "topdown.toml").read_text(encoding="utf-8"), before)
            self._init(root, "--yes", "--loop-names")
            text = (root / "topdown.toml").read_text(encoding="utf-8")
            self.assertIn("allow_loop_index_names = true", text)
            self._init(root, "--yes", "--no-loop-names")
            self.assertIn(
                "allow_loop_index_names = false", (root / "topdown.toml").read_text("utf-8")
            )

    def test_yes_on_a_new_file_writes_the_default_false(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = self._repo(tmp)
            self._init(root, "--yes")
            self.assertIn(
                "allow_loop_index_names = false", (root / "topdown.toml").read_text("utf-8")
            )

    def test_yes_never_changes_existing_value(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = self._repo(tmp, "[thresholds]\nallow_loop_index_names = true\n")
            self._init(root, "--yes")
            text = (root / "topdown.toml").read_text(encoding="utf-8")
            self.assertEqual(text, "[thresholds]\nallow_loop_index_names = true\n")

    def test_new_config_flag_writes_true(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = self._repo(tmp)
            self._init(root, "--yes", "--loop-names")
            self.assertIn(
                "allow_loop_index_names = true", (root / "topdown.toml").read_text("utf-8")
            )

    def test_init_interactive_question_recommends_allow_and_flag_skips_it(self) -> None:
        from topdown.shell.init_propose import propose_settings
        from topdown.shell.init_scan import scan_repo_layout
        from topdown.shell.init_toml import StarterSettings

        defaults: dict[str, bool] = {}

        def answer(message: str, *, default: bool = True) -> bool:
            defaults[message] = default
            return default

        def run(**kwargs: bool) -> StarterSettings | None:
            with tempfile.TemporaryDirectory() as tmp:
                scan = scan_repo_layout(self._repo(tmp))
                with (
                    mock.patch("topdown.shell.init_propose.ask_confirm", side_effect=answer),
                    mock.patch("topdown.shell.init_propose.ask_checkbox", return_value=()),
                    mock.patch(
                        "topdown.shell.init_propose.ask_select", return_value="callers-first"
                    ),
                    redirect_stdout(io.StringIO()),
                ):
                    return propose_settings(scan, StarterSettings(), force=False, **kwargs)

        settings = run()
        self.assertIs(defaults[LOOP_NAME_QUESTION], True)
        self.assertTrue(settings.allow_loop_index_names)
        defaults.clear()
        flagged = run(loop_names=False)
        self.assertNotIn(LOOP_NAME_QUESTION, defaults)
        self.assertFalse(flagged.allow_loop_index_names)

    def _setup_answer(self, root: Path, answer_for_question):  # noqa: ANN001, ANN202
        from topdown.shell.setup_prompts import prompt_interactive_setup
        from topdown.shell.setup_support import SetupOptions

        options = SetupOptions(target_dir=root, home_dir=root / "home")
        with (
            mock.patch("topdown.shell.setup_prompts.ask_checkbox", return_value=("claude",)),
            mock.patch("topdown.shell.setup_prompts.ask_select", return_value="local"),
            mock.patch("topdown.shell.setup_prompts.ask_confirm", return_value=True),
            mock.patch("topdown.shell.init_propose.ask_confirm", side_effect=answer_for_question),
            mock.patch("topdown.shell.init_propose.ask_select", return_value="callers-first"),
            redirect_stdout(io.StringIO()),
        ):
            return prompt_interactive_setup(options, root)

    def test_setup_prompt_recommends_allow_for_a_new_config(self) -> None:
        seen: dict[str, bool] = {}

        def answer(message: str, *, default: bool = True) -> bool:
            seen[message] = default
            return default

        with tempfile.TemporaryDirectory() as tmp:
            chosen = self._setup_answer(Path(tmp), answer)
        self.assertIs(seen[LOOP_NAME_QUESTION], True)
        self.assertIs(dict(chosen.config_edits)["allow_loop_index_names"], True)

    def test_setup_enter_on_existing_config_without_the_key_writes_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "topdown.toml").write_text("[thresholds]\nmax_complexity = 9\n")
            chosen = self._setup_answer(root, lambda _message, *, default=True: default)
        self.assertEqual(chosen.config_edits, ())

    def test_setup_changed_answer_on_existing_config_is_recorded(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "topdown.toml").write_text("[thresholds]\nmax_complexity = 9\n")

            def flip(message: str, *, default: bool = True) -> bool:
                return (not default) if message == LOOP_NAME_QUESTION else default

            chosen = self._setup_answer(root, flip)
        self.assertEqual(dict(chosen.config_edits), {"allow_loop_index_names": True})

    def test_setup_flag_writes_key_through_run_setup(self) -> None:
        from topdown.shell.setup_cmd import execute_setup
        from topdown.shell.setup_support import SetupOptions

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "topdown.toml").write_text("[thresholds]\nmax_complexity = 9\n")
            options = SetupOptions(
                target_dir=root,
                home_dir=root / "home",
                scope="local",
                agents=("generic",),
                install_hooks=False,
                yes=True,
                loop_names=True,
            )
            _manifest, error = execute_setup(options)
            self.assertIsNone(error)
            self.assertIn(
                "allow_loop_index_names = true", (root / "topdown.toml").read_text("utf-8")
            )

    def test_config_show_prints_setting_and_follows_the_file(self) -> None:
        from topdown.shell.config_cmd import show_config

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "topdown.toml"
            seen: list[object] = []
            for text in ("[thresholds]\nallow_loop_index_names = false\n", ALLOW):
                path.write_text(text, encoding="utf-8")
                buffer = io.StringIO()
                with redirect_stdout(buffer):
                    self.assertEqual(show_config(path, as_json=True), 0)
                seen.append(json.loads(buffer.getvalue())["thresholds"]["allow_loop_index_names"])
        self.assertEqual(seen, [False, True])

    def test_config_set_writes_the_key(self) -> None:
        from topdown.shell.config_cmd import edit_config

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "topdown.toml"
            path.write_text("[thresholds]\nmax_complexity = 9\n", encoding="utf-8")
            with redirect_stdout(io.StringIO()):
                self.assertEqual(
                    edit_config("set", "allow_loop_index_names", "true", config_path=path), 0
                )
            config, error = load_config_from_toml(path.read_text(encoding="utf-8"), "/repo")
            self.assertIsNone(error)
            self.assertTrue(config.thresholds.allow_loop_index_names)
            with redirect_stdout(io.StringIO()):
                self.assertNotEqual(
                    edit_config("set", "allow_loop_index_names", "maybe", config_path=path), 0
                )


class LoopNameHookTests(unittest.TestCase):
    def _judged(self, baseline: str, current: str, path: str = "a.ts") -> list[str]:
        base, base_error = load_config_from_toml(baseline, "/repo")
        disk, disk_error = load_config_from_toml(current, "/repo")
        self.assertEqual((base_error, disk_error), (None, None))
        resolved = (config_for_path(disk, path), config_for_path(base, path))  # as basis_for does
        basis = HookBasis(BaseRef("origin/main", "remote"), *resolved, path, path, "base")
        parsed = parse(TS_LOOPS, path)
        found = evaluate_under(parsed, basis)
        return sorted(entry.category or "" for entry in found if entry.rule == "LLM-03")

    def test_disk_edit_cannot_loosen_hooks(self) -> None:
        stays = ["single-char"] * 4
        self.assertEqual(self._judged(DENY, ALLOW), stays)
        self.assertEqual(self._judged(NO_TIER_TAGS_TOML, ALLOW), stays)  # built-in default base

    def test_stricter_disk_still_judged_stricter(self) -> None:
        self.assertEqual(self._judged(ALLOW, DENY), ["single-char"] * 4)
        self.assertEqual(self._judged(ALLOW, ALLOW), [])

    def test_disk_only_override_cannot_loosen_hooks(self) -> None:
        loose = (
            DENY
            + '\n[[overrides]]\npaths = ["scripts/**"]\n[overrides.thresholds]\nallow_loop_index_names = true\n'
        )
        self.assertEqual(self._judged(DENY, loose, "scripts/a.ts"), ["single-char"] * 4)

    def test_origin_notice_names_the_setting(self) -> None:
        base, _ = load_config_from_toml(DENY, "/repo")
        disk, _ = load_config_from_toml(ALLOW, "/repo")
        basis = HookBasis(BaseRef("origin/main", "remote"), disk, base, "a.ts", "a.ts", "base")
        notes = stricter_than_disk_notes(basis, Path(tempfile.gettempdir()))
        self.assertEqual(len(notes), 1)
        self.assertIn("allow_loop_index_names", notes[0])


if __name__ == "__main__":
    unittest.main()
