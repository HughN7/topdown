"""CANON-01/order follows the project's order direction: callers-first or callees-first."""

from __future__ import annotations

import json
import re
import tempfile
import unittest
from pathlib import Path
from typing import Any

from topdown.core.config import load_config_from_toml
from topdown.core.ir.builder import build_parsed_file
from topdown.core.report.narrow import dict_rows
from topdown.core.report.xray import xray_payload
from topdown.core.rules import canon01_layout
from topdown.core.rules.registry import evaluate_parsed_file

from ._oracle import outline_rows, parse, run_cli

CF = 'order = "callees-first"\n'
DF = None
HELPER_FIRST = "def leaf() -> int:\n    return 1\n\n\ndef caller() -> int:\n    return leaf()\n"
CALLER_FIRST = "def caller() -> int:\n    return leaf()\n\n\ndef leaf() -> int:\n    return 1\n"
CF_CALLER_MSG = (
    "'caller' calls 'leaf' defined below it (line 5) -> move 'leaf' above 'caller' "
    "for callees-first order."
)
DF_CALLER_MSG = (
    "'caller' calls 'leaf' defined above it (line 1) -> move 'leaf' below 'caller' "
    "for top-down order."
)
BADGE = re.compile(r"^\s*\[(L\d|-)\] (\w+) \(L", re.MULTILINE)
# The same three functions, once leaf-first (callees-first, L0 at the bottom) and once run-first.
CF_LAYOUT = (
    "# [L2]\ndef leaf() -> int:\n    return 1\n\n\n"
    "# [L1]\ndef middle() -> int:\n    return leaf() + 1\n\n\n"
    "# [L0]\ndef run() -> int:\n    return middle()\n"
)
DF_LAYOUT = (
    "# [L0]\ndef run() -> int:\n    return middle()\n\n\n"
    "# [L1]\ndef middle() -> int:\n    return leaf() + 1\n\n\n"
    "# [L2]\ndef leaf() -> int:\n    return 1\n"
)


# [L0] Order-Category Messages For One Source, Config Built From The Given topdown.toml Text
def order_findings(source: str, path: str, toml: str | None) -> list[str]:
    config, error = load_config_from_toml(toml, "/repo")
    assert error is None, error
    found = evaluate_parsed_file(
        build_parsed_file(source, path, path),
        config,
        block_rules=canon01_layout.BLOCK_RULES,
        file_rules=(),
    )
    return [violation.message for violation in found if violation.category == "order"]


# [L0] Write Files Under A Root, Creating Parent Folders
def write_tree(root: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")


# [L1] Strip Every Key That Names A Line Number, Recursively
def without_lines(node: Any) -> Any:
    if isinstance(node, dict):
        return {key: without_lines(value) for key, value in node.items() if "line" not in key}
    if isinstance(node, list):
        return [without_lines(item) for item in node]
    return node


# [L1] Function Name To Tier Badge For One Project Scanned With A Given topdown.toml And Source
def layout_outputs(toml: str, source: str) -> tuple[dict[str, str], dict[str, Any]]:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        write_tree(root, {"topdown.toml": toml, "src/order.py": source})
        xray_text = run_cli("--xray", ".", cwd=root).stdout
        plan = json.loads(run_cli("--refactor-plan", "--json", ".", cwd=root).stdout)
    badges = {name: tier for tier, name in BADGE.findall(xray_text)}
    return badges, without_lines(plan)


# [L1] CANON-01/order Messages Per Relative Path From One --json Scan
def order_messages(stdout: str) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for row in json.loads(stdout)["violations"]:
        if row["category"] == "order":
            found.setdefault(row["path"], []).append(row["message"])
    return found


class OrderDirectionTests(unittest.TestCase):
    def test_helper_first_is_clean_under_callees_first(self) -> None:
        self.assertEqual(order_findings(HELPER_FIRST, "src/order.py", CF), [])

    def test_caller_first_flags_under_callees_first(self) -> None:
        self.assertEqual(
            order_findings(CALLER_FIRST, "src/order.py", CF),
            [
                "'caller' calls 'leaf' defined below it (line 5) -> move 'leaf' above 'caller' "
                "for callees-first order."
            ],
        )

    def test_callers_first_message_unchanged(self) -> None:
        self.assertEqual(
            order_findings(HELPER_FIRST, "src/order.py", DF),
            [
                "'caller' calls 'leaf' defined above it (line 1) -> move 'leaf' below 'caller' "
                "for top-down order."
            ],
        )

    def test_swift_members_flip(self) -> None:
        source = (
            "final class Cart {\n"
            "    func total() -> Int {\n"
            "        return sum(1)\n"
            "    }\n"
            "\n"
            "    func sum(_ base: Int) -> Int {\n"
            "        let a = base + 1\n"
            "        let b = a + 1\n"
            "        return b\n"
            "    }\n"
            "}\n"
        )
        self.assertEqual(
            order_findings(source, "Cart.swift", CF),
            [
                "'total' calls 'sum' defined below it (line 6) -> move 'sum' above 'total' "
                "for callees-first order."
            ],
        )
        self.assertEqual(order_findings(source, "Cart.swift", DF), [])

    def test_swift_extension_shares_the_domain_under_callees_first(self) -> None:
        source = (
            "final class Cart {\n"
            "    func total(_ n: Int) -> Int {\n"
            "        let a = n + 1\n"
            "        let b = a + 1\n"
            "        return grow(b)\n"
            "    }\n"
            "}\n"
            "\n"
            "extension Cart {\n"
            "    func grow(_ n: Int) -> Int {\n"
            "        let a = n + 1\n"
            "        let b = a * 2\n"
            "        return b\n"
            "    }\n"
            "}\n"
        )
        self.assertEqual(
            order_findings(source, "Cart.swift", CF),
            [
                "'total' calls 'grow' defined below it (line 10) -> move 'grow' above 'total' "
                "for callees-first order."
            ],
        )

    def test_rust_impl_flip(self) -> None:
        source = (
            "struct Cart { n: u32 }\n"
            "\n"
            "impl Cart {\n"
            "    fn grow(&self, by: u32) -> u32 {\n"
            "        let a = self.n + by;\n"
            "        a + 1\n"
            "    }\n"
            "\n"
            "    pub fn total(&self) -> u32 {\n"
            "        self.grow(2)\n"
            "    }\n"
            "}\n"
        )
        self.assertEqual(order_findings(source, "src/cart.rs", CF), [])
        self.assertEqual(len(order_findings(source, "src/cart.rs", DF)), 1)

    def test_c_callees_first_has_no_prototype_findings(self) -> None:
        caller_first = (
            "int caller(void) { return leaf(); }\n\nstatic int leaf(void) { return 1; }\n"
        )
        self.assertEqual(
            order_findings(caller_first, "src/a.c", CF),
            [
                "'caller' calls 'leaf' defined below it (line 3) -> move 'leaf' above 'caller' "
                "for callees-first order."
            ],
        )
        helper_first = (
            "static int leaf(void) { return 1; }\n\nint caller(void) { return leaf(); }\n"
        )
        self.assertEqual(order_findings(helper_first, "src/a.c", CF), [])

    def test_cycles_exempt_in_both_directions(self) -> None:
        source = "def ping(n):\n    return pong(n)\n\n\ndef pong(n):\n    return ping(n)\n"
        self.assertEqual(order_findings(source, "src/cycle.py", CF), [])
        self.assertEqual(order_findings(source, "src/cycle.py", DF), [])


class ReportTierTests(unittest.TestCase):
    def test_report_tiers_do_not_depend_on_position(self) -> None:
        run_first = "def run() -> int:\n    return step()\n\n\ndef step() -> int:\n    return 1\n"
        step_first = "def step() -> int:\n    return 1\n\n\ndef run() -> int:\n    return step()\n"
        tiers = {r["name"]: r["valid_tiers"] for r in outline_rows(run_first, "m.py")}
        mirror = {r["name"]: r["valid_tiers"] for r in outline_rows(step_first, "m.py")}
        self.assertEqual(tiers, mirror)
        self.assertEqual(tiers["run"][0], "L0")
        xray_tiers = {
            r["name"]: r["declared_tier"]
            for r in dict_rows(xray_payload(parse(DF_LAYOUT, "m.py")).get("functions"))
        }
        xray_mirror = {
            r["name"]: r["declared_tier"]
            for r in dict_rows(xray_payload(parse(CF_LAYOUT, "m.py")).get("functions"))
        }
        self.assertEqual(xray_tiers, xray_mirror)
        self.assertEqual(xray_tiers, {"leaf": "L2", "middle": "L1", "run": "L0"})

    def test_xray_and_refactor_plan_do_not_depend_on_position(self) -> None:
        callees_badges, callees_plan = layout_outputs(
            'require_tier_tags = false\norder = "callees-first"\n', CF_LAYOUT
        )
        callers_badges, callers_plan = layout_outputs("require_tier_tags = false\n", DF_LAYOUT)
        self.assertEqual(callees_badges, {"leaf": "L2", "middle": "L1", "run": "L0"})
        self.assertEqual(callees_badges, callers_badges)
        self.assertEqual(callees_plan, callers_plan)
        self.assertEqual(callees_plan["queue"][0]["violations_count"], 0)


class WorkspaceOrderTests(unittest.TestCase):
    def test_workspace_root_order_applies_to_root_only(self) -> None:
        root_toml = 'require_tier_tags = false\norder = "callees-first"\n\n[workspace]\n'
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".git").mkdir()
            write_tree(
                root,
                {
                    "topdown.toml": root_toml,
                    "src/root.py": CALLER_FIRST,
                    "pkg/topdown.toml": "require_tier_tags = false\n",
                    "pkg/src/member.py": HELPER_FIRST,
                },
            )
            whole = order_messages(run_cli("--json", ".", cwd=root).stdout)
            member = order_messages(run_cli("--json", ".", cwd=root / "pkg").stdout)
        # Paths are relative to each file's governing root: the member's is relative to pkg/.
        self.assertEqual(whole, {"src/root.py": [CF_CALLER_MSG], "src/member.py": [DF_CALLER_MSG]})
        self.assertEqual(member, {"src/member.py": [DF_CALLER_MSG]})


if __name__ == "__main__":
    unittest.main()
