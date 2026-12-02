"""Balance metric (B, F, cap-hugging) for the receipt, and the Balance receipt row."""

from __future__ import annotations

import unittest

from topdown.core.config import TopdownConfig, load_config_from_toml
from topdown.core.ir.builder import build_parsed_file
from topdown.core.models import ParsedFile
from topdown.core.report.balance import (
    CAP_NEAR_LINES,
    Balance,
    balance_of,
    compute_balance,
    merge_tallies,
    tally_balance,
)
from topdown.core.report.coverage import CoverageStats
from topdown.core.report.receipt import (
    BALANCE_DETAILS,
    BALANCE_STATUS,
    CAP_NOT_THE_GOAL,
    ReceiptStats,
    format_verification_receipt,
)

DEFAULT = TopdownConfig()
COVERAGE = CoverageStats(1, 0, (), 0, 0, ())


def src(*lines: str) -> str:
    return "\n".join(lines) + "\n"


def parsed(source: str, path: str = "src/mod.py") -> ParsedFile:
    return build_parsed_file(source, path, path)


def config_from(toml_text: str) -> TopdownConfig:
    config, error = load_config_from_toml(toml_text, "/repo")
    assert error is None, error
    return config


def long_function(name: str, body_lines: int) -> list[str]:
    """A function whose body is exactly `body_lines` code lines (initialise, accumulate, return)."""
    body = ["    total = 0"]
    body += [f"    total += {index}" for index in range(body_lines - 2)]
    body.append("    return total")
    return [f"def {name}(value):", *body]


class BalanceMetricTests(unittest.TestCase):
    def test_b_counts_over_target_lines(self) -> None:
        source = src(*long_function("wide", 66), "", "def small(value):", "    return value + 1")
        balance = compute_balance([parsed(source)], DEFAULT)
        self.assertEqual(balance.b_share, 67 / 69)

    def test_module_over_file_target_counts_whole_file(self) -> None:
        config = config_from("[thresholds]\nfile_lines = { target = 3, max = 800 }\n")
        source = src(
            "def one(value):", "    return value", "", "def two(value):", "    return value + 1"
        )
        balance = compute_balance([parsed(source)], config)
        self.assertEqual(balance.b_share, 1.0)

    def test_f_share(self) -> None:
        source = src(
            "def _leaf(value):",
            "    return value + 1",
            "",
            "def run(value):",
            "    return _leaf(value)",
            "",
            "def other(value):",
            "    total = value * 2",
            "    return total",
        )
        balance = compute_balance([parsed(source)], DEFAULT)
        self.assertEqual(balance.functions, 3)
        self.assertAlmostEqual(balance.f_share, 1 / 3)

    def test_cap_hugging_counts_76_to_80(self) -> None:
        source = src(
            *long_function("at_75", 75),
            *long_function("at_76", 76),
            *long_function("at_80", 80),
            *long_function("at_81", 81),
        )
        balance = compute_balance([parsed(source)], DEFAULT)
        self.assertEqual(balance.cap_hugging, 2)
        self.assertEqual(balance.median_body, 78)

    def test_type_within_five_lines_of_cap_counts(self) -> None:
        config = config_from("[thresholds]\ntype_lines = { target = 2, max = 6 }\n")
        source = src("class Shape:", "    def area(self):", "        return 1")
        balance = compute_balance([parsed(source)], config)
        self.assertEqual(balance.cap_hugging, 1)
        self.assertEqual(balance.b_share, 1.0)

    def test_empty_input_is_all_zero(self) -> None:
        self.assertEqual(compute_balance([], DEFAULT), Balance(0.0, 0.0, 0, 0, 0))

    def test_pooled_tallies_match_one_pass(self) -> None:
        first = parsed(src(*long_function("wide", 66)), "src/a.py")
        second = parsed(src("def _leaf(value):", "    return value + 1"), "src/b.py")
        pooled = balance_of(
            merge_tallies([tally_balance([first], DEFAULT), tally_balance([second], DEFAULT)])
        )
        self.assertEqual(pooled, compute_balance([first, second], DEFAULT))


class BalanceReceiptRowTests(unittest.TestCase):
    def test_receipt_has_balance_row(self) -> None:
        stats = ReceiptStats(1, 0, False, 0, COVERAGE, balance=Balance(0.123, 0.05, 3, 40, 14))
        text = format_verification_receipt(stats, [])
        status = BALANCE_STATUS.format(b_share="12.3%", f_share="5.0%", ceiling="10%", over="")
        details = BALANCE_DETAILS.format(median=14, hugging=3, near=CAP_NEAR_LINES)
        self.assertIn(f"| **Balance** | {status} | {details}{CAP_NOT_THE_GOAL} |", text)

    def test_f_over_ceiling_is_marked_in_status(self) -> None:
        stats = ReceiptStats(1, 0, False, 0, COVERAGE, balance=Balance(0.0, 0.14, 0, 10, 9))
        text = format_verification_receipt(stats, [])
        status = BALANCE_STATUS.format(
            b_share="0.0%", f_share="14.0%", ceiling="10%", over=" (F over ceiling)"
        )
        self.assertIn(f"| {status} |", text)
        self.assertNotIn("the cap is not the goal", text)

    def test_no_balance_row_without_balance(self) -> None:
        text = format_verification_receipt(ReceiptStats(1, 0, False, 0, COVERAGE), [])
        self.assertNotIn("**Balance**", text)


if __name__ == "__main__":
    unittest.main()
