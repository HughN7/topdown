"""Tests for the [entry] tag, quiet [L0] legacy alias, lookalikes, and retired require_tier_tags."""

from __future__ import annotations

import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.unit._gitrepo import GitRepoCase
from tests.unit._oracle import check_source, outline_source, parse
from topdown.core.audit.moves import config_moves
from topdown.core.config import load_config_from_toml
from topdown.core.report.coverage import CoverageStats
from topdown.core.report.outline import render_outline_text
from topdown.core.report.receipt import ReceiptStats
from topdown.core.report.receipt_json import receipt_json_payload
from topdown.core.report.xray import format_xray_text, xray_payload
from topdown.shell.audit_cmd import run_audit
from topdown.shell.check_options import CheckOptions
from topdown.shell.check_run import run_check
from topdown.shell.cli import main_entry
from topdown.shell.config_cmd import run_config
from topdown.shell.doctor import run_doctor
from topdown.shell.hook import run_session_start_hook
from topdown.shell.setup_cmd import setup_report
from topdown.shell.setup_support import SetupOptions
from topdown.shell.tier_tag_notice import REMOVED_NOTICE

DUPLICATE_ADAPTER_TEMPLATE = """
# [{tag}] Normalize First
def normalize_alpha(raw_text: str) -> str:
    cleaned = raw_text.strip().lower()
    parts = [segment for segment in cleaned.split(",") if segment]
    return "|".join(sorted(parts))


# [{tag}] Normalize Second
def normalize_beta(input_str: str) -> str:
    trimmed = input_str.strip().lower()
    chunks = [chunk for chunk in trimmed.split(",") if chunk]
    return "|".join(sorted(chunks))
"""


def _deep_stub(name: str, callee: str) -> str:
    return (
        f"def {name}(value: int) -> int:\n    doubled = value * 2\n    return {callee}(doubled)\n"
    )


class EntryTagRuleTests(unittest.TestCase):
    def test_entry_tag_and_l0_alias_placement(self) -> None:
        clean_entry = (
            "# [entry] Entrypoint\n"
            "def run_job(value: int) -> int:\n"
            "    return write_step(value) + helper_step(value)\n\n"
            "# [entry] Adapter\n"
            "def write_step(value: int) -> int:\n"
            "    return value + 1\n\n"
            "def helper_step(value: int) -> int:\n"
            "    return value * 2\n"
        )
        self.assertEqual(check_source(clean_entry, "clean.py"), [])

        nested_entry = (
            "# [entry] Root\n"
            "def root(value: int) -> int:\n"
            "    return middle(value) + 1\n\n"
            "def middle(value: int) -> int:\n"
            "    return leaf(value) + 1\n\n"
            "# [entry] Misplaced\n"
            "def leaf(value: int) -> int:\n"
            "    return value + 1\n"
        )
        categories = sorted(
            (item.rule, item.category) for item in check_source(nested_entry, "bad.py")
        )
        self.assertEqual(categories, [("CANON-01", "l0-caller"), ("CANON-01", "tier-tag")])

        deep_entry = (
            "# [entry] Too Deep\n"
            + _deep_stub("step_one", "step_two")
            + _deep_stub("step_two", "step_three")
            + _deep_stub("step_three", "step_four")
            + _deep_stub("step_four", "step_five")
            + "def step_five(value: int) -> int:\n"
            + "    a = value + 1\n    b = a + 1\n    c = b + 1\n    return c + 1\n"
        )
        deep_cats = {(item.rule, item.category) for item in check_source(deep_entry, "deep.py")}
        self.assertIn(("CANON-01", "tier-tag"), deep_cats)
        self.assertIn(("CANON-01", "call-depth"), deep_cats)

    def test_l0_alias_matches_entry_on_llm08_and_receipt(self) -> None:
        for tag in ("entry", "L0"):
            self._assert_alias_matches_entry(tag)

    def _assert_alias_matches_entry(self, tag: str) -> None:
        with self.subTest(tag=tag):
            source = DUPLICATE_ADAPTER_TEMPLATE.format(tag=tag).lstrip("\n")
            self.assertEqual(check_source(source, "adapters.py"), [])
            parsed = parse(source, "adapters.py")
            stats = ReceiptStats(1, 0, False, 0, CoverageStats(1, 0, (), 0, 0, ()))
            payload = receipt_json_payload(stats, (), [([parsed], ())], blocked=False)
            functions = payload["functions"]
            self.assertEqual(len(functions), 2)
            for row in functions:
                self.assertEqual(row["declared_tier"], "L0")
                self.assertEqual(row["declared_surface"], "io_tagged")
                self.assertIs(row["needs_unmocked_run"], True)

    def test_lookalike_comments_warn_and_leave_declared_tier_null(self) -> None:
        variants = (
            "[L1]",
            "[L2]",
            "[L3]",
            "[Entry]",
            "[ENTRY]",
            "[T0]",
            "[l0]",
            "[ entry ]",
            "[ L0 ]",
            "[L1]:",
        )
        for tag in variants:
            with self.subTest(tag=tag):
                source = f"# {tag} Label\ndef run(value: int) -> int:\n    return value + 1\n"
                found = check_source(source, "look.py")
                self.assertEqual(
                    [(item.category, item.level) for item in found], [("tag-lookalike", "warn")]
                )
                rows = outline_source(source, "look.py")
                self.assertIsNone(rows[0]["declared_tier"])

    def test_untagged_caller_of_entry_or_l0_leaf_flags_both(self) -> None:
        for tag in ("[entry]", "[L0]"):
            with self.subTest(tag=tag):
                source = (
                    "def helper(value: int) -> int:\n"
                    "    return outer(value) + 1\n\n"
                    f"# {tag} Outer\n"
                    "def outer(value: int) -> int:\n"
                    "    return value + 1\n"
                )
                found = sorted(
                    (item.line, item.category, item.level)
                    for item in check_source(source, "caller.py")
                )
                self.assertEqual(
                    found,
                    [(1, "l0-caller", "warn"), (5, "tier-tag", "block")],
                )

    def test_outline_and_xray_render_entry_and_dash_with_json_l0_and_null(self) -> None:
        source = (
            "# [entry] First\n"
            "def first(value: int) -> int:\n    return second(value) + leaf(value)\n\n"
            "# [L0] Second\n"
            "def second(value: int) -> int:\n    return value + 1\n\n"
            "def leaf(value: int) -> int:\n    return value * 2\n"
        )
        parsed = parse(source, "app.py")
        outline_text = render_outline_text(parsed)
        self.assertIn("  [entry] first ", outline_text)
        self.assertIn("  [entry] second ", outline_text)
        self.assertIn("  [-] leaf ", outline_text)

        xray_text = format_xray_text([xray_payload(parsed)])
        self.assertIn("    [entry] first ", xray_text)
        self.assertIn("    [entry] second ", xray_text)
        self.assertIn("    [-] leaf ", xray_text)

        rows = outline_source(source, "app.py")
        self.assertEqual([row["declared_tier"] for row in rows], ["L0", "L0", None])


class RetiredRequireTierTagsTests(GitRepoCase):
    def _run_cli(self, *argv: str, home: Path | None = None) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        patch = mock.patch.dict(os.environ, {"HOME": str(home or self.tmp)})
        with patch, contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main_entry(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_require_tier_tags_ignored_in_all_toml_tables(self) -> None:
        configs = (
            "require_tier_tags = true\n",
            "[thresholds]\nrequire_tier_tags = true\n",
            '[[overrides]]\npaths = ["src/**"]\n[overrides.thresholds]\nrequire_tier_tags = true\n',
        )
        source = (
            "def top(value: int) -> int:\n    return leaf(value) + 1\n\n"
            "def leaf(value: int) -> int:\n    return value + 1\n"
        )
        for toml_text in configs:
            with self.subTest(toml=toml_text):
                cfg, error = load_config_from_toml(toml_text, str(self.root))
                self.assertIsNone(error)
                self.assertEqual(check_source(source, "src/app.py", toml_text), [])
                self.assertIsNotNone(cfg)

    def test_config_set_rejects_and_config_reset_drops_require_tier_tags(self) -> None:
        for original in (
            "require_tier_tags = true\nexclude_dirs = []\n",
            "[thresholds]\nrequire_tier_tags = true\nmax_complexity = 15\n",
            (
                '[[overrides]]\npaths = ["src/**"]\n[overrides.thresholds]\n'
                "require_tier_tags = true\nmax_complexity = 12\n\n"
                '[[overrides]]\npaths = ["api/**"]\n[overrides.thresholds]\n'
                "require_tier_tags = false\n"
            ),
            (
                "require_tier_tags = true\n\n"
                "[thresholds]\nrequire_tier_tags = false\nmax_complexity = 15\n\n"
                '[[overrides]]\npaths = ["src/**"]\n[overrides.thresholds]\n'
                "require_tier_tags = true\n"
            ),
        ):
            with self.subTest(original=original):
                toml = self.write("topdown.toml", original)
                code, _out, err = self._run_cli(
                    "config", "set", "require_tier_tags", "true", "--config", str(toml)
                )
                self.assertEqual(code, 2)
                self.assertIn("require_tier_tags", err)
                self.assertEqual(toml.read_text(encoding="utf-8"), original)

                reset_code, _out, reset_err = self._run_cli(
                    "config", "reset", "require_tier_tags", "--config", str(toml)
                )
                self.assertEqual(reset_code, 0, reset_err)
                self.assertNotIn("require_tier_tags", toml.read_text(encoding="utf-8"))

        inline = "thresholds = { require_tier_tags = true, max_complexity = 15 }\n"
        inline_toml = self.write("topdown.toml", inline)
        bad_code, _out, bad_err = self._run_cli(
            "config", "reset", "require_tier_tags", "--config", str(inline_toml)
        )
        self.assertEqual(bad_code, 2)
        self.assertIn("require_tier_tags", bad_err)
        self.assertEqual(inline_toml.read_text(encoding="utf-8"), inline)

    def test_cli_deprecated_tier_flags_are_noops_on_init_and_setup(self) -> None:
        for flag in ("--tier-tags", "--no-tier-tags"):
            self._check_deprecated_flag_noop(flag)

    def _check_deprecated_flag_noop(self, flag: str) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            home = root / "home"
            home.mkdir()
            (root / "app.py").write_text("def run() -> int:\n    return 1\n", encoding="utf-8")
            with self.subTest(cmd="setup", flag=flag):
                code, _out, err = self._run_cli(
                    "setup",
                    str(root),
                    "--yes",
                    "--agent",
                    "claude",
                    flag,
                    "--home",
                    str(home),
                    home=home,
                )
                self.assertEqual(code, 0, err)
                self.assertIn(REMOVED_NOTICE, err)
                self.assertFalse((root / "topdown.toml").exists())

            with self.subTest(cmd="init", flag=flag):
                sub = root / f"init_{flag.lstrip('-')}"
                sub.mkdir()
                (sub / "app.py").write_text("def run() -> int:\n    return 1\n", encoding="utf-8")
                code, _out, err = self._run_cli(
                    "init", str(sub), "--yes", "--no-hooks", flag, "--home", str(home), home=home
                )
                self.assertEqual(code, 0, err)
                self.assertIn(REMOVED_NOTICE, err)
                self.assertNotIn(
                    "require_tier_tags", (sub / "topdown.toml").read_text(encoding="utf-8")
                )

    def test_deprecation_notice_across_commands_text_only(self) -> None:
        self.write("topdown.toml", "[thresholds]\nrequire_tier_tags = true\n")
        self.write("mod.py", "def ok(value: int) -> int:\n    return value\n")
        self.commit_all()
        state_file = self.root / ".topdown" / "tier-tag-notice-hash"
        cwd = mock.patch("pathlib.Path.cwd", return_value=self.root)
        home = mock.patch("pathlib.Path.home", return_value=self.tmp)
        with cwd, home:
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                run_check(CheckOptions(paths=(self.root / "mod.py",)))
            self.assertIn(REMOVED_NOTICE, err.getvalue())
            self.assertNotIn(REMOVED_NOTICE, out.getvalue())

            json_out, json_err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(json_out), contextlib.redirect_stderr(json_err):
                run_check(CheckOptions(paths=(self.root / "mod.py",), as_json=True))
            json.loads(json_out.getvalue())
            self.assertNotIn(REMOVED_NOTICE, json_out.getvalue())
            self.assertNotIn(REMOVED_NOTICE, json_err.getvalue())

            state_file.unlink(missing_ok=True)
            audit_out, audit_err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(audit_out), contextlib.redirect_stderr(audit_err):
                run_audit("HEAD", self.root, False)
            self.assertIn(REMOVED_NOTICE, audit_err.getvalue())

            state_file.unlink(missing_ok=True)
            cfg_out, doc_out, hook_out = io.StringIO(), io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(cfg_out):
                run_config("show")
            state_file.unlink(missing_ok=True)
            with (
                mock.patch("topdown.shell.doctor.check_grammars", return_value=[]),
                contextlib.redirect_stdout(doc_out),
            ):
                run_doctor()
            state_file.unlink(missing_ok=True)
            with contextlib.redirect_stdout(hook_out):
                run_session_start_hook(json.dumps({"cwd": str(self.root)}))
            for text in (cfg_out.getvalue(), doc_out.getvalue(), hook_out.getvalue()):
                self.assertIn(REMOVED_NOTICE, text)

            state_file.unlink(missing_ok=True)
            report_text = setup_report(
                {"files": []}, SetupOptions(target_dir=self.root, home_dir=self.tmp)
            )
            self.assertIn(REMOVED_NOTICE, report_text)

    def test_audit_removal_or_flip_is_never_loosening(self) -> None:
        old_true = load_config_from_toml("[thresholds]\nrequire_tier_tags = true\n", "/repo")[0]
        new_false = load_config_from_toml("[thresholds]\nrequire_tier_tags = false\n", "/repo")[0]
        new_clean = load_config_from_toml("", "/repo")[0]
        self.assertEqual(config_moves(old_true, new_false, None, None), [])
        self.assertEqual(config_moves(old_true, new_clean, None, None), [])


MULTILANG_ENTRY_CASES: tuple[tuple[str, str, str, str], ...] = (
    (
        "c",
        (
            "int step(int count);\n"
            "// [entry] Start\n"
            "int run_job(int count) {\n"
            "    return step(count) + step(count + 2);\n}\n"
            "int step(int count) {\n    return count + 1;\n}\n"
        ),
        (
            "int step(int count);\n"
            "int run_job(int count) {\n"
            "    return step(count) + step(count + 2);\n}\n"
            "// [entry] Leaf\n"
            "int step(int count) {\n    return count + 1;\n}\n"
        ),
        "// [L1] Old\nint run_job(int count) {\n    return count + 1;\n}\n",
    ),
    (
        "zig",
        (
            "/// [entry]: Start\n"
            "pub fn run_job(count: i32) i32 {\n"
            "    return step(count) + step(count + 2);\n}\n"
            "fn step(count: i32) i32 {\n    return count + 1;\n}\n"
        ),
        (
            "pub fn run_job(count: i32) i32 {\n"
            "    return step(count) + step(count + 2);\n}\n"
            "/// [entry] Leaf\nfn step(count: i32) i32 {\n    return count + 1;\n}\n"
        ),
        "/// [L1] Old\npub fn run_job(count: i32) i32 {\n    return count + 1;\n}\n",
    ),
    (
        "js",
        (
            "// [entry] Start\n"
            "export function runJob(count) {\n"
            "  return step(count) + step(count + 2);\n}\n"
            "function step(count) {\n  return count + 1;\n}\n"
        ),
        (
            "export function runJob(count) {\n"
            "  return step(count) + step(count + 2);\n}\n"
            "// [entry] Leaf\nfunction step(count) {\n  return count + 1;\n}\n"
        ),
        "// [ENTRY] Bad\nexport function runJob(count) {\n  return count + 1;\n}\n",
    ),
    (
        "ts",
        (
            "// [entry] Start\n"
            "export function runJob(count: number): number {\n"
            "  return step(count) + step(count + 2);\n}\n"
            "function step(count: number): number {\n  return count + 1;\n}\n"
        ),
        (
            "export function runJob(count: number): number {\n"
            "  return step(count) + step(count + 2);\n}\n"
            "// [entry] Leaf\n"
            "function step(count: number): number {\n  return count + 1;\n}\n"
        ),
        "// [Entry] Bad\nexport function runJob(count: number): number {\n  return count + 1;\n}\n",
    ),
    (
        "svelte",
        (
            '<script lang="ts">\n  // [entry] Handle\n'
            "  export function runJob(count: number): number {\n"
            "    return step(count) + step(count + 2);\n  }\n"
            "  function step(count: number): number {\n    return count + 1;\n  }\n</script>\n"
        ),
        (
            '<script lang="ts">\n'
            "  export function runJob(count: number): number {\n"
            "    return step(count) + step(count + 2);\n  }\n"
            "  // [entry] Misplaced\n"
            "  function step(count: number): number {\n    return count + 1;\n  }\n</script>\n"
        ),
        (
            '<script lang="ts">\n  // [L1] Old\n'
            "  export function runJob(count: number): number {\n"
            "    return count + 1;\n  }\n</script>\n"
        ),
    ),
    (
        "rs",
        (
            "/// [entry] Start\n"
            "pub fn run_job(count: i32) -> i32 {\n"
            "    step(count) + step(count + 2)\n}\n"
            "fn step(count: i32) -> i32 {\n    count + 1\n}\n"
        ),
        (
            "pub fn run_job(count: i32) -> i32 {\n"
            "    step(count) + step(count + 2)\n}\n"
            "/// [entry] Leaf\nfn step(count: i32) -> i32 {\n    count + 1\n}\n"
        ),
        "/// [L1]: Old\npub fn run_job(count: i32) -> i32 {\n    count + 1\n}\n",
    ),
    (
        "swift",
        (
            "/// [entry] Start\n"
            "func runJob(_ count: Int) -> Int {\n"
            "    return step(count) + step(count + 2)\n}\n"
            "func step(_ count: Int) -> Int {\n    return count + 1\n}\n"
        ),
        (
            "func runJob(_ count: Int) -> Int {\n"
            "    return step(count) + step(count + 2)\n}\n"
            "/// [entry] Leaf\nfunc step(_ count: Int) -> Int {\n    return count + 1\n}\n"
        ),
        "/// [T0] Bad\nfunc runJob(_ count: Int) -> Int {\n    return count + 1\n}\n",
    ),
    (
        "go",
        (
            "package mod\n\n// [entry] Start\nfunc RunJob(count int) int {\n"
            "\treturn step(count) + step(count + 2)\n}\n\n"
            "func step(count int) int {\n\treturn count + 1\n}\n"
        ),
        (
            "package mod\n\nfunc RunJob(count int) int {\n"
            "\treturn step(count) + step(count + 2)\n}\n\n"
            "// [entry] Leaf\nfunc step(count int) int {\n\treturn count + 1\n}\n"
        ),
        "package mod\n\n// [L2] Old\nfunc RunJob(count int) int {\n\treturn count + 1\n}\n",
    ),
)


class CrossLanguageEntryTagTests(unittest.TestCase):
    def test_entry_misplaced_and_lookalike_across_languages(self) -> None:
        for ext, clean_src, misplaced_src, lookalike_src in MULTILANG_ENTRY_CASES:
            path = f"sample.{ext}"
            with self.subTest(ext=ext):
                self.assertEqual(check_source(clean_src, path), [])
                bad_cats = {
                    (item.rule, item.category)
                    for item in check_source(misplaced_src, path)
                    if item.rule == "CANON-01"
                }
                self.assertEqual(bad_cats, {("CANON-01", "l0-caller"), ("CANON-01", "tier-tag")})
                look_cats = [
                    (item.category, item.level) for item in check_source(lookalike_src, path)
                ]
                self.assertEqual(look_cats, [("tag-lookalike", "warn")])

    def test_colon_and_padding_tags_and_class_members_end_to_end(self) -> None:
        colon_src = "# [entry]: Entry\ndef run_top(value: int) -> int:\n    return value + 1\n"
        self.assertEqual(check_source(colon_src, "colon.py"), [])
        self.assertEqual(outline_source(colon_src, "colon.py")[0]["declared_tier"], "L0")

        member_clean = (
            "class Service:\n"
            "    # [entry] Handle request\n"
            "    def handle(self, value: int) -> int:\n"
            "        return self._step(value) + self._step(value + 2)\n\n"
            "    def _step(self, value: int) -> int:\n"
            "        return value + 1\n"
        )
        self.assertEqual(check_source(member_clean, "svc.py"), [])

        member_bad = (
            "class Service:\n"
            "    def handle(self, value: int) -> int:\n"
            "        return self._step(value) + self._step(value + 2)\n\n"
            "    # [entry] Misplaced method\n"
            "    def _step(self, value: int) -> int:\n"
            "        return value + 1\n"
        )
        bad_cats = {(item.rule, item.category) for item in check_source(member_bad, "svc_bad.py")}
        self.assertEqual(bad_cats, {("CANON-01", "l0-caller"), ("CANON-01", "tier-tag")})

        member_lookalike = (
            "class Service:\n"
            "    # [L1] Lookalike on method\n"
            "    def handle(self, value: int) -> int:\n"
            "        return value + 1\n"
        )
        self.assertEqual(
            [(item.category, item.level) for item in check_source(member_lookalike, "look_cls.py")],
            [("tag-lookalike", "warn")],
        )


if __name__ == "__main__":
    unittest.main()
