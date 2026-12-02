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


from topdown.core.rules.canon01_tiers import TIER_TAGS_OFF_HINT  # noqa: E402
from topdown.core.rules.llm08_dedup import DUPLICATE_LEAF_MESSAGE  # noqa: E402

from ._oracle import (  # noqa: E402
    BoundaryConfig,
    analyze_source,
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

        order_viols = [
            v
            for v in analyze_source(arrows_out_of_order, "arrows.ts")
            if v.rule == "CANON-01" and "defined above it" in v.message
        ]
        self.assertEqual(len(order_viols), 1)
        self.assertEqual(order_viols[0].line, 8)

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
        from topdown.core.report.coverage import (
            COVERAGE_DETAILS,
            EXTENSIONS_NOTE,
            FINDINGS_VIOLATIONS,
            PARTIAL_SCOPES_NOTE,
            CoverageStats,
            format_coverage_summary,
        )
        from topdown.core.specs import SVELTE_PARTIAL_SCOPE

        details = COVERAGE_DETAILS.format(
            checked=1,
            partial=PARTIAL_SCOPES_NOTE.format(count=1, scopes=SVELTE_PARTIAL_SCOPE),
            excluded=2,
            unsupported=1,
            ext=EXTENSIONS_NOTE.format(extensions=".md"),
        )
        self.assertIn(
            f"{details}, {FINDINGS_VIOLATIONS.format(count=3)}",
            format_coverage_summary(
                CoverageStats(
                    files_checked=1,
                    files_partial=1,
                    partial_scopes=(SVELTE_PARTIAL_SCOPE,),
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
        missing_reason = [
            v.line for v in analyze_source(source, "app.py") if v.category == "missing-reason"
        ]
        self.assertEqual(missing_reason, [17])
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
        self.assertIn(f"app.py:2: [CANON-03/tuple-width] {tuple_v.message}", text_out)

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
        self.assertIn(f"- block app.py:2: [CANON-03/tuple-width] {tuple_v.message}", receipt_text)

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
            SURFACE_EMPTY,
            SURFACE_PURE,
            FileSurface,
            classify_verification_surface,
            collect_file_surface,
        )

        def surface_of(source: str, path: str) -> FileSurface:
            return collect_file_surface(parse(source, path), TopdownConfig())

        self.assertEqual(
            classify_verification_surface(()),
            ("Advisory", SURFACE_EMPTY),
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
            ("Advisory", SURFACE_PURE),
        )
        self.assertTrue(surface_of(explicit_l0_py, "cli.py").has_l0_tag_or_entry)
        self.assertTrue(surface_of(four_tier_untagged_py, "chain.py").has_l0_tag_or_entry)

    def test_receipt_stats_default_surface_row(self) -> None:
        from topdown.core.report.coverage import CoverageStats
        from topdown.core.report.receipt import ReceiptStats, format_verification_receipt
        from topdown.core.report.surface import SURFACE_EMPTY

        default_receipt = format_verification_receipt(
            ReceiptStats(0, 0, False, 0, CoverageStats(0, 0, (), 0, 0, ())), []
        )
        self.assertIn(
            f"| **Verification Surface** | Advisory | {SURFACE_EMPTY} |",
            default_receipt,
        )

    def test_ui_and_io_surface_helpers(self) -> None:
        from topdown.core.config import TopdownConfig
        from topdown.core.report.surface import (
            SURFACE_REQUIRED,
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
            ("Advisory", SURFACE_REQUIRED.format(parts="1 UI")),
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

    def test_default_tier_signpost_line_lists_and_messages(self) -> None:
        py_missing = (
            "def orchestrate(amount_cents: int) -> int:\n"
            "    return apply_step(amount_cents + 1)\n\n"
            "def apply_step(amount_cents: int) -> int:\n"
            "    return format_cents(amount_cents) * 2\n\n"
            "def format_cents(amount_cents: int) -> int:\n"
            "    return amount_cents + 1\n"
        )
        py_viols = analyze_source(py_missing, "src/pipeline.py")
        self.assertEqual(
            [(viol.line, viol.rule) for viol in py_viols],
            [(1, "CANON-01"), (4, "CANON-01"), (7, "CANON-01")],
        )
        self.assertIn("# [L0]", py_viols[0].message)
        self.assertIn("[L0]", py_viols[0].message)
        self.assertIn("# [L1]", py_viols[1].message)
        self.assertIn("# [L2]", py_viols[2].message)
        self.assertIn("[L2]..[L3]", py_viols[2].message)
        self.assertIn(TIER_TAGS_OFF_HINT, py_viols[0].message)
        ts_missing = (
            "export function runJob(amount: number): number {\n"
            "  return addFee(amount + 1);\n"
            "}\n"
            "export function addFee(amount: number): number {\n"
            "  return amount + 10;\n"
            "}\n"
        )
        ts_viols = analyze_source(ts_missing, "src/job.ts")
        self.assertEqual(
            [(viol.line, viol.rule) for viol in ts_viols], [(1, "CANON-01"), (4, "CANON-01")]
        )
        self.assertTrue(all("// [L" in viol.message for viol in ts_viols))
        self.assertTrue(all(TIER_TAGS_OFF_HINT in viol.message for viol in ts_viols))
        partial_adapter = (
            "# [L0] Entrypoint\n"
            "def orchestrate(amount_cents: int) -> int:\n"
            "    return apply_step(amount_cents + 1)\n\n"
            "def apply_step(amount_cents: int) -> int:\n"
            "    return amount_cents + 1\n"
        )
        adapter_viols = analyze_source(partial_adapter, "src/partial_adapter.py")
        self.assertEqual([(viol.line, viol.rule) for viol in adapter_viols], [(5, "CANON-01")])
        self.assertIn("[L0]..[L3]", adapter_viols[0].message)
        partial_chain = (
            "# [L0] Entrypoint\n"
            "def orchestrate(amount_cents: int) -> int:\n"
            "    return apply_step(amount_cents + 1)\n\n"
            "def apply_step(amount_cents: int) -> int:\n"
            "    return format_cents(amount_cents) * 2\n\n"
            "# [L3] Leaf\n"
            "def format_cents(amount_cents: int) -> int:\n"
            "    return amount_cents + 1\n"
        )
        chain_viols = analyze_source(partial_chain, "src/partial_chain.py")
        self.assertEqual([(viol.line, viol.rule) for viol in chain_viols], [(5, "CANON-01")])
        self.assertIn("# [L1]", chain_viols[0].message)
        self.assertIn("[L1]..[L2]", chain_viols[0].message)
        multi_tier_dup_tag = (
            "# [L0] First\n"
            "# [L1] Conflicting\n"
            "def orchestrate(amount_cents: int) -> int:\n"
            "    return apply_step(amount_cents + 1)\n\n"
            "# [L3] Leaf\n"
            "def apply_step(amount_cents: int) -> int:\n"
            "    return amount_cents + 1\n"
        )
        dup_viols = analyze_source(multi_tier_dup_tag, "src/multi_dup.py")
        self.assertEqual([(viol.line, viol.rule) for viol in dup_viols], [(3, "CANON-01")])
        self.assertIn("multiple tier tags", dup_viols[0].message)
        self.assertNotIn("missing a tier signpost", dup_viols[0].message)
        out_of_order = (
            "def leaf_step(amount_cents: int) -> int:\n"
            "    return amount_cents + 1\n\n"
            "def caller_step(amount_cents: int) -> int:\n"
            "    return leaf_step(amount_cents + 1)\n"
        )
        ooo_viols = analyze_source(out_of_order, "src/bad.py", require_tier_tags=False)
        self.assertEqual(len(ooo_viols), 1)
        self.assertIn("defined above it", ooo_viols[0].message)

    def test_single_diagnostic_and_no_l4_chain_counts(self) -> None:
        l1_calling_l0 = (
            "// [L1] Pure workflow\n"
            "export function workflow(count: number): number {\n"
            "  return badLeaf(count);\n"
            "}\n"
            "// [L0] Invalid L0 below L1\n"
            "function badLeaf(count: number): number {\n"
            "  return count + 1;\n"
            "}\n"
        )
        single_diag = [v for v in analyze_source(l1_calling_l0, "inv.ts") if v.rule == "CANON-01"]
        self.assertEqual([v.line for v in single_diag], [6])
        no_l4_chain = (
            "// [L2] Start\n"
            "pub fn mid_step(count: i64) -> i64 {\n"
            "    sub_step(count)\n"
            "}\n"
            "// [L2] Mid\n"
            "fn sub_step(count: i64) -> i64 {\n"
            "    inner_leaf(count)\n"
            "}\n"
            "// [L2] End\n"
            "fn inner_leaf(count: i64) -> i64 {\n"
            "    count + 1\n"
            "}\n"
        )
        no_l4_viols = [v for v in analyze_source(no_l4_chain, "nol4.rs") if v.rule == "CANON-01"]
        self.assertTrue(no_l4_viols)
        self.assertEqual([v.message for v in no_l4_viols if "L4" in v.message], [])
        leaf_msgs = [v.message for v in no_l4_viols if v.line == 10]
        self.assertEqual(len(leaf_msgs), 1)
        self.assertIn("mid_step", leaf_msgs[0])
        self.assertIn("[L2]", leaf_msgs[0])

    def test_llm08_exact_counts_and_messages(self) -> None:
        py_dups = (
            "def normalize_alpha(raw_text: str, *, scale: int = 2) -> list[str]:\n"
            '    """First doc."""\n'
            "    cleaned = raw_text.strip()\n"
            "    tokens = [part.lower() for part in cleaned.split(',') if part]\n"
            "    try:\n"
            "        ordered = sorted(tokens, key=lambda entry: (len(entry), entry))\n"
            "    except ValueError as err:\n"
            "        return [str(err)]\n"
            "    return [f'{token}:{scale}' for token in ordered]\n\n"
            "def normalize_beta(input_str: str, *, factor: int = 2) -> list[str]:\n"
            '    """Different doc."""\n'
            "    trimmed = input_str.strip()\n"
            "    chunks = [chunk.lower() for chunk in trimmed.split(',') if chunk]\n"
            "    try:\n"
            "        ranked = sorted(chunks, key=lambda row: (len(row), row))\n"
            "    except ValueError as exc:\n"
            "        return [str(exc)]\n"
            "    return [f'{word}:{factor}' for word in ranked]\n"
        )
        py_viols = [v for v in analyze_source(py_dups, "dups.py") if v.rule == "LLM-08"]
        self.assertEqual([v.line for v in py_viols], [11])
        self.assertEqual(
            py_viols[0].message,
            DUPLICATE_LEAF_MESSAGE.format(
                name="normalize_beta", first_name="normalize_alpha", first_line=1
            ),
        )
        ts_dups = (
            "export function normalizeAlpha(rawText: string, rows: string[]): string[] {\n"
            "  const cleaned = rawText.trim();\n"
            "  const parts = cleaned.split(',');\n"
            "  const mapped = parts.map((entry) => entry.toLowerCase());\n"
            "  const [firstItem] = rows;\n"
            "  const combined = [...mapped, firstItem];\n"
            "  return combined.filter((token) => token.length > 0);\n"
            "}\n\n"
            "export const normalizeBeta = (inputStr: string, items: string[]): string[] => {\n"
            "  const trimmed = inputStr.trim();\n"
            "  const chunks = trimmed.split(',');\n"
            "  const lowered = chunks.map((row) => row.toLowerCase());\n"
            "  const [headEntry] = items;\n"
            "  const merged = [...lowered, headEntry];\n"
            "  return merged.filter((word) => word.length > 0);\n"
            "};\n"
        )
        ts_viols = [v for v in analyze_source(ts_dups, "dups.ts") if v.rule == "LLM-08"]
        self.assertEqual([v.line for v in ts_viols], [10])
        self.assertEqual(
            ts_viols[0].message,
            DUPLICATE_LEAF_MESSAGE.format(
                name="normalizeBeta", first_name="normalizeAlpha", first_line=1
            ),
        )
        js_single_param_arrow_dups = (
            "const singleAlpha = rawText => {\n"
            "  const stepOne = rawText.trim();\n"
            "  const stepTwo = stepOne.toLowerCase();\n"
            "  const stepThree = stepTwo.replace('-', '_');\n"
            "  const stepFour = stepThree.slice(1);\n"
            "  const stepFive = stepFour.toUpperCase();\n"
            "  return stepFive;\n"
            "};\n\n"
            "const singleBeta = inputVal => {\n"
            "  const partOne = inputVal.trim();\n"
            "  const partTwo = partOne.toLowerCase();\n"
            "  const partThree = partTwo.replace('-', '_');\n"
            "  const partFour = partThree.slice(1);\n"
            "  const partFive = partFour.toUpperCase();\n"
            "  return partFive;\n"
            "};\n"
        )
        js_viols = [
            v for v in analyze_source(js_single_param_arrow_dups, "arrow.js") if v.rule == "LLM-08"
        ]
        self.assertEqual(len(js_viols), 1)
        untagged_two_tier = (
            "# [L0] Entry\n"
            "def run_two_tier(first_text: str, second_text: str) -> tuple[str, str]:\n"
            "    return clean_alpha(first_text), clean_beta(second_text)\n\n"
            "def clean_alpha(raw_text: str) -> str:\n"
            "    step_one = raw_text.strip()\n"
            "    step_two = step_one.lower()\n"
            "    step_three = step_two.replace(' ', '_')\n"
            "    step_four = step_three.removeprefix('pre_')\n"
            "    step_five = step_four.removesuffix('_post')\n"
            "    return step_five\n\n"
            "def clean_beta(other_text: str) -> str:\n"
            "    step_one = other_text.strip()\n"
            "    step_two = step_one.lower()\n"
            "    step_three = step_two.replace(' ', '_')\n"
            "    step_four = step_three.removeprefix('pre_')\n"
            "    step_five = step_four.removesuffix('_post')\n"
            "    return step_five\n"
        )
        two_tier_viols = [
            v for v in analyze_source(untagged_two_tier, "two_tier.py") if v.rule == "LLM-08"
        ]
        self.assertEqual(len(two_tier_viols), 1)

    def test_deep_chain_count_and_module_size_counts(self) -> None:
        deep_chain_ts = (
            "export function f0(val: number): number { return f1(val); }\n"
            "function f1(val: number): number { return f2(val); }\n"
            "function f2(val: number): number { return f3(val); }\n"
            "function f3(val: number): number { return f4(val); }\n"
            "function f4(val: number): number { return val + 1; }\n"
        )
        deep_viols = [
            v
            for v in analyze_source(deep_chain_ts, "deep_chain.ts")
            if v.rule == "CANON-01" and "missing a tier signpost" in v.message
        ]
        self.assertEqual(len(deep_viols), 5, msg=str(deep_viols))
        for viol in deep_viols:
            self.assertIn("valid: none", viol.message)
            self.assertIn("flatten", viol.message.lower())
            self.assertIn("depth", viol.message.lower())
            self.assertNotIn("[L0]", viol.message)
        monolith = "\n".join(
            f"def fn_{idx}(value: int) -> int:\n"
            + "".join(f"    step_{step} = value + {step}\n" for step in range(28))
            + "    return value\n"
            for idx in range(16)
        )

        def file_target_hits(source, path):
            return [v for v in analyze_source(source, path) if v.rule == "CANON-01" and v.line == 1]

        self.assertEqual(len(file_target_hits(monolith, "src/big.py")), 1)
        self.assertEqual(len(file_target_hits(monolith, "tests/test_big.py")), 0)
        waived = '# topdown-ignore(CANON-01, reason="standalone CLI for tests")\n' + monolith
        self.assertEqual(len(file_target_hits(waived, "src/big.py")), 0)
        packed = (
            "def cramped(flag_a: bool, flag_b: bool) -> int:\n"
            "    first = 1; second = 2\n"
            "    pair = (1 if flag_a else 2, 3 if flag_b else 4)\n"
            "    return first + second + pair[0]\n"
        )
        packed_hits = [v for v in analyze_source(packed, "src/packed.py") if v.rule == "LLM-05"]
        self.assertEqual(len(packed_hits), 1, msg=str(packed_hits))
        go_packed = (
            "package sample\n\nfunc packed() int {\n    a := 1; b := 2\n    return a + b\n}\n"
        )
        go_hits = [v for v in analyze_source(go_packed, "src/packed.go") if v.rule == "LLM-05"]
        self.assertEqual(len(go_hits), 1)

    def test_category_routing_kept_list_is_exact(self) -> None:
        wide = "-> tuple[int, int, int, int]:\n    return (1, 2, 3, 4)\n"
        routed = (
            '# topdown-ignore(CANON-03/tuple-width, reason="category scoped for tests")\n'
            f"def waived_tuple() {wide}"
            '# topdown-ignore(CANON-03/arity, reason="wrong category for tests")\n'
            f"def wrong_category() {wide}"
            '# topdown-ignore(CANON-03/bogus, reason="unknown category for tests")\n'
            f"def bogus_category() {wide}"
            '# topdown-ignore(CANON-03, reason="rule level for tests")\n'
            f"def rule_level() {wide}"
            '# topdown-ignore(reason="wildcard for tests")\n'
            f"def wildcard() {wide}"
            "# topdown-ignore(CANON-03/tuple-width)\n"
            f"def no_reason() {wide}"
        )
        kept = [
            (v.line, v.rule, v.category)
            for v in analyze_source(routed, "routed.py", require_tier_tags=False)
        ]
        # Only the wrong-category (also stale), unknown-category, and reason-less waivers fail to
        # suppress; the wildcard and rule-level waivers cover every category.
        self.assertEqual(
            kept,
            [
                (4, "CANON-08", "stale-waiver"),
                (5, "CANON-03", "tuple-width"),
                (8, "CANON-03", "tuple-width"),
                (16, "CANON-08", "missing-reason"),
                (17, "CANON-03", "tuple-width"),
            ],
        )

    def test_canon03_type_category_lists_are_exact(self) -> None:
        py_types = (
            "def "
            "build_matrix(matrix: "
            "dict[str, dict[str, list[set[int]]]]) -> tuple[str, int, bool, float]:\n"
            "    return ('ok', len(matrix), True, 1.0)\n\n"
            '# topdown-ignore(CANON-03/tuple-width, reason="wire tuple for tests")\n'
            "def keep_deep(matrix: dict[str, dict[str, list[set[int]]]]) "
            "-> tuple[int, int, int, int]:\n"
            "    return (len(matrix), 2, 3, 4)\n"
        )
        py_viols = [v for v in analyze_source(py_types, "types_cat.py") if v.rule == "CANON-03"]
        self.assertEqual(
            [(v.line, v.category, v.confidence) for v in py_viols],
            [
                (1, "generic-depth", "structural"),
                (1, "tuple-width", "structural"),
                (5, "generic-depth", "structural"),
            ],
        )
        ts_types = (
            "export function badFn(matrix: "
            "Record<string, Map<string, Array<Set<number>>>>): [number, number, number, number] {\n"
            "  return [1, 2, 3, 4];\n"
            "}\n"
        )
        ts_viols = [v for v in analyze_source(ts_types, "types_cat.ts") if v.rule == "CANON-03"]
        self.assertEqual(
            [(v.line, v.category, v.confidence) for v in ts_viols],
            [(1, "generic-depth", "structural"), (1, "tuple-width", "structural")],
        )

    def test_canon03_nested_generic_types_and_wide_tuples_across_languages(self) -> None:

        samples = [
            (
                "types.py",
                "from typing import Optional\n\n"
                "DeepAlias = dict[tuple[tuple[str, int], tuple[str, int]], int]\n\n"
                "def bad_fn(\n"
                "    matrix: dict[str, dict[str, list[set[int]]]],\n"
                ") -> tuple[int, int, int, int]:\n"
                "    local_wide: tuple[str, int, bool, float] = ('a', 1, True, 2.0)\n"
                "    return (1, 2, 3, 4)\n\n"
                '# topdown-ignore(CANON-03, reason="wire format for tests")\n'
                "def waived_fn() -> tuple[int, int, int, int]:\n"
                "    return (1, 2, 3, 4)\n\n"
                "def clean_fn(items: Optional[dict[str, list[int]]]) -> list[tuple[str, int]]:\n"
                "    return []\n",
                3,
            ),
            (
                "types.ts",
                "type DeepAlias = Record<string, Map<string, Array<number>>>;\n\n"
                "export "
                "function "
                "badFn(matrix: "
                "Record<string, "
                "Map<string, Array<Set<number>>>>): [number, number, number, number] {\n"
                "  return [1, 2, 3, 4];\n"
                "}\n\n"
                "export "
                "async "
                "function "
                "cleanFn(items: "
                "Record<string, number[]>): Promise<Readonly<Record<string, number[]>>> {\n"
                "  type LocalRow = [number, number, number, number];\n"
                "  const castVal = items as [number, number, number, number];\n"
                "  return items;\n"
                "}\n",
                2,
            ),
            (
                "types.rs",
                "type WideAlias = (i32, i32, i32, i32);\n\n"
                "pub fn bad_fn(matrix: HashMap<String, Vec<Vec<Vec<i32>>>>) "
                "-> (i32, i32, i32, i32) {\n"
                "    (1, 2, 3, 4)\n"
                "}\n\n"
                "pub fn clean_fn(items: Result<Option<Vec<i32>>, String>) -> Option<Vec<i32>> {\n"
                "    None\n"
                "}\n",
                2,
            ),
            (
                "types.swift",
                "typealias WideAlias = (Int, Int, Int, Int)\n\n"
                "func "
                "badFn(matrix: Dictionary<String, Array<Array<Array<Int>>>>) "
                "-> (Int, Int, Int, Int) {\n"
                "    return (1, 2, 3, 4)\n"
                "}\n\n"
                "func cleanFn(items: [String: [Int]]?) -> Dictionary<String, Array<()>> {\n"
                "    typealias LocalRow = (Int, Int, Int, Int)\n"
                "    let built = Dictionary<String, Array<Array<Int>>>()\n"
                "    return [:]\n"
                "}\n",
                2,
            ),
            (
                "types.go",
                "package sample\n\n"
                "type DeepAlias = map[string]map[string][]int\n\n"
                "func badFn(matrix map[string]map[string][][]int) [][][][]int {\n"
                "    return nil\n"
                "}\n\n"
                "func cleanFn(items map[string][]int) []int {\n"
                "    _ = [2][2][2]int{}\n"
                "    return nil\n"
                "}\n",
                2,
            ),
        ]
        for filename, code, expected_count in samples:
            canon03 = [v for v in analyze_source(code, filename) if v.rule == "CANON-03"]
            self.assertEqual(len(canon03), expected_count, msg=f"{filename}: {canon03}")


if __name__ == "__main__":
    unittest.main()
