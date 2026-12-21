"""Unit tests for N7 call-depth exemptions and single-chain reporting."""

from __future__ import annotations

import unittest

from tests.unit._oracle import check_source


def _depth_findings(source: str, path: str) -> list[tuple[int, str]]:
    return [
        (item.line, item.message)
        for item in check_source(source, path)
        if item.rule == "CANON-01" and item.category == "call-depth"
    ]


def _py_chain(names: list[str], *, leaf_statements: int = 4, stage_statements: int = 4) -> str:
    parts: list[str] = []
    for idx, name in enumerate(names):
        if idx + 1 < len(names):
            parts.append(_py_stage(name, names[idx + 1], statements=stage_statements))
        else:
            parts.append(_py_stage(name, None, statements=leaf_statements))
    return "".join(parts)


def _py_stage(name: str, callee: str | None, *, statements: int = 4) -> str:
    lines = [f"def {name}(value: int) -> int:"]
    for idx in range(1, statements):
        lines.append(f"    step_{idx} = value + {idx}")
    if callee is None:
        lines.append(f"    return step_{statements - 1}" if statements > 1 else "    return value")
    else:
        lines.append(
            f"    return {callee}(step_{statements - 1})"
            if statements > 1
            else f"    return {callee}(value)"
        )
    return "\n".join(lines) + "\n\n"


class ArgparseRootExemptionTests(unittest.TestCase):
    def test_argparse_namespace_root_skips_first_hop(self) -> None:
        source = (
            "import argparse\n\n"
            "def run_status(args: argparse.Namespace) -> int:\n"
            "    extra = args.verbose\n"
            "    mode = 1 if extra else 0\n"
            "    return stage_a(mode)\n\n" + _py_chain(["stage_a", "stage_b", "stage_c", "stage_d"])
        )
        self.assertEqual(_depth_findings(source, "status_cmd.py"), [])

    def test_imported_bare_namespace_root_skips_first_hop(self) -> None:
        source = (
            "from argparse import Namespace\n\n"
            "def run_audit(args: Namespace) -> int:\n"
            "    flag = int(bool(args))\n"
            "    return stage_a(flag)\n\n" + _py_chain(["stage_a", "stage_b", "stage_c", "stage_d"])
        )
        self.assertEqual(_depth_findings(source, "audit_cmd.py"), [])

    def test_stringified_argparse_namespace_root_skips_first_hop(self) -> None:
        source = (
            "from __future__ import annotations\n\n"
            "def run_sync(args: 'argparse.Namespace') -> int:\n"
            "    flag = int(bool(args))\n"
            "    return stage_a(flag)\n\n" + _py_chain(["stage_a", "stage_b", "stage_c", "stage_d"])
        )
        self.assertEqual(_depth_findings(source, "sync_cmd.py"), [])

    def test_bare_namespace_without_argparse_import_is_not_exempt(self) -> None:
        source = (
            "from custom_types import Namespace\n\n"
            "def run_job(args: Namespace) -> int:\n"
            "    step_one = 1\n"
            "    step_two = step_one + int(bool(args))\n"
            "    return stage_a(step_two)\n\n"
            + _py_chain(["stage_a", "stage_b", "stage_c", "stage_d"])
        )
        findings = _depth_findings(source, "job.py")
        self.assertEqual(len(findings), 1)
        self.assertIn("'run_job' reaches call depth 4", findings[0][1])

    def test_argparse_root_with_in_file_caller_is_not_exempt(self) -> None:
        source = (
            "import argparse\n\n"
            "def main(args: argparse.Namespace) -> int:\n"
            "    return run_job(args)\n\n"
            "def run_job(args: argparse.Namespace) -> int:\n"
            "    step_one = 1\n"
            "    step_two = step_one + int(bool(args))\n"
            "    return stage_a(step_two)\n\n"
            + _py_chain(["stage_a", "stage_b", "stage_c", "stage_d"])
        )
        findings = _depth_findings(source, "cli.py")
        self.assertEqual(len(findings), 1)
        self.assertIn("'run_job' reaches call depth 4", findings[0][1])

    def test_argparse_root_above_over_limit_callee_reports_callee_once(self) -> None:
        source = (
            "import argparse\n\n"
            "def run_config(args: argparse.Namespace) -> int:\n"
            "    step_one = 1\n"
            "    return apply_set(step_one + int(bool(args)))\n\n"
            + _py_chain(["apply_set", "stage_b", "stage_c", "stage_d", "stage_e"])
        )
        findings = _depth_findings(source, "config_cmd.py")
        self.assertEqual(len(findings), 1)
        self.assertIn("'apply_set' reaches call depth 4", findings[0][1])


class PassThroughExemptionTests(unittest.TestCase):
    def test_return_call_wrapper_is_exempt_and_not_reported(self) -> None:
        source = (
            _py_stage("caller", "wrap", statements=4)
            + 'def wrap(value: int) -> int:\n    """Forward."""\n    return stage_a(value)\n\n'
            + _py_chain(["stage_a", "stage_b", "stage_c"])
        )
        self.assertEqual(_depth_findings(source, "wrap.py"), [])

    def test_return_call_or_default_wrapper_is_exempt(self) -> None:
        source = (
            _py_stage("caller", "wrap", statements=4) + "def wrap(value: int) -> int:\n"
            '    """Fallback."""\n'
            "    return stage_a(value) or 0\n\n" + _py_chain(["stage_a", "stage_b", "stage_c"])
        )
        self.assertEqual(_depth_findings(source, "wrap_or.py"), [])

    def test_try_except_guard_wrapper_is_exempt(self) -> None:
        source = (
            _py_stage("caller", "guard", statements=4)
            + "def guard(value: int) -> int:\n"
            + '    """Guard."""\n'
            + "    try:\n"
            + "        return stage_a(value)\n"
            + "    except ValueError:\n"
            + "        return -1\n\n"
            + _py_chain(["stage_a", "stage_b", "stage_c"])
        )
        self.assertEqual(_depth_findings(source, "guard.py"), [])

    def test_stacked_wrappers_above_depth_three_are_not_reported(self) -> None:
        source = (
            "def outer_wrap(value: int) -> int:\n    return inner_wrap(value)\n\n"
            "def inner_wrap(value: int) -> int:\n    return stage_a(value) or 0\n\n"
            + _py_chain(["stage_a", "stage_b", "stage_c", "stage_d"])
        )
        self.assertEqual(_depth_findings(source, "roles.py"), [])

    def test_stacked_wrappers_inside_real_chain_report_deepest_real_caller(self) -> None:
        source = (
            _py_stage("config_warnings", "advisor_job_warnings")
            + _py_stage("advisor_job_warnings", "read_advisor_jobs")
            + _py_stage("read_advisor_jobs", "advisor_tier_names")
            + "def advisor_tier_names(value: int) -> int:\n    return resolved_tiers(value)\n\n"
            + "def resolved_tiers(value: int) -> int:\n    return read_tiers(value) or 0\n\n"
            + _py_chain(["read_tiers", "parse_a", "parse_b", "parse_c"])
        )
        findings = _depth_findings(source, "roles.py")
        self.assertEqual(len(findings), 1)
        self.assertIn("'read_advisor_jobs' reaches call depth 4", findings[0][1])

    def test_non_pass_through_shapes_still_count(self) -> None:
        cases = {
            "arith": "def wrap(value: int) -> int:\n    return stage_a(value) + 1\n\n",
            "and_op": "def wrap(value: int) -> int:\n    return stage_a(value) and 1\n\n",
            "finally": (
                "def wrap(value: int) -> int:\n"
                "    try:\n        return stage_a(value)\n"
                "    except ValueError:\n        return 0\n"
                "    finally:\n        assert value >= 0\n\n"
            ),
            "two_excepts": (
                "def wrap(value: int) -> int:\n"
                "    try:\n        return stage_a(value)\n"
                "    except ValueError:\n        return 0\n"
                "    except KeyError:\n        return 1\n\n"
            ),
            "swallow_pass": (
                "def wrap(value: int) -> int:\n"
                "    try:\n        return stage_a(value)\n"
                "    except ValueError:\n        pass\n\n"
            ),
        }
        for label, wrapper in cases.items():
            with self.subTest(case=label):
                source = (
                    _py_stage("caller", "wrap", statements=4)
                    + wrapper
                    + _py_chain(["stage_a", "stage_b", "stage_c"])
                )
                findings = _depth_findings(source, f"{label}.py")
                self.assertEqual(len(findings), 1)
                self.assertIn("'caller' reaches call depth 4", findings[0][1])

    def test_typescript_pass_through_shapes(self) -> None:
        source = (
            "export function caller(val: number): number {\n"
            "  const first = val + 1;\n"
            "  const second = first * 2;\n"
            "  const third = second - 1;\n"
            "  return guard(third);\n"
            "}\n"
            "function guard(val: number): number {\n"
            "  try { return wrapOr(val); } catch { return 0; }\n"
            "}\n"
            "function wrapOr(val: number): number {\n"
            "  return wrapNull(val) || 0;\n"
            "}\n"
            "function wrapNull(val: number): number {\n"
            "  return stepA(val) ?? 0;\n"
            "}\n"
            "function stepA(val: number): number {\n"
            "  const a = val + 1;\n  const b = a + 1;\n  const c = b + 1;\n  return stepB(c);\n"
            "}\n"
            "function stepB(val: number): number {\n"
            "  const a = val + 1;\n  const b = a + 1;\n  const c = b + 1;\n  return stepC(c);\n"
            "}\n"
            "function stepC(val: number): number {\n"
            "  const a = val + 1;\n  const b = a + 1;\n  const c = b + 1;\n  return c;\n"
            "}\n"
        )
        self.assertEqual(_depth_findings(source, "wrap.ts"), [])

    def test_pass_through_cycle_terminates_cleanly(self) -> None:
        source = (
            "def alpha(value: int) -> int:\n    return beta(value)\n\n"
            "def beta(value: int) -> int:\n    return alpha(value)\n\n"
            "def caller(value: int) -> int:\n    return alpha(value) + 1\n"
        )
        self.assertEqual(_depth_findings(source, "cycle_wrap.py"), [])


class TrivialLeafExemptionTests(unittest.TestCase):
    def test_three_statement_leaf_with_docstring_is_exempt(self) -> None:
        leaf = (
            "def leaf(value: int) -> int:\n"
            '    """Ignore docstring."""\n'
            "    first = value + 1\n"
            "    second = first * 2\n"
            "    return second\n"
        )
        source = _py_chain(["entry", "step_a", "step_b", "step_c"]) + leaf
        self.assertEqual(_depth_findings(source, "leaf3.py"), [])

    def test_four_statement_leaf_is_not_exempt(self) -> None:
        source = _py_chain(
            ["entry", "step_a", "step_b", "step_c", "leaf"],
            leaf_statements=4,
            stage_statements=4,
        )
        findings = _depth_findings(source, "leaf4.py")
        self.assertEqual(len(findings), 1)
        self.assertIn("'entry' reaches call depth 4", findings[0][1])

    def test_short_function_with_local_call_is_not_trivial_leaf(self) -> None:
        source = _py_chain(
            ["entry", "step_a", "step_b", "step_c", "leaf"],
            leaf_statements=4,
            stage_statements=4,
        ).replace(
            "def step_c(value: int) -> int:\n"
            "    step_1 = value + 1\n"
            "    step_2 = value + 2\n"
            "    step_3 = value + 3\n"
            "    return leaf(step_3)",
            "def step_c(value: int) -> int:\n    return leaf(value) + 1",
        )
        findings = _depth_findings(source, "nonleaf.py")
        self.assertEqual(len(findings), 1)
        self.assertIn("'entry' reaches call depth 4", findings[0][1])


class SingleChainAndEntryTagTests(unittest.TestCase):
    def test_linear_chain_reports_only_deepest_over_limit_node(self) -> None:
        source = _py_chain(["node_a", "node_b", "node_c", "node_d", "node_e", "node_f"])
        findings = _depth_findings(source, "chain.py")
        self.assertEqual(len(findings), 1)
        self.assertIn("'node_b' reaches call depth 4", findings[0][1])

    def test_branching_over_limit_chains_each_report_their_deepest_node(self) -> None:
        shared_tail = _py_chain(["tail_a", "tail_b", "tail_c", "tail_d"])
        other_tail = _py_chain(["alt_a", "alt_b", "alt_c", "alt_d"])
        source = (
            "def root(value: int) -> int:\n"
            "    first = branch_one(value)\n"
            "    second = branch_two(value)\n"
            "    return first + second\n\n"
            + _py_stage("branch_one", "tail_a")
            + _py_stage("branch_two", "alt_a")
            + shared_tail
            + other_tail
        )
        names = [msg.split("'")[1] for _line, msg in _depth_findings(source, "branch.py")]
        self.assertEqual(names, ["branch_one", "branch_two"])

    def test_entry_tag_does_not_reset_depth(self) -> None:
        source = "# [entry] Entrypoint\n" + _py_chain(
            ["entry", "step_a", "step_b", "step_c", "leaf"]
        )
        findings = _depth_findings(source, "entry_no_reset.py")
        self.assertEqual(len(findings), 1)
        self.assertIn("'entry' reaches call depth 4", findings[0][1])


class SwiftOperatorExpressionTests(unittest.TestCase):
    def test_swift_operator_expression_is_not_a_pass_through(self) -> None:
        # tree-sitter-swift reads `a() + b()` as a call, but it is real work, not a wrapper.
        names = ["run", "one", "two", "three"]
        lines = ["final class Pipeline {", "    var log: [Int] = []", ""]
        lines += ["    func run() -> Int { let seed = 0; return seed + one() }", ""]
        for name, callee in zip(names[1:], names[2:] + ["leaf"], strict=True):
            lines += [
                f"    func {name}() -> Int {{",
                f"        log.removeLast() + {callee}()",
                "    }",
                "",
            ]
        lines += ["    func leaf() -> Int {", "        let first = 1", "        let second = 2"]
        lines += ["        let third = 3", "        return first + second + third", "    }", "}"]
        source = "\n".join(lines) + "\n"
        findings = _depth_findings(source, "Pipeline.swift")
        self.assertEqual(len(findings), 1, findings)
        self.assertIn("'run' reaches call depth 4", findings[0][1])


if __name__ == "__main__":
    unittest.main()
