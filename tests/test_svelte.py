"""Unit tests for the native tree-sitter Svelte script extractor."""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

HAS_TREE_SITTER = (
    importlib.util.find_spec("tree_sitter") is not None
    and importlib.util.find_spec("tree_sitter_language_pack") is not None
)


def _adapters():
    from topdown.core.config import load_config_from_toml
    from topdown.core.ir.builder import build_parsed_file
    from topdown.core.report.outline import outline_payload
    from topdown.core.rules.registry import evaluate_parsed_file

    return load_config_from_toml, build_parsed_file, outline_payload, evaluate_parsed_file


def analyze_source(source, path, require_tier_tags=True, toml_text=None, rule=None):
    load_config_from_toml, build_parsed_file, _, evaluate_parsed_file = _adapters()
    text = toml_text
    if not require_tier_tags:
        text = "[thresholds]\nrequire_tier_tags = false\n"
    config, error = load_config_from_toml(text, "/repo")
    assert error is None, error
    parsed = build_parsed_file(source, path, "/repo/" + path)
    assert not parsed.parse_errors, parsed.parse_errors
    found = evaluate_parsed_file(parsed, config)
    return [entry for entry in found if rule is None or entry.rule == rule]


def extract_svelte_scripts(source, path):
    from topdown.core.ir.svelte import parse_svelte_component

    return list(parse_svelte_component(source, path).blocks)


def outline_source(source, path):
    _, build_parsed_file, outline_payload, _ = _adapters()
    return outline_payload(build_parsed_file(source, path, "/repo/" + path))["functions"]


BOUNDARY_TOML = (
    "[boundaries]\n"
    'pure_dirs = ["src/domain"]\n'
    'shell_dirs = ["src/adapters"]\n'
    "exhaustive_dirs = false\n"
)


def check_file_boundaries(source, path):
    return analyze_source(source, path, toml_text=BOUNDARY_TOML, rule="CANON-02")


@unittest.skipUnless(HAS_TREE_SITTER, "Optional tree-sitter engine dependencies not installed")
class TestSvelteExtractor(unittest.TestCase):
    def test_extracts_instance_and_module_scripts_svelte5_and_legacy(self) -> None:
        from topdown.core.ir.svelte import SvelteScriptBlock
        from topdown.core.specs import SVELTE_PARTIAL_SCOPE

        self.assertEqual(
            SVELTE_PARTIAL_SCOPE,
            "svelte-script-only: markup/CSS/runes not analyzed",
        )
        svelte5_source = (
            '<script module lang="ts">\n'
            "  export const sharedFlag = true;\n"
            "</script>\n\n"
            '<script lang="ts">\n'
            "  let count = $state(0);\n"
            "</script>\n"
            "<button>{count}</button>\n"
        )
        blocks = extract_svelte_scripts(svelte5_source, "Counter.svelte")
        self.assertEqual(len(blocks), 2)
        self.assertIsInstance(blocks[0], SvelteScriptBlock)
        self.assertEqual(blocks[0].kind, "module")
        self.assertEqual(blocks[0].lang, "typescript")
        self.assertIn("export const sharedFlag = true;", blocks[0].padded_source)
        self.assertEqual(blocks[1].kind, "instance")
        self.assertEqual(blocks[1].lang, "typescript")
        self.assertIn("let count = $state(0);", blocks[1].padded_source)

        legacy_source = (
            '<script context="module">\n'
            "  export const legacyFlag = 1;\n"
            "</script>\n"
            "<script>\n"
            "  export let title;\n"
            "</script>\n"
        )
        legacy_blocks = extract_svelte_scripts(legacy_source, "Legacy.svelte")
        self.assertEqual(len(legacy_blocks), 2)
        self.assertEqual(legacy_blocks[0].kind, "module")
        self.assertEqual(legacy_blocks[0].lang, "javascript")
        self.assertEqual(legacy_blocks[1].kind, "instance")
        self.assertEqual(legacy_blocks[1].lang, "javascript")

    def test_exact_line_and_column_padding_for_inline_and_offset_scripts(self) -> None:
        from tree_sitter_language_pack import get_parser

        inline_source = '<script lang="ts">const val = 1;</script>'
        inline_blocks = extract_svelte_scripts(inline_source, "Inline.svelte")
        self.assertEqual(len(inline_blocks), 1)
        inline_block = inline_blocks[0]
        self.assertEqual(inline_block.start_line, 1)
        self.assertEqual(inline_block.start_col, 18)

        ts_parser = get_parser("typescript")
        inline_tree = ts_parser.parse(inline_block.padded_source.encode("utf-8"))
        decl_node = inline_tree.root_node.named_children[0]
        self.assertEqual(decl_node.start_point.row + 1, 1)
        self.assertEqual(decl_node.start_point.column, 18)

        markup_prefix = "\n".join(f"<div>line {idx}</div>" for idx in range(1, 22))
        offset_source = f'{markup_prefix}\n<script lang="ts">\nconst afterMarkup = 42;\n</script>\n'
        offset_blocks = extract_svelte_scripts(offset_source, "Offset.svelte")
        self.assertEqual(len(offset_blocks), 1)
        offset_block = offset_blocks[0]
        # Wave 6: start_line/start_col locate where the raw script text begins (the tag's line);
        # the padded source keeps every statement on its original file line (asserted below).
        self.assertEqual(offset_block.start_line, 22)
        self.assertEqual(offset_block.start_col, 18)

        offset_tree = ts_parser.parse(offset_block.padded_source.encode("utf-8"))
        offset_decl = offset_tree.root_node.named_children[0]
        self.assertEqual(offset_decl.start_point.row + 1, 23)
        self.assertEqual(offset_decl.start_point.column, 0)

    def test_empty_and_whitespace_only_scripts_return_valid_blocks(self) -> None:

        empty_blocks = extract_svelte_scripts('<script lang="ts"></script>', "Empty.svelte")
        self.assertEqual(len(empty_blocks), 1)
        self.assertEqual(empty_blocks[0].kind, "instance")
        self.assertEqual(empty_blocks[0].lang, "typescript")
        self.assertEqual(empty_blocks[0].start_line, 1)
        self.assertEqual(empty_blocks[0].start_col, 18)

        ws_blocks = extract_svelte_scripts('<script lang="ts">   </script>', "Whitespace.svelte")
        self.assertEqual(len(ws_blocks), 1)
        self.assertEqual(ws_blocks[0].kind, "instance")
        self.assertEqual(ws_blocks[0].lang, "typescript")

    def test_attribute_variants_single_quoted_unquoted_and_case_insensitive(self) -> None:

        single_quoted = extract_svelte_scripts(
            "<script lang='typescript'>const a = 1;</script>", "Single.svelte"
        )
        self.assertEqual(single_quoted[0].lang, "typescript")

        unquoted = extract_svelte_scripts(
            "<script lang=TS>const b = 1;</script>", "Unquoted.svelte"
        )
        self.assertEqual(unquoted[0].lang, "typescript")

        js_explicit = extract_svelte_scripts(
            '<script lang="JavaScript">const c = 1;</script>', "ExplicitJs.svelte"
        )
        self.assertEqual(js_explicit[0].lang, "javascript")

    def test_markup_only_returns_empty_list(self) -> None:

        self.assertEqual(extract_svelte_scripts("<div>hello</div>", "MarkupOnly.svelte"), [])

    def test_malformed_svelte_raises_parse_error(self) -> None:
        from topdown.core.ir.svelte import SvelteParseError

        malformed = '<script lang="ts">\nconst val = 1;\n'
        with self.assertRaises(SvelteParseError) as ctx:
            extract_svelte_scripts(malformed, "BrokenTag.svelte")
        self.assertIn("BrokenTag.svelte", str(ctx.exception))

    def test_unsupported_script_language_and_valueless_lang_raise_parse_error(self) -> None:
        from topdown.core.ir.svelte import SvelteParseError

        coffee = '<script lang="coffee">\nx = 1\n</script>\n'
        with self.assertRaises(SvelteParseError) as ctx:
            extract_svelte_scripts(coffee, "Coffee.svelte")
        self.assertIn("coffee", str(ctx.exception))
        self.assertIn("Coffee.svelte", str(ctx.exception))

        valueless = "<script lang>\nconst x = 1;\n</script>\n"
        with self.assertRaises(SvelteParseError) as valueless_ctx:
            extract_svelte_scripts(valueless, "Valueless.svelte")
        self.assertIn("Valueless.svelte", str(valueless_ctx.exception))

    def test_svelte_head_nested_script_tags_are_ignored(self) -> None:

        head_with_ld_json = (
            "<svelte:head>\n"
            '  <script type="application/ld+json">{"@type":"WebPage"}</script>\n'
            "</svelte:head>\n"
            '<script lang="ts">\n'
            "  export const pageTitle = 'Home';\n"
            "</script>\n"
            "<main>{pageTitle}</main>\n"
        )
        blocks = extract_svelte_scripts(head_with_ld_json, "Page.svelte")
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0].kind, "instance")
        self.assertEqual(blocks[0].lang, "typescript")
        self.assertIn("pageTitle", blocks[0].padded_source)

    def test_duplicate_instance_or_module_scripts_raise_parse_error(self) -> None:
        from topdown.core.ir.svelte import SvelteParseError

        dup_instance = "<script>let a = 1;</script>\n<script>let b = 2;</script>\n"
        with self.assertRaises(SvelteParseError):
            extract_svelte_scripts(dup_instance, "DupInstance.svelte")

        dup_module = (
            "<script module>export const a = 1;</script>\n"
            '<script context="module">export const b = 2;</script>\n'
        )
        with self.assertRaises(SvelteParseError):
            extract_svelte_scripts(dup_module, "DupModule.svelte")

    def test_invalid_script_body_syntax_cites_file_and_svelte_line(self) -> None:
        bad_ts = (
            "<div>line 1</div>\n"
            "<div>line 2</div>\n"
            '<script lang="ts">\n'
            "  const ok = 1;\n"
            "  function broken( {\n"
            "</script>\n"
        )
        from topdown.core.ir.builder import build_parsed_file

        parsed = build_parsed_file(bad_ts, "BadScript.svelte", "/repo/BadScript.svelte")
        self.assertEqual(len(parsed.parse_errors), 1)
        msg = parsed.parse_errors[0]
        self.assertIn("BadScript.svelte", msg)
        self.assertIn(":5:", msg)

    def test_specs_helpers_for_language_and_svelte_paths(self) -> None:
        from topdown.core.specs import is_svelte_path, spec_for_language

        ts_spec = spec_for_language("typescript")
        js_spec = spec_for_language("javascript")
        self.assertIsNotNone(ts_spec)
        self.assertIsNotNone(js_spec)
        assert ts_spec is not None
        assert js_spec is not None
        self.assertEqual(ts_spec.name, "typescript")
        self.assertEqual(js_spec.name, "javascript")
        self.assertIsNone(spec_for_language("brainfuck"))

        self.assertTrue(is_svelte_path("App.svelte"))
        self.assertTrue(is_svelte_path(str(Path("src/routes/+page.SVELTE"))))
        self.assertFalse(is_svelte_path("store.svelte.ts"))
        self.assertFalse(is_svelte_path("App.ts"))


@unittest.skipUnless(HAS_TREE_SITTER, "Optional tree-sitter engine dependencies not installed")
class TestSvelteAnalyzerIntegration(unittest.TestCase):
    def _build_multi_script_svelte_source(self) -> str:
        markup_lines = "\n".join(f"<p>Row {idx}</p>" for idx in range(1, 22))
        return (
            '<script module lang="ts">\n'
            '  // topdown-ignore(CANON-02, reason="intentional module fs mock")\n'
            '  import fs from "node:fs";\n'
            "  // [L0] Module orchestrator\n"
            "  export function loadSummary(rawId: string): string {\n"
            "    return formatLabel(rawId) + formatLabel(rawId.slice(0, 8));\n"
            "  }\n"
            "  // [L3] Module leaf\n"
            "  function formatLabel(rawId: string): string {\n"
            "    return rawId.trim();\n"
            "  }\n"
            "</script>\n"
            f"{markup_lines}\n"
            '<script lang="ts">\n'
            '  import axios from "axios";\n'
            '  import { saveRecord } from "../adapters/store";\n'
            "  function helperLeaf(totalCents: number): number {\n"
            "    return totalCents + 50;\n"
            "  }\n"
            "  export function submitForm(totalCents: number): number {\n"
            "    return helperLeaf(totalCents) + helperLeaf(totalCents + 1);\n"
            "  }\n"
            "</script>\n"
        )

    def test_svelte_analyze_and_outline_preserve_exact_lines(self) -> None:
        svelte_source = self._build_multi_script_svelte_source()
        svelte_path = "src/domain/Widget.svelte"

        outline = outline_source(svelte_source, svelte_path)
        self.assertEqual(
            [row["name"] for row in outline],
            ["loadSummary", "formatLabel", "helperLeaf", "submitForm"],
        )
        self.assertEqual(
            [row["script_kind"] for row in outline], ["module", "module", "instance", "instance"]
        )
        self.assertEqual([row["start_line"] for row in outline], [5, 9, 37, 40])
        self.assertEqual(outline[0]["declared_tier"], "L0")
        self.assertEqual(outline[1]["declared_tier"], "L3")
        self.assertIsNone(outline[2]["declared_tier"])
        self.assertEqual(outline[3]["callees"], ["helperLeaf"])

        viols = analyze_source(svelte_source, svelte_path)
        canon01 = [(viol.line, viol.message) for viol in viols if viol.rule == "CANON-01"]
        self.assertEqual(len(canon01), 3, msg=str(viols))
        self.assertEqual(canon01[0][0], 37)
        self.assertIn("missing a tier signpost", canon01[0][1])
        self.assertIn("// [L", canon01[0][1])
        submit_msgs = [msg for line_no, msg in canon01 if line_no == 40]
        self.assertEqual(len(submit_msgs), 2)
        self.assertTrue(any("defined above it (line 37)" in msg for msg in submit_msgs))
        self.assertTrue(any("missing a tier signpost" in msg for msg in submit_msgs))

        no_req_viols = analyze_source(svelte_source, svelte_path, require_tier_tags=False)
        self.assertEqual([(viol.line, viol.rule) for viol in no_req_viols], [(40, "CANON-01")])
        self.assertIn("defined above it (line 37)", no_req_viols[0].message)

    def test_svelte_boundaries_and_ignore_preserve_exact_lines(self) -> None:
        svelte_source = self._build_multi_script_svelte_source()
        suppressed_source = svelte_source.replace(
            "  function helperLeaf",
            '  // topdown-ignore(CANON-01, reason="legacy order for tests")\n  function helperLeaf',
        ).replace(
            "  export function submitForm",
            '  // topdown-ignore(CANON-01, reason="legacy order for tests")\n'
            "  export function submitForm",
        )
        self.assertEqual(analyze_source(suppressed_source, "src/domain/Widget.svelte"), [])

        pure_path = "src/domain/Widget.svelte"
        boundary_viols = check_file_boundaries(svelte_source, pure_path)
        self.assertEqual(
            [(viol.line, viol.rule) for viol in boundary_viols],
            [(35, "CANON-02"), (36, "CANON-02")],
        )
        self.assertIn("axios", boundary_viols[0].message)
        self.assertIn("store", boundary_viols[1].message)

        self.assertEqual(check_file_boundaries(svelte_source, "src/routes/Widget.svelte"), [])

    def test_svelte_inline_plain_js_and_markup_only_handling(self) -> None:
        inline_packed = '<script lang="ts">const firstVal = 1; const secondVal = 2;</script>'
        packed_viols = analyze_source(inline_packed, "Inline.svelte")
        self.assertEqual(
            [(viol.path, viol.line, viol.rule) for viol in packed_viols],
            [("Inline.svelte", 1, "LLM-05")],
        )

        plain_js = (
            "<script>\n"
            "  function runMain(count) {\n"
            "    return formatCount(count) + formatCount(count + 1);\n"
            "  }\n"
            "  function formatCount(count) {\n"
            "    return count + 1;\n"
            "  }\n"
            "</script>\n"
            "<p>{runMain(1)}</p>\n"
        )
        js_viols = analyze_source(plain_js, "Plain.svelte")
        self.assertEqual(
            [(viol.line, viol.rule) for viol in js_viols], [(2, "CANON-01"), (5, "CANON-01")]
        )
        js_outline = outline_source(plain_js, "Plain.svelte")
        self.assertEqual([row["script_kind"] for row in js_outline], ["instance", "instance"])

        markup_only = "<div>hello</div>\n"
        self.assertEqual(analyze_source(markup_only, "Markup.svelte"), [])
        self.assertEqual(outline_source(markup_only, "Markup.svelte"), [])

        inline_io_path = "src/domain/InlineIo.svelte"
        inline_io = '<script lang="ts">import fs from "node:fs";</script>'
        self.assertEqual(
            [(viol.line, viol.rule) for viol in check_file_boundaries(inline_io, inline_io_path)],
            [(1, "CANON-02")],
        )
        inline_waived = (
            "<script "
            'lang="ts">import '
            'fs from "node:fs"; // topdown-ignore(CANON-02, reason="mock for tests")</script>'
        )
        self.assertEqual(check_file_boundaries(inline_waived, inline_io_path), [])
        self.assertEqual(check_file_boundaries(markup_only, inline_io_path), [])


# A bare `&` in markup text parses clean now (see neutralise_bare_ampersands), so the repro is
# BARE_AMP_SOURCE. AMP_SOURCE keeps the 6-param arity finding but uses a genuine markup error
# (a stray end tag on line 6) so the partial-check path (hook and policy tests) still has one.
BARE_AMP_SOURCE = (
    '<script lang="ts">\n'
    "  const unusedName = 1;\n"
    "  function x(a: number, b: number, c: number, d: number, e: number, f: number): number "
    "{ return a; }\n"
    "</script>\n"
    "\n"
    "<p>validating & updating</p>\n"
)
AMP_SOURCE = (
    '<script lang="ts">\n'
    "  const unusedName = 1;\n"
    "  function x(a: number, b: number, c: number, d: number, e: number, f: number): number "
    "{ return a; }\n"
    "</script>\n"
    "\n"
    "<p>validating</p></p>\n"
)
# Arity fixed, and `x` referenced from the broken markup so it is not a dead private helper.
FIXED_ARITY_SOURCE = (
    '<script lang="ts">\n'
    "  const unusedName = 1;\n"
    "  function x(a: number): number { return a; }\n"
    "</script>\n"
    "\n"
    "<p>{x(1)} validating</p></p>\n"
)


@unittest.skipUnless(HAS_TREE_SITTER, "Optional tree-sitter engine dependencies not installed")
class TestSvelteMarkupErrorPolicy(unittest.TestCase):
    """A markup-only syntax error keeps script rules running; an error in a script still raises."""

    def _parse(self, source: str, path: str = "amp.svelte"):
        from topdown.core.ir.builder import build_parsed_file

        return build_parsed_file(source, path, "/repo/" + path)

    def _blocking_rules(self, parsed) -> list[str]:
        load_config_from_toml, _, _, evaluate_parsed_file = _adapters()
        config, error = load_config_from_toml(None, "/repo")
        assert error is None, error
        found = evaluate_parsed_file(parsed, config)
        return [f"{entry.rule}/{entry.category}" for entry in found if entry.level == "block"]

    def test_markup_error_keeps_script_block_findings_and_reports_diagnostic(self) -> None:
        parsed = self._parse(AMP_SOURCE)
        self.assertEqual(len(parsed.blocks), 1)
        self.assertEqual(len(parsed.parse_errors), 1)
        self.assertIn("amp.svelte:6: syntax error in svelte markup", parsed.parse_errors[0])
        self.assertIn("CANON-03/arity", self._blocking_rules(parsed))

    def test_fixed_markup_error_file_has_no_blocks_and_stays_partial(self) -> None:
        from topdown.shell.check_output import coverage_of
        from topdown.shell.discovery import ScanTargets

        parsed = self._parse(FIXED_ARITY_SOURCE)
        self.assertEqual(len(parsed.blocks), 1)
        self.assertEqual(self._blocking_rules(parsed), [])
        self.assertEqual(len(parsed.parse_errors), 1)
        self.assertIn("amp.svelte:6: syntax error in svelte markup", parsed.parse_errors[0])
        coverage = coverage_of(ScanTargets(files=(Path("/repo/amp.svelte"),)), [parsed])
        self.assertIn("syntax-error", coverage.partial_scopes)

    def test_markup_error_without_script_reports_diagnostic_and_no_blocks(self) -> None:
        parsed = self._parse("<p>a</p></p>\n", "Plain.svelte")
        self.assertEqual(parsed.blocks, ())
        self.assertEqual(len(parsed.parse_errors), 1)
        self.assertIn("Plain.svelte:1: syntax error in svelte markup", parsed.parse_errors[0])

    def test_error_inside_script_start_tag_still_raises_with_markup_error(self) -> None:
        from topdown.core.ir.svelte import SvelteParseError

        source = '<script lang="ts" ="x">\nconst a = 1;\n</script>\n<p>a</p></p>\n'
        with self.assertRaises(SvelteParseError) as ctx:
            extract_svelte_scripts(source, "StartTag.svelte")
        self.assertIn("StartTag.svelte:1:", str(ctx.exception))

    def test_script_tag_swallowed_by_markup_error_still_raises(self) -> None:
        from topdown.core.ir.svelte import SvelteParseError

        source = '<div>\n<script lang="ts" =>\nlet a = 1;\n</script>\n</div>\n'
        with self.assertRaises(SvelteParseError) as ctx:
            extract_svelte_scripts(source, "Swallowed.svelte")
        self.assertIn("Swallowed.svelte:2:", str(ctx.exception))

    def test_script_nested_under_markup_error_still_raises(self) -> None:
        from topdown.core.ir.svelte import SvelteParseError

        source = '<div>\n<script lang="ts">\nconst a = 1;\n</script>\n'
        with self.assertRaises(SvelteParseError) as ctx:
            extract_svelte_scripts(source, "Nested.svelte")
        self.assertIn("Nested.svelte:2:", str(ctx.exception))

    def test_unclosed_markup_is_reported_even_without_an_error_node(self) -> None:
        from topdown.core.ir.svelte import parse_svelte_component

        component = parse_svelte_component("<div>\n<p>x</p>\n", "Open.svelte")
        self.assertEqual(component.blocks, ())
        self.assertEqual(component.markup_error_line, 1)

    def test_svelte_head_script_does_not_force_a_raise(self) -> None:
        from topdown.core.ir.svelte import parse_svelte_component

        source = (
            "<p>a</p></p>\n"
            "<svelte:head><script>let z = 1;</script></svelte:head>\n"
            '<script lang="ts">\nconst a = 1;\n</script>\n'
        )
        component = parse_svelte_component(source, "Head.svelte")
        self.assertEqual([block.kind for block in component.blocks], ["instance"])
        self.assertEqual(component.markup_error_line, 1)

    def test_markup_text_keeps_references_inside_broken_markup(self) -> None:
        from topdown.core.ir.svelte import parse_svelte_component

        source = '<script lang="ts">\n  const count = 1;\n</script>\n<p>{count}</p></p>\n'
        component = parse_svelte_component(source, "Refs.svelte")
        self.assertIn("{count}", component.markup_text)
        self.assertEqual(component.markup_error_line, 4)


@unittest.skipUnless(HAS_TREE_SITTER, "Optional tree-sitter engine dependencies not installed")
class TestSvelteBareAmpersand(unittest.TestCase):
    """A bare `&` in markup text is filled before parsing; the IR still reads original bytes."""

    def _parse(self, source: str, path: str = "Amp.svelte"):
        from topdown.core.ir.builder import build_parsed_file

        return build_parsed_file(source, path, "/repo/" + path)

    def _findings(self, parsed) -> list[str]:
        load_config_from_toml, _, _, evaluate_parsed_file = _adapters()
        config, error = load_config_from_toml(None, "/repo")
        assert error is None, error
        found = evaluate_parsed_file(parsed, config)
        return [f"{entry.rule}/{entry.category}:{entry.line}" for entry in found]

    def test_bare_ampersand_repro_parses_clean_and_reports_arity(self) -> None:
        from topdown.shell.check_output import coverage_of
        from topdown.shell.discovery import ScanTargets

        parsed = self._parse(BARE_AMP_SOURCE)
        self.assertFalse(parsed.parse_errors)
        self.assertEqual(len(parsed.blocks), 1)
        self.assertIn("CANON-03/arity:3", self._findings(parsed))
        coverage = coverage_of(ScanTargets(files=(Path("/repo/Amp.svelte"),)), [parsed])
        self.assertNotIn("syntax-error", coverage.partial_scopes)

    def test_bare_ampersand_repro_exits_one_from_the_cli(self) -> None:
        import os
        import subprocess
        import tempfile

        env = dict(os.environ, PYTHONPATH=str(ROOT_DIR))
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            (root / "topdown.toml").write_text("[boundaries]\npure_dirs = []\n", encoding="utf-8")
            (root / "amp.svelte").write_text(BARE_AMP_SOURCE, encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, "-m", "topdown", "check", "amp.svelte"],
                cwd=root,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertIn("CANON-03", proc.stdout)
        self.assertNotIn("syntax error in svelte markup", proc.stderr)

    def test_bare_ampersand_in_text_parses_clean(self) -> None:
        from topdown.core.ir.svelte import parse_svelte_component

        for source in ("<p>A && B</p>\n", "<p>Tom & Jerry</p>\n", "<p>&</p>\n", "<p>A&B</p>\n"):
            with self.subTest(source=source):
                self.assertIsNone(parse_svelte_component(source, "Text.svelte").markup_error_line)

    def test_entities_and_expressions_are_left_alone(self) -> None:
        from topdown.core.ir.svelte import neutralise_bare_ampersands, parse_svelte_component

        source = (
            '<script lang="ts">const a = b && c;</script>\n'
            "<style>p { color: red; } /* A & B */</style>\n"
            "<!-- A & B -->\n"
            '<p title="A & B" data-x={a && b} data-y="{a > b}">'
            "A & B &amp; {a && b} &#38; &#x26;</p>\n"
            "{#if a && b}A & B{:else}C & D{/if}\n"
            "<p>café & crème</p>\n"
        )
        expected = (
            '<script lang="ts">const a = b && c;</script>\n'
            "<style>p { color: red; } /* A & B */</style>\n"
            "<!-- A & B -->\n"
            '<p title="A & B" data-x={a && b} data-y="{a > b}">'
            "A   B &amp; {a && b} &#38; &#x26;</p>\n"
            "{#if a && b}A   B{:else}C   D{/if}\n"
            "<p>café   crème</p>\n"
        )
        neutralised = neutralise_bare_ampersands(source.encode("utf-8"))
        self.assertEqual(neutralised.decode("utf-8"), expected)
        self.assertEqual(len(neutralised), len(source.encode("utf-8")))
        component = parse_svelte_component(source, "Entities.svelte")
        self.assertIsNone(component.markup_error_line)
        self.assertIn("{a && b}", component.markup_text)
        self.assertIn("&amp;", component.markup_text)

    def test_script_source_is_byte_identical_to_the_original(self) -> None:
        from topdown.core.ir.svelte import parse_svelte_component

        open_tag = '<script lang="ts">'
        source = f"{open_tag}\nconst ok = a && b;\n</script>\n<p>x & y</p>\n"
        component = parse_svelte_component(source, "Script.svelte")
        self.assertEqual(
            component.blocks[0].padded_source, " " * len(open_tag) + "\nconst ok = a && b;\n"
        )
        self.assertIsNone(component.markup_error_line)

    def test_dead_private_helper_referenced_only_in_expression_is_not_flagged(self) -> None:
        held = (
            '<script lang="ts">\nconst flag = 1;\n'
            "function helper(x: number): number { return x; }\n"
            "</script>\n<p>{helper(flag) && flag}</p>\n"
        )
        unused = (
            '<script lang="ts">\nconst flag = 1;\n'
            "function helper(x: number): number { return x; }\n"
            "</script>\n<p>{flag}</p>\n"
        )
        held_parsed = self._parse(held, "Dead.svelte")
        self.assertFalse(held_parsed.parse_errors)
        self.assertNotIn("LLM-06/dead-private:3", self._findings(held_parsed))
        unused_parsed = self._parse(unused, "Dead.svelte")
        self.assertIn("LLM-06/dead-private:3", self._findings(unused_parsed))

    def test_findings_and_markup_error_lines_do_not_shift(self) -> None:
        from topdown.core.ir.svelte import parse_svelte_component

        source = (
            "<p>A & B</p>\n"
            '<script lang="ts">\n'
            "  function x(a: number, b: number, c: number, d: number, e: number, f: number): number"
            " { return a; }\n"
            "</script>\n"
            "<p>{x(1, 2, 3, 4, 5, 6)} & Y</p>\n"
            "<p>{x(1, 2, 3, 4, 5, 6)}</p></p>\n"
        )
        component = parse_svelte_component(source, "Lines.svelte")
        self.assertEqual(component.blocks[0].start_line, 2)
        self.assertEqual(component.markup_error_line, 6)
        self.assertIn("CANON-03/arity:3", self._findings(self._parse(source, "Lines.svelte")))

    def test_real_markup_error_next_to_a_bare_ampersand_is_still_reported(self) -> None:
        from topdown.core.ir.svelte import parse_svelte_component

        # The unclosed <div> is reported on the same line as in the copy without the ampersand.
        # (Its line is 1 today for an unclosed tag after a script; that is pre-existing.)
        source = '<script lang="ts">\nconst a = 1;\n</script>\n<div>\n<p>A & B</p>\n'
        baseline = source.replace("A & B", "A   B")
        component = parse_svelte_component(source, "Open.svelte")
        self.assertIsNotNone(component.markup_error_line)
        self.assertEqual(
            component.markup_error_line,
            parse_svelte_component(baseline, "Open.svelte").markup_error_line,
        )


if __name__ == "__main__":
    unittest.main()
