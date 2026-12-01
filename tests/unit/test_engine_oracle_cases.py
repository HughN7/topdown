import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT_DIR))

HAS_TREE_SITTER = (
    importlib.util.find_spec("tree_sitter") is not None
    and importlib.util.find_spec("tree_sitter_language_pack") is not None
)


from ._oracle import (  # noqa: E402
    BoundaryConfig,
    load_boundary_config,
    outline_source,
    parse,
)


@unittest.skipUnless(HAS_TREE_SITTER, "Optional tree-sitter engine dependencies not installed")
class TestUniversalEngine(unittest.TestCase):
    def test_outline_fixture_names_tiers_and_text(self) -> None:

        ts_after = (ROOT_DIR / "examples" / "fixtures" / "ts_after.ts").read_text(encoding="utf-8")
        outline_entries = outline_source(ts_after, "ts_after.ts")
        self.assertEqual(
            [e["name"] for e in outline_entries],
            [
                "processPayoutBatch",
                "settleEligiblePayouts",
                "calculateFeeCents",
                "formatCentsUsd",
            ],
        )
        self.assertEqual(outline_entries[0]["declared_tier"], "L0")
        self.assertEqual(outline_entries[0]["valid_tiers"], ["L0"])

        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "topdown",
                "--outline",
                str(ROOT_DIR / "examples" / "fixtures" / "python_after.py"),
            ],
            cwd=str(ROOT_DIR),
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        self.assertIn(
            "[L0] process_payout_batch (L37-L55, 19L) -> format_cents_usd, settle_eligible_payouts",
            proc.stdout,
        )

    def test_ts_const_arrow_outline_rows(self) -> None:
        arrows_out_of_order = (
            "// [L3] Leaf defined above caller\n"
            "const formatScore = (score: number): string => {\n"
            "  return `${score}pts`;\n"
            "};\n\n"
            "// [L0] Orchestrator\n"
            "export const\n"
            "  renderScore = (score: number): string => {\n"
            "    return formatScore(score);\n"
            "  };\n"
        )

        outline = outline_source(arrows_out_of_order, "arrows.ts")
        self.assertEqual([row["name"] for row in outline], ["formatScore", "renderScore"])
        self.assertEqual(outline[1]["start_line"], 8)
        self.assertEqual(outline[1]["declared_tier"], "L0")
        self.assertEqual(outline[1]["callees"], ["formatScore"])
        self.assertEqual(outline[0]["callers"], ["renderScore"])

        js_arrow_clean = (
            "// [L0] Entry\n"
            "export const runTask = (items) => {\n"
            "  return items.map((val) => val + 1);\n"
            "};\n"
        )

        self.assertEqual(
            [row["name"] for row in outline_source(js_arrow_clean, "clean.mjs")], ["runTask"]
        )

    def test_python_outline_rows_for_overloads_and_decorators(self) -> None:
        overloaded = (
            "import typing\n"
            "from typing import overload\n\n"
            "# [L0] Orchestrator\n"
            "def run_pipeline(raw_value: str) -> str:\n"
            "    return parse_value(raw_value.strip())\n\n"
            "# [L3] Leaf parser\n"
            '# topdown-ignore(CANON-05, reason="legacy overloaded branch")\n'
            "@overload\n"
            "def parse_value(val: int, flag_a: bool, flag_b: bool, flag_c: bool) -> int: ...\n"
            "@typing.overload\n"
            "def parse_value(val: str, flag_a: bool, flag_b: bool, flag_c: bool) -> str: ...\n"
            "def "
            "parse_value(val: "
            "int "
            "| "
            "str, "
            "flag_a: bool = False, flag_b: bool = False, flag_c: bool = False) -> int | str:\n"
            "    if flag_a:\n"
            "        if flag_b:\n"
            "            if flag_c:\n"
            "                return val\n"
            "    return val\n\n"
            "class Formatter:\n"
            '    # topdown-ignore(CANON-05, reason="legacy method overload")\n'
            "    @overload\n"
            "    def format_cell(self, raw: int, f1: bool, f2: bool, f3: bool) -> str: ...\n"
            "    @typing.overload\n"
            "    def format_cell(self, raw: str, f1: bool, f2: bool, f3: bool) -> str: ...\n"
            " "
            " "
            " "
            " "
            "def "
            "format_cell(self, "
            "raw: int | str, f1: bool = False, f2: bool = False, f3: bool = False) -> str:\n"
            "        if f1:\n"
            "            if f2:\n"
            "                if f3:\n"
            "                    return str(raw)\n"
            "        return str(raw)\n"
        )

        outline = outline_source(overloaded, "ov.py")
        self.assertEqual([entry["name"] for entry in outline], ["run_pipeline", "parse_value"])
        self.assertEqual(outline[1]["declared_tier"], "L3")

        non_contiguous = (
            "from typing import overload\n\n"
            "# [L3] Interrupted header\n"
            "@overload\n"
            "def parse_value(val: int) -> int: ...\n\n"
            "SENTINEL = 1\n\n"
            "def parse_value(val: int | str) -> int | str:\n"
            "    return val\n"
        )
        nc_outline = outline_source(non_contiguous, "ov_nc.py")
        self.assertIsNone(nc_outline[0]["declared_tier"])

        decorator_calls_excluded = (
            "# [L3] Decorator factory\n"
            "def make_decorator(config: dict[str, str]):\n"
            "    return lambda fn: fn if config else fn\n\n"
            "# [L3] Config builder\n"
            "def build_config() -> dict[str, str]:\n"
            '    return {"mode": "strict"}\n\n'
            "# [L3] Type factory\n"
            "def make_type() -> type[str]:\n"
            "    return str\n\n"
            "# [L0] Orchestrator\n"
            "@make_decorator(build_config())\n"
            "def run_handler(\n"
            "    raw_text: make_type(),\n"
            "    suffix: str = default_suffix(),\n"
            "    *,\n"
            "    prefix: str = default_prefix(),\n"
            ") -> make_type():\n"
            "    return prefix + finish_task(raw_text) + suffix\n\n"
            "# [L3] Leaf\n"
            "@make_decorator(build_config())\n"
            "def finish_task(raw_text: make_type()) -> make_type():\n"
            "    return raw_text.strip()\n\n"
            "# [L3] Default suffix\n"
            "def default_suffix() -> str:\n"
            '    return "!"\n\n'
            "# [L3] Default prefix\n"
            "def default_prefix() -> str:\n"
            '    return ">"\n'
        )
        dec_outline = outline_source(decorator_calls_excluded, "dec_calls.py")
        handler_row = next(row for row in dec_outline if row["name"] == "run_handler")
        finish_row = next(row for row in dec_outline if row["name"] == "finish_task")
        self.assertEqual(
            handler_row["callees"], ["default_prefix", "default_suffix", "finish_task"]
        )
        self.assertEqual(finish_row["callees"], [])

    def test_outline_dup_names_and_swift_outline_json(self) -> None:
        dup_names_py = (
            "# [L0] Entrypoint\n"
            "def run_job(amount_cents: int) -> int:\n"
            "    return render_value(amount_cents + 1)\n\n"
            "# [L1] First variant\n"
            "def render_value(amount_cents: int) -> int:\n"
            "    return double_amount(amount_cents) + 1\n\n"
            "# [L3] Second variant\n"
            "def render_value(amount_cents: int) -> int:\n"
            "    return amount_cents + 1\n\n"
            "# [L3] Leaf\n"
            "def double_amount(amount_cents: int) -> int:\n"
            "    return amount_cents * 2\n"
        )

        dup_outline = outline_source(dup_names_py, "dup_names.py")
        self.assertEqual(len(dup_outline), 4)
        self.assertEqual(dup_outline[0]["callees"], ["render_value"])
        self.assertEqual(dup_outline[1]["declared_tier"], "L1")
        self.assertEqual(dup_outline[1]["callers"], ["run_job"])
        self.assertEqual(dup_outline[1]["callees"], ["double_amount"])
        self.assertEqual(dup_outline[2]["declared_tier"], "L3")
        self.assertEqual(dup_outline[2]["callers"], ["run_job"])
        self.assertEqual(dup_outline[2]["callees"], [])
        self.assertEqual(dup_outline[3]["callers"], ["render_value"])

        with tempfile.TemporaryDirectory() as tmp_dir:
            sample_swift = Path(tmp_dir) / "sample.swift"
            sample_swift.write_text(
                "// [L0] Adapter Entrypoint\n"
                "func runAdapter(rawText: String) -> String {\n"
                "    return writeLog(rawText: rawText + rawText)\n"
                "}\n"
                "// [L0] Adapter Leaf\n"
                "func writeLog(rawText: String) -> String {\n"
                "    return rawText\n"
                "}\n",
                encoding="utf-8",
            )
            proc = subprocess.run(
                [sys.executable, "-m", "topdown", "--outline", "--json", str(sample_swift)],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload[0]["functions"][0]["declared_tier"], "L0")
            self.assertEqual(payload[0]["functions"][0]["valid_tiers"], ["L0"])
            self.assertEqual(payload[0]["functions"][1]["callers"], ["runAdapter"])
            self.assertEqual(payload[0]["functions"][1]["valid_tiers"], ["L0", "L1", "L2", "L3"])

    def test_load_boundary_config_top_level_tier_tags_and_bad_bool(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            (root / "topdown.toml").write_text("require_tier_tags = false\n", encoding="utf-8")
            cfg, err = load_boundary_config(root, None)
            self.assertIsNone(err)
            self.assertIsInstance(cfg, BoundaryConfig)
            assert cfg is not None
            self.assertFalse(cfg.require_tier_tags)
            self.assertEqual(cfg.pure_dirs, ())
            self.assertEqual(cfg.exclude_dirs, ())

            bad_toml = root / "bad.toml"
            bad_toml.write_text('require_tier_tags = "false"\n', encoding="utf-8")
            bad_cfg, bad_err = load_boundary_config(root, bad_toml)
            self.assertIsNone(bad_cfg)
            self.assertIsNotNone(bad_err)
            assert bad_err is not None
            self.assertIn("bool", bad_err)

    def test_coverage_summary_text_helper(self) -> None:
        from topdown.core.report.coverage import CoverageStats, format_coverage_summary

        self.assertIn(
            "1 "
            "checked "
            "(1 "
            "partial: "
            "svelte-script-only: "
            "markup/CSS/runes not analyzed), 2 excluded, 1 unsupported (.md), 3 violations",
            format_coverage_summary(
                CoverageStats(
                    files_checked=1,
                    files_partial=1,
                    partial_scopes=("svelte-script-only: markup/CSS/runes not analyzed",),
                    files_excluded=2,
                    files_unsupported=1,
                    unsupported_extensions=(".md",),
                ),
                violation_count=3,
            ),
        )

    def test_violation_defaults_directive_parsing_and_rendering(self) -> None:
        import io
        from unittest import mock

        from topdown.core.models import Violation, format_rule_label
        from topdown.core.report.coverage import CoverageStats
        from topdown.core.report.receipt import ReceiptStats, format_verification_receipt
        from topdown.shell.check_output import emit_violations

        default_v = Violation("app.py", 1, "CANON-01", "msg")
        self.assertEqual((default_v.category, default_v.confidence), (None, "structural"))
        categorized_v = Violation(
            "app.py", 4, "CANON-03", "arity msg", category="arity", confidence="review-candidate"
        )
        self.assertEqual(
            (categorized_v.category, categorized_v.confidence), ("arity", "review-candidate")
        )
        self.assertEqual(format_rule_label("CANON-01"), "[CANON-01]")
        self.assertEqual(format_rule_label("CANON-01", None), "[CANON-01]")
        self.assertEqual(format_rule_label("CANON-03", "tuple-width"), "[CANON-03/tuple-width]")

        source = (
            '# topdown-ignore(CANON-03/arity, reason="preserve CANON-03/tuple-width for tests")\n'
            "def waived_arity() -> None:\n"
            "    pass\n\n"
            '# topdown-ignore(CANON-03/bogus, reason="unknown category for tests")\n'
            "def bogus_waiver() -> None:\n"
            "    pass\n\n"
            '# topdown-ignore(CANON-03, reason="rule-level waiver for tests")\n'
            "def rule_waiver() -> None:\n"
            "    pass\n\n"
            '# topdown-ignore(reason="wildcard for tests")\n'
            "def wildcard_waiver() -> None:\n"
            "    pass\n\n"
            "# topdown-ignore(CANON-03/arity)\n"
            "def missing_reason() -> None:\n"
            "    pass\n"
        )
        (block,) = parse(source, "app.py").blocks
        directives = block.directives
        self.assertEqual(directives[1].rules, frozenset({"CANON-03/arity"}))
        self.assertFalse(directives[1].is_wildcard)
        self.assertEqual(directives[5].rules, frozenset({"CANON-03/bogus"}))
        self.assertFalse(directives[5].is_wildcard)
        self.assertTrue(directives[13].is_wildcard)

        tuple_v = Violation(
            "app.py", 2, "CANON-03", "tuple", category="tuple-width", confidence="structural"
        )

        stdout_buf = io.StringIO()
        stderr_buf = io.StringIO()
        sample_viols = [default_v, tuple_v]
        coverage = CoverageStats(1, 0, (), 0, 0, ())
        with (
            mock.patch.object(sys, "stdout", stdout_buf),
            mock.patch.object(sys, "stderr", stderr_buf),
        ):
            emit_violations(sample_viols, coverage, as_json=False)
        text_out = stdout_buf.getvalue()
        self.assertIn("app.py:1: [CANON-01] msg", text_out)
        self.assertIn("app.py:2: [CANON-03/tuple-width] tuple", text_out)

        json_buf = io.StringIO()
        with mock.patch.object(sys, "stdout", json_buf):
            emit_violations(sample_viols, coverage, as_json=True)
        json_data = json.loads(json_buf.getvalue())
        self.assertEqual(json_data["violations"][0]["category"], None)
        self.assertEqual(json_data["violations"][0]["confidence"], "structural")
        self.assertEqual(json_data["violations"][1]["category"], "tuple-width")
        self.assertEqual(json_data["violations"][1]["confidence"], "structural")

        receipt_text = format_verification_receipt(
            ReceiptStats(1, 0, False, 0, coverage), [tuple_v]
        )
        self.assertIn("- block app.py:2: [CANON-03/tuple-width] tuple", receipt_text)

    def test_load_boundary_config_boundaries_table_and_bad_bool(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            (root / "topdown.toml").write_text(
                "[boundaries]\nrequire_tier_tags = false\n",
                encoding="utf-8",
            )
            cfg, err = load_boundary_config(root, None)
            self.assertIsNone(err)
            self.assertIsInstance(cfg, BoundaryConfig)
            assert cfg is not None
            self.assertFalse(cfg.require_tier_tags)

            bad_toml = root / "bad_boundaries.toml"
            bad_toml.write_text('[boundaries]\nrequire_tier_tags = "false"\n', encoding="utf-8")
            bad_cfg, bad_err = load_boundary_config(root, bad_toml)
            self.assertIsNone(bad_cfg)
            self.assertIsNotNone(bad_err)
            assert bad_err is not None
            self.assertIn("bool", bad_err)

    def test_malformed_and_valid_category_tokens_parse_directives(self) -> None:
        malformed_tokens = (
            "CANON-03/tuple_width",
            "CANON-03/TupleWidth",
            "CANON-03/arity/extra",
            "CANON-03/",
            "CANON-03-foo",
        )
        for token in malformed_tokens:
            src = (
                f'# topdown-ignore({token}, reason="malformed token for tests")\n'
                "def keep_tuple() -> tuple[int, int, int, int]:\n"
                "    return (1, 2, 3, 4)\n"
            )
            (block,) = parse(src, "malformed.py").blocks
            self.assertEqual(block.directives[1].rules, frozenset(), msg=token)
            self.assertFalse(block.directives[1].is_wildcard, msg=token)

        valid_src = (
            '# topdown-ignore(CANON-03, CANON-03/tuple-width, reason="valid comma for tests")\n'
            "def waived_tuple() -> tuple[int, int, int, int]:\n"
            "    return (1, 2, 3, 4)\n\n"
            '# topdown-ignore(reason="valid space and paren", (CANON-03 CANON-03/tuple-width))\n'
            "def waived_space_paren() -> tuple[int, int, int, int]:\n"
            "    return (1, 2, 3, 4)\n"
        )
        (valid_block,) = parse(valid_src, "valid.py").blocks
        valid_directives = valid_block.directives
        self.assertEqual(valid_directives[1].rules, frozenset({"CANON-03", "CANON-03/tuple-width"}))
        self.assertFalse(valid_directives[1].is_wildcard)
        self.assertEqual(valid_directives[5].rules, frozenset({"CANON-03", "CANON-03/tuple-width"}))
        self.assertFalse(valid_directives[5].is_wildcard)

    def test_surface_classifier_helpers(self) -> None:
        from topdown.core.config import TopdownConfig
        from topdown.core.report.surface import (
            FileSurface,
            classify_verification_surface,
            collect_file_surface,
        )

        def surface_of(source: str, path: str) -> FileSurface:
            return collect_file_surface(parse(source, path), TopdownConfig())

        self.assertEqual(
            classify_verification_surface(()),
            ("Advisory", "0 source files matched; no executable surface changes analyzed"),
        )
        pure_l1_l2_py = (
            "# [L1] Pure workflow\n"
            "def compute_total(amount_cents: int) -> int:\n"
            "    return add_margin(amount_cents)\n\n"
            "# [L2] Pure rule\n"
            "def add_margin(amount_cents: int) -> int:\n"
            "    return amount_cents + 25\n"
        )
        explicit_l0_py = (
            "# [L0] CLI entrypoint\n"
            "def run_job(amount_cents: int) -> int:\n"
            "    return amount_cents + 1\n"
        )
        four_tier_untagged_py = (
            "def step_l0(val: int) -> int:\n    return step_l1(val)\n\n"
            "def step_l1(val: int) -> int:\n    return step_l2(val)\n\n"
            "def step_l2(val: int) -> int:\n    return step_l3(val)\n\n"
            "def step_l3(val: int) -> int:\n    return val + 1\n"
        )
        pure_surface = surface_of(pure_l1_l2_py, "domain/rules.py")
        self.assertEqual(pure_surface, FileSurface("domain/rules.py", False, False, False, False))
        self.assertEqual(
            classify_verification_surface((pure_surface,)),
            (
                "Advisory",
                "Pure "
                "L1-L3 "
                "unit/property tests match touched surface (0 L0/I/O/UI/shell files touched)",
            ),
        )
        self.assertTrue(surface_of(explicit_l0_py, "cli.py").has_l0_tag_or_entry)
        self.assertTrue(surface_of(four_tier_untagged_py, "chain.py").has_l0_tag_or_entry)

    def test_receipt_stats_default_surface_row(self) -> None:
        from topdown.core.report.coverage import CoverageStats
        from topdown.core.report.receipt import ReceiptStats, format_verification_receipt

        default_receipt = format_verification_receipt(
            ReceiptStats(0, 0, False, 0, CoverageStats(0, 0, (), 0, 0, ())), []
        )
        self.assertIn(
            "| **Verification Surface** | Advisory | 0 source files matched; "
            "no executable surface changes analyzed |",
            default_receipt,
        )

    def test_ui_and_io_surface_helpers(self) -> None:
        from topdown.core.config import TopdownConfig
        from topdown.core.report.surface import (
            UI_SURFACE_EXTENSIONS,
            FileSurface,
            classify_verification_surface,
            collect_file_surface,
        )

        def surface_of(source: str, path: str) -> FileSurface:
            return collect_file_surface(parse(source, path), TopdownConfig())

        self.assertEqual(set(UI_SURFACE_EXTENSIONS), {".svelte", ".tsx", ".jsx"})
        io_only_py = (
            "import httpx\n\n"
            "# [L1] Pure-tagged caller still importing I/O\n"
            "def load_quote(code: str) -> str:\n"
            "    return code\n"
        )
        self.assertTrue(surface_of(io_only_py, "client.py").has_io_import)
        tsx_surface = surface_of("export function Badge() { return null; }\n", "Badge.tsx")
        self.assertEqual(tsx_surface, FileSurface("Badge.tsx", False, False, True, False))
        self.assertEqual(
            classify_verification_surface((tsx_surface,)),
            (
                "Advisory",
                "Executable "
                "L0/UI/boundary "
                "run required (touched: 1 UI); compile-only or mocked I/O is INCONCLUSIVE",
            ),
        )

    def test_load_boundary_config_extra_io_imports_toml(self) -> None:
        with tempfile.TemporaryDirectory() as extra_dir:
            extra_root = Path(extra_dir).resolve()
            (extra_root / "topdown.toml").write_text(
                '[boundaries]\nextra_io_imports = ["stripe"]\n',
                encoding="utf-8",
            )

            cfg, err = load_boundary_config(extra_root, None)
            self.assertIsNone(err)
            self.assertIsInstance(cfg, BoundaryConfig)
            assert cfg is not None
            self.assertEqual(cfg.extra_io_imports, ("stripe",))
            self.assertTrue(cfg.use_default_io_imports)
            self.assertEqual(cfg.pure_dirs, ())
            self.assertEqual(cfg.shell_dirs, ())

    def test_load_boundary_config_use_default_io_imports_toml(self) -> None:
        with tempfile.TemporaryDirectory() as no_def_dir:
            no_def_root = Path(no_def_dir).resolve()
            (no_def_root / "topdown.toml").write_text(
                "[boundaries]\nuse_default_io_imports = false\n",
                encoding="utf-8",
            )

            no_def_cfg, no_def_err = load_boundary_config(no_def_root, None)
            self.assertIsNone(no_def_err)
            self.assertIsInstance(no_def_cfg, BoundaryConfig)
            assert no_def_cfg is not None
            self.assertFalse(no_def_cfg.use_default_io_imports)
            self.assertEqual(no_def_cfg.pure_dirs, ())
            self.assertEqual(no_def_cfg.extra_io_imports, ())

            bad_toml = no_def_root / "bad_use_defaults.toml"
            bad_toml.write_text(
                '[boundaries]\nuse_default_io_imports = "false"\n', encoding="utf-8"
            )
            bad_cfg, bad_err = load_boundary_config(no_def_root, bad_toml)
            self.assertIsNone(bad_cfg)
            self.assertIsNotNone(bad_err)
            assert bad_err is not None
            self.assertIn("use_default_io_imports", bad_err)
            self.assertIn("bool", bad_err)


if __name__ == "__main__":
    unittest.main()
