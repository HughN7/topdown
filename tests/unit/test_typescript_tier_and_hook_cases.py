"""TS tier/ordering behavior (legacy AST-mode cases), the TS checkpoint evolution, the hook's
LLM-08 outline path, and a clean-Rust all-rules case. Ported in fix round 1 of task 2.2a."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from ._oracle import ROOT_DIR, analyze_source, check_source, outline_source


def src(*rows: str) -> str:
    return chr(10).join(rows)


def canon01(source: str, path: str) -> list:
    return [v for v in analyze_source(source, path) if v.rule == "CANON-01"]


class TypeScriptTierCases(unittest.TestCase):
    def test_const_arrows_are_ordered_and_outlined(self) -> None:
        source = src(
            "// Leaf defined above caller",
            "const formatScore = (score: number): string => {",
            "  return `${score}pts`;",
            "};",
            "",
            "// [L0] Orchestrator",
            "export const",
            "  renderScore = (score: number): string => {",
            "    return formatScore(score);",
            "  };",
        )
        order = [v for v in canon01(source, "arrows.ts") if "defined above it" in v.message]
        self.assertEqual(len(order), 1)
        rows = outline_source(source, "arrows.ts")
        self.assertEqual([row["name"] for row in rows], ["formatScore", "renderScore"])
        self.assertEqual(rows[1]["start_line"], 8)
        self.assertEqual(rows[1]["declared_tier"], "L0")
        self.assertEqual(rows[1]["callees"], ["formatScore"])
        self.assertEqual(rows[0]["callers"], ["renderScore"])

    def test_l0_adapter_and_gap_entrypoints_pass(self) -> None:
        source = src(
            "// [entry] Adapter Entrypoint",
            "export function runAdapter(raw: string): string {",
            "  return writeLog(raw.toString());",
            "}",
            "// [entry] Adapter Leaf",
            "export function writeLog(raw: string): string {",
            "  return raw.trim();",
            "}",
            "// [entry] Gap Entrypoint",
            "export function runGap(raw: string): string {",
            "  return normalizeText(raw.trim());",
            "}",
            "// Leaf",
            "export function normalizeText(raw: string): string {",
            "  return raw.toLowerCase();",
            "}",
        )
        self.assertEqual(analyze_source(source, "adapter_gap.ts"), [])

    def test_invalid_chain_emits_a_single_order_diagnostic_and_no_l4(self) -> None:
        invalid = src(
            "export function workflow(count: number): number {",
            "  return badLeaf(count);",
            "}",
            "// [entry] Invalid [entry] below untagged caller",
            "function badLeaf(count: number): number {",
            "  return count + 1;",
            "}",
        )
        single = canon01(invalid, "inv1.ts")
        self.assertEqual(
            [(v.line, v.category) for v in single], [(1, "l0-caller"), (5, "tier-tag")]
        )
        no_l4 = src(
            "// [entry] Start",
            "export function midStep(count: number): number {",
            "  return subStep(count);",
            "}",
            "function subStep(count: number): number {",
            "  return innerLeaf(count);",
            "}",
            "function innerLeaf(count: number): number {",
            "  return extraLeaf(count);",
            "}",
            "function extraLeaf(count: number): number {",
            "  return endLeaf(count);",
            "}",
            "function endLeaf(count: number): number {",
            "  return count + 1;",
            "}",
        )
        found = canon01(no_l4, "nol4.ts")
        self.assertTrue(found)
        for viol in found:
            self.assertNotIn("L4", viol.message)

    def test_duplicate_top_level_names_are_isolated(self) -> None:
        source = src(
            "// [entry] First dup",
            "export function dupStep(count: number): number {",
            "  return midStep(count);",
            "}",
            "function midStep(count: number): number {",
            "  return badLeaf(count);",
            "}",
            "// [entry] Second dup",
            "export function dupStep(count: number): number {",
            "  return count;",
            "}",
            "// [entry] Callee below [entry]",
            "function badLeaf(count: number): number {",
            "  return count + 1;",
            "}",
        )
        rows = outline_source(source, "dups.ts")
        self.assertEqual([row["declared_tier"] for row in rows], ["L0", None, "L0", "L0"])
        self.assertEqual(rows[3]["callers"], ["midStep"])
        self.assertTrue(
            any("outside the outer layer" in v.message for v in canon01(source, "dups.ts"))
        )

    def test_outline_json_for_the_clean_ts_fixture(self) -> None:
        fixture = ROOT_DIR / "examples" / "fixtures" / "ts_after.ts"
        rows = outline_source(fixture.read_text(encoding="utf-8"), "ts_after.ts")
        self.assertEqual(rows[0]["name"], "processPayoutBatch")
        self.assertEqual(rows[0]["valid_tiers"], ["L0", "L1"])

    def test_two_checkpoint_evolution_detects_erosion_and_passes_clean_refactor(self) -> None:
        leaf_body = [
            "  const absCents = Math.abs(amountCents);",
            "  const whole = Math.floor(absCents / 100);",
            "  const cents = String(absCents % 100).padStart(2, '0');",
            "  const prefix = amountCents < 0 ? '-' : '';",
            "  const body = `${whole}.${cents}`;",
        ]
        cp1 = src(
            "// [entry] Orchestrator",
            "export function processBatch(amountCents: number): string {",
            "  const netCents = computeNetCents(amountCents);",
            "  return formatUsdCents(netCents);",
            "}",
            "// Pure Rule",
            "export function computeNetCents(amountCents: number): number {",
            "  return amountCents - Math.floor(amountCents * 0.02);",
            "}",
            "// Leaf",
            "function formatUsdCents(amountCents: number): string {",
            *leaf_body,
            "  return `${prefix}$${body}`;",
            "}",
        )
        naive = src(
            "// Moved above caller",
            "function formatUsdCents(amountCents: number): string {",
            *leaf_body,
            "  return `${prefix}$${body}`;",
            "}",
            "// [entry] Orchestrator with lifecycle booleans",
            "export function processBatch(amountCents: number): string {",
            "  const isLoading = false;",
            "  const isError = false;",
            "  if (isLoading || isError) {",
            "    return formatUsdCents(amountCents);",
            "  }",
            "  return formatEurCents(amountCents);",
            "}",
            "// Duplicate leaf primitive",
            "function formatEurCents(centsTotal: number): string {",
            "  const magCents = Math.abs(centsTotal);",
            "  const units = Math.floor(magCents / 100);",
            "  const frac = String(magCents % 100).padStart(2, '0');",
            "  const sign = centsTotal < 0 ? '-' : '';",
            "  const text = `${units}.${frac}`;",
            "  return `${sign}$${text}`;",
            "}",
        )
        clean = src(
            "// [entry] Orchestrator",
            "export function processBatch(amountCents: number, currencySymbol: string): string {",
            "  const netCents = computeNetCents(amountCents);",
            "  return formatMoneyCents(netCents, currencySymbol);",
            "}",
            "// Pure Rule",
            "export function computeNetCents(amountCents: number): number {",
            "  return amountCents - Math.floor(amountCents * 0.02);",
            "}",
            "// Parameterized Leaf",
            "function formatMoneyCents(amountCents: number, currencySymbol: string): string {",
            *leaf_body,
            "  return `${prefix}${currencySymbol}${body}`;",
            "}",
        )
        self.assertEqual(analyze_source(cp1, "cp1.ts"), [])
        self.assertEqual(
            [row["name"] for row in outline_source(cp1, "cp1.ts")],
            ["processBatch", "computeNetCents", "formatUsdCents"],
        )
        naive_rules = {v.rule for v in analyze_source(naive, "cp2_naive.ts")}
        self.assertEqual(naive_rules, {"CANON-01", "CANON-03", "LLM-08"})
        self.assertEqual(analyze_source(clean, "cp2_clean.ts"), [])
        self.assertEqual(
            [row["name"] for row in outline_source(clean, "cp2_clean.ts")],
            ["processBatch", "computeNetCents", "formatMoneyCents"],
        )


class HookLlm08Case(unittest.TestCase):
    def test_hook_reports_duplicate_leaves_with_a_module_outline(self) -> None:
        nl = chr(10)
        body = nl.join(
            [
                "def {n}(raw_text: str) -> list[str]:",
                "    cleaned = raw_text.strip()",
                "    tokens = [part.lower() for part in cleaned.split(',') if part]",
                "    try:",
                "        ordered = sorted(tokens, key=lambda entry: (len(entry), entry))",
                "    except ValueError as err:",
                "        return [str(err)]",
                "    return [f'{token}:1' for token in ordered]",
            ]
        )
        source = (
            body.replace("{n}", "normalize_alpha")
            + nl
            + nl
            + body.replace("{n}", "normalize_beta")
            + nl
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "topdown.toml").write_text("")
            target = root / "dups.py"
            target.write_text(source, encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, "-m", "topdown", "hook"],
                input=json.dumps({"tool_input": {"file_path": str(target)}}),
                cwd=str(root),
                env={**os.environ, "PYTHONPATH": str(ROOT_DIR)},
                capture_output=True,
                text=True,
            )
        self.assertEqual(proc.returncode, 2, msg=proc.stderr)
        self.assertIn("LLM-08", proc.stderr)
        self.assertIn(nl + "Module outline:" + nl, proc.stderr)


class CleanRustAllRules(unittest.TestCase):
    def test_clean_rust_has_no_violations_with_every_default_rule_on(self) -> None:
        source = src(
            "// [entry] Orchestrator",
            "pub fn run_workflow(amount_cents: i64) -> String {",
            "    let net_cents = apply_fee(amount_cents);",
            "    format_usd(net_cents)",
            "}",
            "",
            "// Pure rule",
            "pub fn apply_fee(amount_cents: i64) -> i64 {",
            "    amount_cents - amount_cents / 100",
            "}",
            "",
            "// Leaf",
            "pub fn format_usd(amount_cents: i64) -> String {",
            '    format!("${}.{:02}", amount_cents / 100, amount_cents % 100)',
            "}",
            "",
        )
        self.assertEqual(check_source(source, "clean.rs", None), [])


if __name__ == "__main__":
    unittest.main()
