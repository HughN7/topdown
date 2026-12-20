import importlib.util
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from types import ModuleType

ROOT_DIR = Path(__file__).resolve().parent.parent
EVALS_DIR = ROOT_DIR / "tests" / "checkpoint_evals"

# Rule labels ("RULE" or "RULE/category") that `topdown` must report for each checkpoint fixture.
CHECKPOINT_EXPECTATIONS: tuple[tuple[str, frozenset[str]], ...] = (
    ("cp1_base.py", frozenset()),
    (
        "cp2_naive.py",
        frozenset({"CANON-03/arity", "LLM-08/duplicate-leaf", "CANON-05/nesting-depth"}),
    ),
    ("cp2_clean.py", frozenset()),
    ("cp3_naive.py", frozenset({"CANON-01/order", "CANON-03/state-candidate"})),
    ("cp3_clean.py", frozenset()),
)

CLEAN_CHECKPOINTS: tuple[str, ...] = ("cp1_base.py", "cp2_clean.py", "cp3_clean.py")
EXPECTED_OUTLINE_NAMES: list[str] = [
    "process_payout_batch",
    "settle_eligible_payouts",
    "build_settled_payout",
    "format_usd_cents",
]


def run_topdown(*args: str) -> subprocess.CompletedProcess[str]:
    """Run `python -m topdown ...` from the repo root (this checkout's package)."""
    env = {**os.environ, "PYTHONPATH": str(ROOT_DIR), "PYTHONIOENCODING": "utf-8"}
    return subprocess.run(
        [sys.executable, "-m", "topdown", *args],
        cwd=str(ROOT_DIR),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def check_violations(target: Path) -> list[dict[str, object]]:
    proc = run_topdown("--json", str(target))
    if proc.returncode not in (0, 1):
        raise AssertionError(
            f"topdown --json {target.name} exited {proc.returncode}: {proc.stderr}"
        )
    return json.loads(proc.stdout)["violations"]


def rule_label(violation: dict[str, object]) -> str:
    category = violation.get("category")
    return f"{violation['rule']}/{category}" if category else str(violation["rule"])


class TestCheckpointEvals(unittest.TestCase):
    def test_checkpoint_fixtures_do_not_match_test_glob(self) -> None:
        self.assertEqual(list(EVALS_DIR.glob("test_*.py")), [])
        expected_files = {name for name, _ in CHECKPOINT_EXPECTATIONS}
        actual_files = {path.name for path in EVALS_DIR.glob("*.py")}
        self.assertEqual(actual_files, expected_files)

    def test_topdown_detects_erosion_and_clean_refactors(self) -> None:
        by_file: dict[str, list[dict[str, object]]] = {}
        for filename, expected_rules in CHECKPOINT_EXPECTATIONS:
            violations = check_violations(EVALS_DIR / filename)
            by_file[filename] = violations
            actual_rules = frozenset(rule_label(entry) for entry in violations)
            self.assertEqual(
                actual_rules, expected_rules, msg=f"Unexpected rules for {filename}: {violations}"
            )

        llm08_msgs = [str(v["message"]) for v in by_file["cp2_naive.py"] if v["rule"] == "LLM-08"]
        self.assertEqual(len(llm08_msgs), 1)
        self.assertIn("format_usd_cents", llm08_msgs[0])

        state_msgs = [
            str(v["message"])
            for v in by_file["cp3_naive.py"]
            if rule_label(v) == "CANON-03/state-candidate"
        ]
        self.assertTrue(
            any("is_retrying" in msg and "is_failed" in msg for msg in state_msgs), msg=state_msgs
        )

    def test_clean_checkpoints_emit_valid_outline_dag(self) -> None:
        for filename in CLEAN_CHECKPOINTS:
            target = EVALS_DIR / filename
            proc = run_topdown("--outline", "--json", str(target))
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["schema_version"], 1)
            self.assertEqual(len(payload["files"]), 1)
            assert_valid_outline_dag(
                self, payload["files"][0]["functions"], label=f"{filename} --outline --json"
            )

    def test_clean_checkpoints_execute_behaviorally(self) -> None:
        cp1 = load_checkpoint_module(EVALS_DIR / "cp1_base.py", "checkpoint_eval_cp1_base")
        cp1_requests = (
            cp1.PayoutRequest("acct_a", 10_000, True, True),
            cp1.PayoutRequest("acct_b", 5_000, False, True),
        )
        cp1_saved: list[object] = []
        cp1_summary = cp1.process_payout_batch(
            cp1_requests,
            tier="standard",
            min_fee_cents=150,
            is_dry_run=False,
            save_summary=cp1_saved.append,
        )
        self.assertEqual(cp1_summary.total_net_cents, 9_750)
        self.assertEqual(cp1_summary.formatted_total, "$97.50")
        self.assertEqual(len(cp1_saved), 1)

        cp2 = load_checkpoint_module(EVALS_DIR / "cp2_clean.py", "checkpoint_eval_cp2_clean")
        cp2_requests = (
            cp2.PayoutRequest(
                "acct_fx", 10_000, True, True, tier_override="vip", fx_rate_bps=12_000
            ),
        )
        cp2_summary = cp2.process_payout_batch(
            cp2_requests,
            tier="standard",
            min_fee_cents=150,
            is_dry_run=True,
        )
        self.assertEqual(cp2_summary.total_net_cents, 11_880)
        self.assertEqual(cp2_summary.formatted_total, "$118.80")

        cp3 = load_checkpoint_module(EVALS_DIR / "cp3_clean.py", "checkpoint_eval_cp3_clean")
        cp3_requests = (
            cp3.PayoutRequest("acct_ok", "idem_1", 10_000, True, True),
            cp3.PayoutRequest("acct_dup", "idem_1", 10_000, True, True),
            cp3.PayoutRequest("acct_retry", "idem_2", 10_000, True, True, retry_attempt=1),
            cp3.PayoutRequest("acct_fail", "idem_3", 10_000, True, True, retry_attempt=3),
        )
        cp3_summary = cp3.process_payout_batch(
            cp3_requests,
            tier="standard",
            min_fee_cents=150,
            is_dry_run=True,
        )
        self.assertEqual(cp3_summary.total_net_cents, 9_750)
        self.assertEqual(
            [payout.status for payout in cp3_summary.settled_payouts],
            [
                cp3.PayoutStatus.SETTLED,
                cp3.PayoutStatus.SKIPPED_DUPLICATE,
                cp3.PayoutStatus.RETRYING,
                cp3.PayoutStatus.FAILED,
            ],
        )


def load_checkpoint_module(module_path: Path, module_name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(module_name, module_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load module spec from {module_path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


def assert_valid_outline_dag(
    test_case: unittest.TestCase,
    outline_rows: list[dict[str, object]],
    *,
    label: str,
) -> None:
    test_case.assertEqual([row["name"] for row in outline_rows], EXPECTED_OUTLINE_NAMES, msg=label)
    start_lines = [int(row["start_line"]) for row in outline_rows]
    test_case.assertEqual(start_lines, sorted(start_lines), msg=label)
    test_case.assertEqual(len(set(start_lines)), 4, msg=label)
    for tier_idx, row in enumerate(outline_rows):
        expected_tier = f"L{tier_idx}"
        test_case.assertEqual(row["declared_tier"], "L0" if tier_idx == 0 else None, msg=label)
        test_case.assertEqual(row["valid_tiers"], [expected_tier], msg=label)
    edges_by_name = {str(row["name"]): (row["callers"], row["callees"]) for row in outline_rows}
    test_case.assertEqual(
        edges_by_name["process_payout_batch"],
        ([], ["format_usd_cents", "settle_eligible_payouts"]),
        msg=label,
    )
    test_case.assertEqual(
        edges_by_name["settle_eligible_payouts"],
        (["process_payout_batch"], ["build_settled_payout"]),
        msg=label,
    )
    test_case.assertEqual(
        edges_by_name["build_settled_payout"],
        (["settle_eligible_payouts"], ["format_usd_cents"]),
        msg=label,
    )
    test_case.assertEqual(
        edges_by_name["format_usd_cents"],
        (["build_settled_payout", "process_payout_batch"], []),
        msg=label,
    )


if __name__ == "__main__":
    unittest.main()
