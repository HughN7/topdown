"""Pure local-import DAG, Tarjan, refactor-plan, outline, X-Ray, and receipt pins (no file I/O)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from tests.unit._oracle import parse, run_cli
from topdown.core.config import TopdownConfig, load_config_from_toml
from topdown.core.graph.local_imports import build_local_import_graph
from topdown.core.graph.plan_builder import (
    FileFacts,
    HotspotRow,
    PlanRequest,
    PlanScope,
    Workspace,
    build_refactor_plan_data,
)
from topdown.core.graph.tarjan import compute_tarjan_sccs
from topdown.core.ir.builder import build_parsed_file
from topdown.core.models import CcHotspot, ParsedFile, Violation
from topdown.core.report.coverage import (
    COVERAGE_DETAILS,
    FINDINGS_COUNTS,
    FINDINGS_VIOLATIONS,
    SCOPE_NOTE,
    STRUCTURAL_ONLY,
    SUMMARY_PREFIX,
    CoverageStats,
    FindingCounts,
    format_coverage_summary,
)
from topdown.core.report.outline import NO_FUNCTIONS_LINE, outline_payload, render_outline_text
from topdown.core.report.receipt import (
    BASELINE_ROW,
    BOUNDARY_PASS,
    BOUNDARY_SCOPE,
    HOTSPOT_ROW,
    STRUCTURAL_ROW,
    ReceiptStats,
    count_waivers,
    format_verification_receipt,
)
from topdown.core.report.refactor_plan_fmt import (
    CYCLES_HEADER,
    DEAD_CODE_HEADER,
    DEAD_CODE_NONE,
    EMPTY_QUEUE,
    format_refactor_plan_text,
)
from topdown.core.report.surface import SURFACE_EMPTY, collect_file_surface
from topdown.core.report.xray import PURE_LINE, format_xray_text, xray_payload

COVERAGE = CoverageStats(1, 0, (), 0, 0, ())


def _parse(files: dict[str, str]) -> tuple[ParsedFile, ...]:
    return tuple(build_parsed_file(src, rel, f"/abs/{rel}") for rel, src in files.items())


def _config(toml_text: str | None = None) -> TopdownConfig:
    cfg, err = load_config_from_toml(toml_text, "/repo")
    assert err is None
    return cfg


MULTI_LANG = {
    "pypkg/__init__.py": "",
    "pypkg/leaf.py": "def base() -> int:\n    return 1\n",
    "pypkg/cyc_a.py": "from . import cyc_b, leaf\n\ndef a() -> int:\n    return 1\n",
    "pypkg/cyc_b.py": "from pypkg.cyc_a import a\n\ndef b() -> int:\n    return 2\n",
    "pypkg/entry.py": "import pypkg.cyc_a\n\ndef run() -> int:\n    return 3\n",
    "src/lib/util.ts": "export function clean(val: string): string { return val.trim(); }\n",
    "src/App.svelte": (
        '<script lang="ts">\n  import { clean } from "$lib/util";\n'
        "  export function label(): string { return clean('ok'); }\n</script>\n<p>hi</p>\n"
    ),
    "rs_app/src/leaf.rs": "pub fn val() -> i32 { 1 }\n",
    "rs_app/src/mid.rs": "use crate::leaf::val;\npub fn mid_val() -> i32 { val() }\n",
    "rs_app/src/lib.rs": "mod leaf;\nmod mid;\nmod inline_ok { fn hidden() {} }\n",
    "go_app/internal/store/repo.go": "package store\nfunc Load() int { return 1 }\n",
    "go_app/internal/store/repo_test.go": "package store\n",
    "go_app/cmd/main.go": (
        'package main\nimport "example.com/demo/internal/store"\nfunc main() { _ = store.Load() }\n'
    ),
}


class TestLocalImportGraphAndTarjan(unittest.TestCase):
    def test_multi_language_dag_and_tarjan_cycles_from_parsed_files(self) -> None:
        parsed = _parse(MULTI_LANG)
        deps = build_local_import_graph(
            parsed, go_modules={"go_app": "example.com/demo"}, rust_crates=("rs_app/src",)
        )
        self.assertEqual(deps["pypkg/leaf.py"], ())
        self.assertEqual(
            set(deps["pypkg/cyc_a.py"]), {"pypkg/cyc_b.py", "pypkg/leaf.py", "pypkg/__init__.py"}
        )
        self.assertEqual(deps["pypkg/cyc_b.py"], ("pypkg/cyc_a.py",))
        self.assertEqual(deps["pypkg/entry.py"], ("pypkg/cyc_a.py",))
        self.assertEqual(deps["src/lib/util.ts"], ())
        self.assertEqual(deps["src/App.svelte"], ("src/lib/util.ts",))
        self.assertEqual(deps["rs_app/src/leaf.rs"], ())
        self.assertEqual(deps["go_app/internal/store/repo.go"], ())
        self.assertEqual(deps["rs_app/src/mid.rs"], ("rs_app/src/leaf.rs",))
        self.assertEqual(
            set(deps["rs_app/src/lib.rs"]), {"rs_app/src/leaf.rs", "rs_app/src/mid.rs"}
        )
        self.assertEqual(deps["go_app/cmd/main.go"], ("go_app/internal/store/repo.go",))

        sccs, phases, cycle_ids = compute_tarjan_sccs(tuple(deps), deps)
        self.assertEqual([g for g in sccs if len(g) > 1], [("pypkg/cyc_a.py", "pypkg/cyc_b.py")])
        self.assertEqual(cycle_ids["pypkg/cyc_a.py"], "cycle-1")
        self.assertIsNone(cycle_ids["pypkg/leaf.py"])
        self.assertEqual(phases["pypkg/leaf.py"], 0)
        self.assertEqual(phases["pypkg/cyc_a.py"], 1)
        self.assertEqual(phases["pypkg/entry.py"], 2)
        self.assertEqual(phases["src/lib/util.ts"], 0)
        self.assertEqual(phases["src/App.svelte"], 1)
        self.assertEqual(phases["rs_app/src/leaf.rs"], 0)
        self.assertEqual(phases["go_app/internal/store/repo.go"], 0)
        self.assertEqual(phases["rs_app/src/lib.rs"], 2)
        self.assertEqual(phases["go_app/cmd/main.go"], 1)

    def test_python_roots_param_resolves_subdirectory_scan_root(self) -> None:
        parsed = _parse(
            {
                "sub/pure/heavy.py": "def f() -> int:\n    return 1\n",
                "sub/shell/run.py": "from pure.heavy import f\n",
            }
        )
        flat = build_local_import_graph(parsed, go_modules={}, rust_crates=())
        rooted = build_local_import_graph(
            parsed, go_modules={}, rust_crates=(), python_roots=("", "sub")
        )
        self.assertEqual(flat["sub/shell/run.py"], ())
        self.assertEqual(rooted["sub/shell/run.py"], ("sub/pure/heavy.py",))


PLAN_FILES = {
    "leaf.py": "# [L3]\ndef base_val() -> int:\n    return 1\n",
    "cyc_a.py": "import cyc_b\nimport leaf\n\ndef fn_a() -> int:\n    return 1\n",
    "cyc_b.py": "import cyc_a\n\ndef fn_b() -> int:\n    return 2\n",
    "entry.py": "import leaf\n\n# [L0]\ndef main_entry() -> int:\n    return 0\n",
}


def _request(
    visible: frozenset[str] | None = None, facts: dict[str, FileFacts] | None = None
) -> PlanRequest:
    return PlanRequest(
        parsed_files=_parse(PLAN_FILES),
        facts=facts or {},
        config=_config(),
        workspace=Workspace(go_modules={}),
        scope=PlanScope(
            COVERAGE, visible_files=visible, changed_filter="HEAD" if visible else None
        ),
        dead_code_commands=("vulture .",),
    )


class TestRefactorPlan(unittest.TestCase):
    def test_changed_filter_keeps_full_dag_edges_phases_and_cycles(self) -> None:
        entry_only = build_refactor_plan_data(_request(frozenset({"entry.py"})))
        self.assertEqual([row["path"] for row in entry_only["queue"]], ["entry.py"])
        self.assertEqual(entry_only["queue"][0]["phase"], 1)
        self.assertEqual(entry_only["queue"][0]["local_deps"], ["leaf.py"])
        self.assertEqual(entry_only["changed_filter"], "HEAD")
        self.assertEqual(entry_only["cycles"], [])
        cyc_only = build_refactor_plan_data(_request(frozenset({"cyc_a.py"})))
        self.assertEqual(cyc_only["summary"]["cycles"], 1)
        self.assertEqual(cyc_only["cycles"], [{"id": "cycle-1", "files": ["cyc_a.py", "cyc_b.py"]}])
        node = cyc_only["queue"][0]
        self.assertEqual((node["cycle_id"], node["phase"]), ("cycle-1", 1))
        self.assertEqual(node["local_deps"], ["cyc_b.py", "leaf.py"])
        self.assertEqual(node["local_dependents"], ["cyc_b.py"])

    def test_default_shape_has_no_churn_key_and_ordering_is_stable(self) -> None:
        facts = {
            "entry.py": FileFacts(violations=(Violation("entry.py", 1, "LLM-06", "x"),)),
            "leaf.py": FileFacts(
                hotspots=(HotspotRow("base_val", 2, 12, 20, 3.5),), complexity_mass=3.5
            ),
        }
        payload = build_refactor_plan_data(_request(facts=facts))
        self.assertEqual(
            list(payload),
            [
                "schema_version",
                "backend",
                "coverage",
                "summary",
                "cycles",
                "suggested_dead_code_commands",
                "queue",
            ],
        )
        self.assertEqual(
            [row["path"] for row in payload["queue"]],
            ["leaf.py", "cyc_a.py", "cyc_b.py", "entry.py"],
        )
        self.assertTrue(all("churn_commits" not in row for row in payload["queue"]))
        self.assertEqual(payload["summary"]["cc_hotspots"], 1)
        self.assertEqual(payload["summary"]["total_violations"], 1)
        leaf = next(row for row in payload["queue"] if row["path"] == "leaf.py")
        self.assertEqual(
            leaf["cc_hotspots"],
            [{"name": "base_val", "line": 2, "cc": 12, "sloc": 20, "mass": 3.5}],
        )
        entry = next(row for row in payload["queue"] if row["path"] == "entry.py")
        self.assertEqual(entry["verification_surface"], "executable-required")
        self.assertEqual(leaf["verification_surface"], "pure")
        json.dumps(payload)

    def test_churn_counts_annotate_and_prioritize_before_complexity_mass(self) -> None:
        facts = {
            "cyc_a.py": FileFacts(complexity_mass=1.0),
            "cyc_b.py": FileFacts(complexity_mass=9.0),
        }
        base = build_refactor_plan_data(_request(facts=facts))
        self.assertEqual([r["path"] for r in base["queue"][1:3]], ["cyc_b.py", "cyc_a.py"])
        churned = build_refactor_plan_data(_request(facts=facts), {"cyc_a.py": 5, "entry.py": 2})
        self.assertEqual([r["path"] for r in churned["queue"][1:3]], ["cyc_a.py", "cyc_b.py"])
        by_path = {row["path"]: row["churn_commits"] for row in churned["queue"]}
        self.assertEqual(by_path, {"cyc_a.py": 5, "cyc_b.py": 0, "leaf.py": 0, "entry.py": 2})

    def test_baseline_suppressed_only_when_active(self) -> None:
        facts = {"entry.py": FileFacts(suppressed=2), "leaf.py": FileFacts(suppressed=1)}
        self.assertNotIn("baseline_suppressed", build_refactor_plan_data(_request(facts=facts)))
        request = _request(facts=facts)
        scope = PlanScope(COVERAGE, baseline_active=True)
        active = build_refactor_plan_data(
            PlanRequest(request.parsed_files, facts, request.config, request.workspace, scope)
        )
        self.assertEqual(active["baseline_suppressed"], 3)

    def test_text_rendering(self) -> None:
        text = format_refactor_plan_text(build_refactor_plan_data(_request()))
        self.assertIn(f"{CYCLES_HEADER}\n  cycle-1: cyc_a.py, cyc_b.py", text)
        self.assertIn("[Phase 0]", text)
        self.assertIn("[Phase 1]", text)
        self.assertIn("  [pure] leaf.py — 0 violations, 0 hotspots, deps=[]", text)
        self.assertIn("deps=[leaf.py]", text)
        self.assertTrue(text.endswith(f"{DEAD_CODE_HEADER}\n  vulture ."))
        empty = format_refactor_plan_text({"queue": [], "cycles": []})
        self.assertEqual(empty, f"{EMPTY_QUEUE}\n{DEAD_CODE_NONE}")


APP_SRC = (
    "# [L0]\nasync def main(url: str) -> int:\n    try:\n        await fetch(url)\n"
    "    except RuntimeError:\n        return 0\n    return helper()\n\n\n"
    "# [L3]\ndef helper() -> int:\n    return 1\n"
)


class TestOutlineXrayReceipt(unittest.TestCase):
    def test_outline_payload_and_text_pins(self) -> None:
        parsed = _parse({"app.py": APP_SRC})[0]
        payload = outline_payload(parsed)
        self.assertEqual(payload["path"], "app.py")
        self.assertEqual(
            payload["functions"][0],
            {
                "name": "main",
                "start_line": 2,
                "end_line": 7,
                "line_count": 6,
                "declared_tier": "L0",
                "valid_tiers": ["L0", "L1", "L2"],
                "callers": [],
                "callees": ["helper"],
            },
        )
        self.assertEqual(
            render_outline_text(parsed),
            "app.py\n  [entry] main (L2-L7, 6L) -> helper\n  [-] helper (L11-L12, 2L) <- main",
        )
        empty = _parse({"e.py": "X = 1\n"})[0]
        self.assertEqual(render_outline_text(empty), f"e.py\n{NO_FUNCTIONS_LINE}")

    def test_outline_svelte_script_kind(self) -> None:
        src = '<script lang="ts">\n  function a(): number { return 1; }\n</script>\n'
        parsed = _parse({"c.svelte": src})[0]
        self.assertEqual(outline_payload(parsed)["functions"][0]["script_kind"], "instance")
        self.assertIn("[instance] ", render_outline_text(parsed))

    def test_xray_payload_text_and_extra_io(self) -> None:
        parsed = _parse({"app.py": "import httpx\nimport mylib\n" + APP_SRC})[0]
        payload = xray_payload(parsed, extra_io_imports=("mylib",))
        self.assertEqual(
            payload["imports"],
            [
                {"line": 1, "target": "httpx", "is_io_default": True},
                {"line": 2, "target": "mylib", "is_io_default": True},
            ],
        )
        main_row = payload["functions"][0]
        self.assertTrue(main_row["is_async"])
        self.assertEqual(main_row["await_lines"], [6])
        self.assertEqual(
            main_row["error_sites"], [{"line": 5, "kind": "try"}, {"line": 7, "kind": "except"}]
        )
        text = format_xray_text([payload])
        self.assertIn("    L1 httpx [io]", text)
        self.assertIn("[entry] main (L4-L9) async awaits=[6] errors=[try@5, except@7]", text)
        pure = format_xray_text(
            [xray_payload(_parse({"p.py": "def f() -> int:\n    return 1\n"})[0])]
        )
        self.assertTrue(pure.endswith(PURE_LINE))

    def test_receipt_counts_waivers_from_ast_not_regex(self) -> None:
        waived = (
            '# topdown-ignore(LLM-03/vague-name, reason="api for tests")\n'
            "def data() -> int:\n"
            "    return 1\n"
        )
        in_string = 'TEXT = "# topdown-ignore(LLM-03, reason=x)"\n'
        parsed = _parse({"a.py": waived, "b.py": in_string, "c.py": "X = 1\n"})
        self.assertEqual(count_waivers(parsed), 1)

    def test_receipt_markdown_rows(self) -> None:
        parsed = _parse(
            {"shell/run.py": "import httpx\n\n# [L0]\ndef go() -> int:\n    return 1\n"}
        )
        surface = collect_file_surface(parsed[0], _config('[boundaries]\nshell_dirs = ["shell"]\n'))
        self.assertTrue(
            surface.has_io_import and surface.has_l0_tag_or_entry and surface.in_shell_dir
        )
        stats = ReceiptStats(
            files_checked=1,
            waivers=count_waivers(parsed),
            boundaries_enabled=False,
            pure_dirs_count=0,
            coverage=COVERAGE,
            surfaces=(surface,),
            cc_hotspots=(CcHotspot("shell/run.py", "go", 4, 12),),
            baseline_suppressed=3,
        )
        text = format_verification_receipt(
            stats, [Violation("shell/run.py", 4, "LLM-03", "bad", "vague-name")]
        )
        structural = STRUCTURAL_ROW.format(
            status="FAIL", files=1, scope="", blocks=1, warns=0, parse_note=""
        )
        self.assertIn(structural, text)
        self.assertIn("| **Boundary Integrity (`CANON-02`)** | Opt-in |", text)
        self.assertIn("touched: 1 L0/I/O, 1 shell_dir", text)
        self.assertIn(HOTSPOT_ROW.format(count=1, files=1, max_cc=12), text)
        self.assertIn(BASELINE_ROW.format(suppressed=3, new=1), text)
        self.assertIn("- block shell/run.py:4: [LLM-03/vague-name] bad", text)
        clean = format_verification_receipt(ReceiptStats(1, 0, True, 2, COVERAGE), [])
        scope = BOUNDARY_SCOPE.format(count=2)
        self.assertIn("| PASS | " + BOUNDARY_PASS.format(scope=scope, warn_note="") + " |", clean)
        self.assertIn(SURFACE_EMPTY, clean)

    def test_boundary_row_fails_only_on_block_canon02(self) -> None:
        stats = ReceiptStats(1, 0, True, 2, COVERAGE)
        block = Violation("app.py", 1, "CANON-02", "bad", "io-import", level="block")
        warn = Violation("app.py", 1, "CANON-02", "bad", "io-import", level="warn")
        blocked = format_verification_receipt(stats, [block])
        self.assertIn("| **Boundary Integrity (`CANON-02`)** | FAIL |", blocked)
        warned = format_verification_receipt(stats, [warn])
        detail = BOUNDARY_PASS.format(scope=BOUNDARY_SCOPE.format(count=2), warn_note=", 1 warn")
        self.assertIn(f"| **Boundary Integrity (`CANON-02`)** | PASS | {detail} |", warned)

    def test_coverage_summary(self) -> None:
        self.assertEqual(
            format_coverage_summary(COVERAGE, violation_count=2, changed_filter="HEAD"),
            SUMMARY_PREFIX
            + COVERAGE_DETAILS.format(checked=1, partial="", excluded=0, unsupported=0, ext="")
            + ", "
            + FINDINGS_VIOLATIONS.format(count=2)
            + SCOPE_NOTE.format(changed_filter="HEAD")
            + STRUCTURAL_ONLY,
        )


class TestFindingCountsSummary(unittest.TestCase):
    def test_counts_render_blocking_and_advisory(self) -> None:
        text = format_coverage_summary(
            CoverageStats(1, 0, (), 0, 0, ()), counts=FindingCounts(1, 37)
        )
        self.assertIn(FINDINGS_COUNTS.format(blocking=1, advisory=37), text)
        self.assertNotIn("violations", text)

    def test_counts_take_precedence_over_violation_count(self) -> None:
        text = format_coverage_summary(
            CoverageStats(1, 0, (), 0, 0, ()), violation_count=99, counts=FindingCounts(1, 2)
        )
        self.assertIn("1 blocking, 2 advisory", text)
        self.assertNotIn("99", text)

    def test_warn_only_run_is_zero_blocking(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "topdown.toml").write_text("require_tier_tags = false\n", encoding="utf-8")
            (root / "src").mkdir()
            (root / "src" / "a.py").write_text("def f(x):\n    return x\n", encoding="utf-8")
            proc = run_cli("src/a.py", cwd=root)
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        self.assertRegex(proc.stderr, r"0 blocking, [1-9]\d* advisory")
        self.assertNotIn("violations", proc.stderr)


SWIFT_STORE = (
    "struct Store {\n    func load() -> Int {\n        return parse()\n    }\n\n"
    "    func parse() -> Int {\n        return 1\n    }\n}\n"
)
RUST_STORE = (
    "struct Store;\n\nimpl Store {\n    fn load(&self) -> i32 {\n        self.parse()\n    }\n\n"
    "    fn parse(&self) -> i32 {\n        1\n    }\n}\n"
)


TS_REPRO = (
    "// [L0] Entry\n"
    "export async function entry(): Promise<void> {\n"
    "  await new Loader().load();\n"
    "}\n"
    "export class Loader {\n"
    "  // [L0] Load\n"
    "  async load(): Promise<string> {\n"
    '    const r = await fetch("x");\n'
    "    return this.clean(await r.text());\n"
    "  }\n"
    "  // [L1] Clean\n"
    "  clean(s: string): string { return s.trim(); }\n"
    "}\n"
)
PY_CLASS = (
    "class Loader:\n"
    "    async def load(self) -> str:\n"
    "        raw = await self.read()\n"
    "        if raw:\n"
    "            return raw.strip()\n"
    '        return ""\n'
    "\n"
    "    async def read(self) -> str:\n"
    "        data = await self.fetch_text()\n"
    "        return data.upper()\n"
    "\n"
    "    async def fetch_text(self) -> str:\n"
    '        return "x"\n'
)
SVELTE_TS_CLASS = (
    "export class Counter {\n"
    "  count = 0;\n"
    "  // [L0] Bump\n"
    "  async bump(): Promise<void> {\n"
    "    await this.save();\n"
    "  }\n"
    "  // [L1] Save\n"
    '  async save(): Promise<void> { await fetch("x"); }\n'
    "}\n"
)


class TestOutlineMembers(unittest.TestCase):
    def test_swift_struct_methods_listed(self) -> None:
        text = render_outline_text(parse(SWIFT_STORE, "m.swift"))
        self.assertIn("  [member] Store.load (L2-L4, 3L)", text)
        self.assertIn("  [member] Store.parse (L6-L8, 3L)", text)
        self.assertNotIn(NO_FUNCTIONS_LINE.strip(), text)

    def test_rust_impl_methods_listed(self) -> None:
        text = render_outline_text(parse(RUST_STORE, "m.rs"))
        self.assertIn("  [member] Store.load (L4-L6, 3L)", text)

    def test_tagged_member_shows_tier_badge(self) -> None:
        source = SWIFT_STORE.replace("func parse()", "// [L0]\n    func parse()")
        text = render_outline_text(parse(source, "m.swift"))
        self.assertIn("  [member] Store.load (L2-L4, 3L)", text)
        self.assertIn("  [member] [entry] Store.parse (L7-L9, 3L)", text)

    def test_typescript_class_methods_listed_after_functions(self) -> None:
        text = render_outline_text(parse(TS_REPRO, "cls.ts"))
        self.assertIn("  [entry] entry (L2-L4, 3L)", text)
        self.assertIn("  [member] [entry] Loader.load (L7-L10, 4L) -> clean", text)
        self.assertIn("  [member] Loader.clean (L12-L12, 1L) <- load", text)
        self.assertLess(text.index("  [entry] entry"), text.index("  [member] [entry] Loader.load"))

    def test_typescript_members_json_keeps_functions_and_adds_members(self) -> None:
        payload = outline_payload(parse(TS_REPRO, "cls.ts"))
        self.assertEqual([row["name"] for row in payload["functions"]], ["entry"])
        self.assertEqual(
            payload["members"],
            [
                {
                    "name": "Loader.load",
                    "owner": "Loader",
                    "start_line": 7,
                    "end_line": 10,
                    "line_count": 4,
                    "declared_tier": "L0",
                    "valid_tiers": ["L0", "L1", "L2"],
                    "callers": [],
                    "callees": ["clean"],
                },
                {
                    "name": "Loader.clean",
                    "owner": "Loader",
                    "start_line": 12,
                    "end_line": 12,
                    "line_count": 1,
                    "declared_tier": None,
                    "valid_tiers": ["L0", "L1", "L2", "L3"],
                    "callers": ["load"],
                    "callees": [],
                },
            ],
        )

    def test_python_class_async_method_listed(self) -> None:
        parsed = parse(PY_CLASS, "a.py")
        text = render_outline_text(parsed)
        self.assertIn("  [member] Loader.load (L2-L6, 5L) -> read", text)
        self.assertIn("  [member] Loader.read (L8-L10, 3L) <- load", text)
        self.assertIn("  [member] Loader.fetch_text (L12-L13, 2L)\n", text + "\n")
        self.assertNotIn(NO_FUNCTIONS_LINE.strip(), text)
        self.assertEqual(outline_payload(parsed)["functions"], [])

    def test_svelte_ts_class_methods_listed(self) -> None:
        text = render_outline_text(parse(SVELTE_TS_CLASS, "counter.svelte.ts"))
        self.assertIn("  [member] [entry] Counter.bump (L4-L6, 3L) -> save", text)
        self.assertIn("  [member] Counter.save (L8-L8, 1L) <- bump", text)

    def test_javascript_and_tsx_class_methods_listed(self) -> None:
        js_text = render_outline_text(parse("class Store {\n  load() { return 1; }\n}\n", "s.js"))
        tsx_text = render_outline_text(
            parse("class Store {\n  load(): number { return 1; }\n}\n", "s.tsx")
        )
        self.assertIn("  [member] Store.load (L2-L2, 1L)", js_text)
        self.assertIn("  [member] Store.load (L2-L2, 1L)", tsx_text)

    def test_module_level_closures_are_not_members(self) -> None:
        source = (
            "def outer() -> int:\n    def inner() -> int:\n        return 1\n    return inner()\n"
        )
        payload = outline_payload(parse(source, "a.py"))
        self.assertEqual(payload["members"], [])


if __name__ == "__main__":
    unittest.main()
