"""Task 2.1a wiring tests: registry coverage, CLI flags and exit codes, and lane carry-overs."""

from __future__ import annotations

import contextlib
import inspect
import io
import json
import os
import re
import tempfile
import unittest
from collections.abc import Iterator
from pathlib import Path
from unittest import mock

from topdown.core.config import TopdownConfig, load_config_from_toml
from topdown.core.ir.builder import build_parsed_file
from topdown.core.models import VALID_RULE_CATEGORIES, VALID_RULE_IDS
from topdown.core.report import tier_bounds
from topdown.core.report.receipt import RECEIPT_HEADING
from topdown.core.rules import canon01_tiers
from topdown.core.rules.registry import BLOCK_RULES, FILE_RULES, evaluate_parsed_file
from topdown.core.rules.rule_types import PlainBlockRule
from topdown.shell import hook
from topdown.shell.cli import main_entry

PY_NO_TAGS = (
    "def entry(value: int) -> int:\n    return helper(value)\n\n\n"
    "def helper(value: int) -> int:\n    return value\n"
)
RUST_TEST_MOD = (
    "pub fn real(count: usize) -> usize {\n    count\n}\n\n"
    "#[cfg(test)]\nmod tests {\n    // TODO: cleanup\n"
    + "".join(
        f"    #[test]\n    fn case_{idx}() {{\n        let v = Some({idx}).unwrap();\n"
        f"        assert_eq!(v, {idx});\n    }}\n"
        for idx in range(20)
    )
    + "}\n"
)
BRANCHY = (
    "def branchy(left: int, right: int) -> int:\n"
    + "".join(
        f"    if left == {idx} and right == {idx}:\n        return {idx}\n" for idx in range(6)
    )
    + "    return 0\n"
)

OFF_CONFIG = 'max_complexity = 5\ncomplexity_mode = "off"\n'
EXHAUSTIVE_CONFIG = '[boundaries]\npure_dirs = ["core"]\nexhaustive_dirs = true\n'
ERROR_CONFIG = 'complexity_mode = "error"\nmax_complexity = 5\n'


def _config(text: str = "") -> TopdownConfig:
    config, error = load_config_from_toml(text, "/proj")
    assert error is None, error
    return config


@contextlib.contextmanager
def _temp_project(files: dict[str, str]) -> Iterator[Path]:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        for rel, text in files.items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(text, "utf-8")
        yield root


def _run(*argv: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main_entry(list(argv))
    return code, out.getvalue(), err.getvalue()


def _rules(source: str, path: str, config_text: str = "") -> list[tuple[str, str | None]]:
    parsed = build_parsed_file(source, path, f"/proj/{path}")
    found = evaluate_parsed_file(parsed, _config(config_text))
    return [(entry.rule, entry.category) for entry in found]


class RegistryWiringTests(unittest.TestCase):
    def test_every_rule_and_category_is_registered(self) -> None:
        specs = [rule.spec for rule in (*BLOCK_RULES, *FILE_RULES)]
        registered = {spec.rule for spec in specs} | {spec.key for spec in specs}
        implicit = {"CANON-08", "LLM-08/duplicate-function", "CANON-02/layer-import"} | {
            key for key in VALID_RULE_CATEGORIES if key.startswith("CANON-08")
        }
        self.assertEqual((VALID_RULE_IDS | VALID_RULE_CATEGORIES) - registered, implicit)

    def test_no_unused_config_params(self) -> None:
        offenders: list[str] = []
        for rule in BLOCK_RULES:
            if isinstance(rule, PlainBlockRule):
                if len(inspect.signature(rule.check).parameters) != 1:
                    offenders.append(f"{rule.spec.key}: plain checker takes config")
            elif len(re.findall(r"\bconfig\b", inspect.getsource(rule.check))) < 2:
                offenders.append(f"{rule.spec.key}: config parameter unused")
        self.assertEqual(offenders, [])

    def test_report_tier_bounds_share_the_canon01_math(self) -> None:
        self.assertIs(tier_bounds.TierBounds, canon01_tiers.TierBounds)
        source = "def top() -> int:\n    return mid()\n\n\ndef mid() -> int:\n    return 1\n"
        parsed = build_parsed_file(source, "a.py", "/proj/a.py")
        bounds = tier_bounds.block_tier_bounds(parsed.blocks[0])
        self.assertEqual({key[0]: val.d_max for key, val in bounds.items()}, {"top": 0, "mid": 1})


class CarryOverTests(unittest.TestCase):
    def test_hook_honors_threshold_change_with_real_rules(self) -> None:
        sample = (
            "def entry(value: int) -> int:\n"
            "    total = value\n"
            "    total += 1\n"
            "    total += 2\n"
            "    return total\n"
        )
        with _temp_project(
            {"topdown.toml": "[thresholds]\nmax_function_lines = 10\n", "m.py": sample}
        ) as root:
            payload = json.dumps({"tool_input": {"file_path": str(root / "m.py")}})
            err = io.StringIO()
            with contextlib.redirect_stderr(err), contextlib.chdir(root):
                code = hook.run_hook_payload(payload)
            self.assertEqual((code, err.getvalue()), (0, ""))
            (root / "topdown.toml").write_text("[thresholds]\nmax_function_lines = 3\n", "utf-8")
            err = io.StringIO()
            with contextlib.redirect_stderr(err), contextlib.chdir(root):
                code = hook.run_hook_payload(payload)
            self.assertEqual(code, 2)
            self.assertIn("CANON-01", err.getvalue())

    def test_unmapped_dir_waiver_is_not_stale_when_exhaustive_dirs_is_off(self) -> None:
        source = (
            '# topdown-ignore(CANON-02/unmapped-dir, reason="legacy dir for tests")\nVALUE = 1\n'
        )
        self.assertEqual(_rules(source, "pkg/mod.py", ""), [])
        exhaustive = EXHAUSTIVE_CONFIG
        self.assertEqual(
            _rules(
                '# topdown-ignore(CANON-02/unmapped-dir, reason="x for tests")\nVALUE = 1\n',
                "core/a.py",
                exhaustive,
            ),
            [("CANON-08", "stale-waiver")],
        )

    def test_rust_cfg_test_module_is_exempt_from_debt_and_size_rules(self) -> None:
        found = _rules(RUST_TEST_MOD, "src/lib.rs")
        flagged = {rule for rule, _ in found if rule in {"LLM-02", "LLM-06", "CANON-01"}}
        self.assertEqual(flagged, set())

    def test_rule_id_and_standard_prefixes_are_not_tracker_links(self) -> None:
        source = (
            "# TODO: fix CANON-02\n# TODO: UTF-8\n# FIXME: HTTP-500\n"
            "def leaf(value: int) -> int:\n    return value\n"
        )
        found = [
            entry.line
            for entry in evaluate_parsed_file(
                build_parsed_file(source, "src/a.py", "/proj/src/a.py"),
                _config(""),
            )
            if (entry.rule, entry.category) == ("LLM-06", "unlinked-todo")
        ]
        self.assertEqual(found, [1, 2, 3])


class ComplexityModeTests(unittest.TestCase):
    def test_advisory_warns_error_blocks_off_is_silent(self) -> None:
        base = "require_tier_tags = false\nmax_complexity = 5\n"
        self.assertEqual(_complexity_levels(base), ["warn"])
        self.assertEqual(_complexity_levels(base + 'complexity_mode = "error"\n'), ["block"])
        self.assertEqual(_complexity_levels(base + 'complexity_mode = "off"\n'), [])


def _complexity_levels(config_text: str) -> list[str]:
    parsed = build_parsed_file(BRANCHY, "a.py", "/proj/a.py")
    return [
        entry.level
        for entry in evaluate_parsed_file(parsed, _config(config_text))
        if (entry.rule, entry.category) == ("CANON-05", "complexity")
    ]


class CliModeTests(unittest.TestCase):
    FILES = {"topdown.toml": "require_tier_tags = false\nmax_complexity = 5\n", "a.py": BRANCHY}

    def test_mode_conflicts_and_churn_without_plan_exit_2(self) -> None:
        with _temp_project(self.FILES) as root:
            target = str(root)
            for argv in (
                ("--outline", "--xray", target),
                ("--receipt", "--outline", target),
                ("--churn", target),
                (
                    "--write-baseline",
                    str(root / "b.json"),
                    "--baseline",
                    str(root / "b.json"),
                    target,
                ),
                ("--baseline", str(root / "x.json"), "--outline", target),
            ):
                code, _, err = _run(*argv)
                self.assertEqual(code, 2, argv)
                self.assertNotIn("Traceback", err)

    def test_receipt_exit_codes_and_advisory_hotspots(self) -> None:
        with _temp_project(self.FILES) as root:
            code, out, _ = _run("--receipt", str(root))
            self.assertEqual(code, 0)
            self.assertIn(RECEIPT_HEADING, out)
            self.assertIn("Complexity Hotspots", out)
        with _temp_project(
            {
                **self.FILES,
                "topdown.toml": OFF_CONFIG,
            }
        ) as root:
            self.assertNotIn("Complexity Hotspots", _run("--receipt", str(root))[1])

    def test_baseline_write_then_ratchet(self) -> None:
        files = {
            **self.FILES,
            "topdown.toml": ERROR_CONFIG,
        }
        with _temp_project(files) as root:
            baseline = root / "base.json"
            code, _, err = _run("--write-baseline", str(baseline), str(root))
            self.assertEqual(code, 0)
            self.assertIn("baseline entries to", err)
            self.assertEqual(_run(str(root))[0], 1)
            code, out, _ = _run("--json", "--baseline", str(baseline), str(root))
            envelope = json.loads(out)
            self.assertEqual((code, envelope["violations"]), (0, []))
            self.assertGreater(envelope["baseline_suppressed"], 0)

    def test_refactor_plan_with_churn_and_changed(self) -> None:
        with _temp_project(self.FILES) as root:
            code, out, _ = _run("--refactor-plan", "--churn", "--json", str(root))
            plan = json.loads(out)
            self.assertEqual(code, 0)
            self.assertEqual(plan["queue"][0]["path"], "a.py")
            self.assertIn("churn_commits", plan["queue"][0])
            self.assertEqual(_run("--refactor-plan", "--json", str(root))[0], 0)

    def test_outline_xray_and_default_envelope(self) -> None:
        with _temp_project(self.FILES) as root, contextlib.chdir(root):
            outline = json.loads(_run("--outline", "--json", str(root))[1])
            # one path base for every mode: outline and xray both use the CWD-relative label
            self.assertEqual(outline["schema_version"], 1)
            self.assertEqual(outline["files"][0]["path"], "a.py")
            xray = json.loads(_run("--xray", "--json", str(root))[1])
            self.assertEqual(xray["schema_version"], 1)
            self.assertEqual(xray["files"][0]["path"], "a.py")
            envelope = json.loads(_run("--json", str(root))[1])
            self.assertEqual(envelope["schema_version"], 1)
            self.assertEqual(envelope["backend"], "tree-sitter")
            # Ruling C (Task 0.4): the branchy function's complexity finding is warn-level
            self.assertEqual(
                [(row["rule"], row["category"], row["level"]) for row in envelope["violations"]],
                [("CANON-05", "complexity", "warn")],
            )

    def test_internal_crash_exits_2_not_the_violations_code(self) -> None:
        with _temp_project(self.FILES) as root:
            with mock.patch("topdown.shell.cli.run_check", side_effect=RuntimeError("boom")):
                code, _, err = _run(str(root))
            self.assertEqual(code, 2)
            self.assertIn("internal error", err)
            self.assertIn("RuntimeError: boom", err)

    def test_config_mutation_is_refused_under_lock(self) -> None:
        with _temp_project({"topdown.toml": "[rules]\n"}) as root, contextlib.chdir(root):
            with mock.patch.dict(os.environ, {"TOPDOWN_LOCK_CONFIGS": "1"}):
                for argv in (
                    ("disable", "LLM-03"),
                    ("set", "max_complexity", "9"),
                    ("reset", "LLM-03"),
                ):
                    code, _, err = _run("config", *argv)
                    self.assertEqual(code, 2, msg=argv)
                    self.assertIn("config lock", err)
                self.assertEqual(_run("config", "show")[0], 0)
            self.assertEqual((root / "topdown.toml").read_text(encoding="utf-8"), "[rules]\n")
            self.assertEqual(_run("config", "disable", "LLM-03")[0], 0)

    def test_missing_path_and_bad_config_exit_2_without_traceback(self) -> None:
        with _temp_project(self.FILES) as root:
            for argv in (("nope-dir",), ("--config", str(root / "none.toml"), str(root))):
                code, _, err = _run(*argv)
                self.assertEqual(code, 2)
                self.assertNotIn("Traceback", err)


class SubcommandWiringTests(unittest.TestCase):
    def test_config_doctor_rules_and_bad_usage(self) -> None:
        with _temp_project({"topdown.toml": ""}) as root:
            config = str(root / "topdown.toml")
            self.assertEqual(_run("config", "show", "--config", config)[0], 0)
            self.assertEqual(_run("config", "disable", "LLM-03", "--config", config)[0], 0)
            self.assertIn("LLM-03", (root / "topdown.toml").read_text("utf-8"))
            self.assertEqual(_run("config", "disable", "NOPE-99", "--config", config)[0], 2)
        self.assertEqual(_run("rules", "--list")[0], 0)
        self.assertEqual(_run("doctor")[0], 0)
        self.assertEqual(_run("init", "--scope", "weird", "--yes")[0], 2)
        self.assertEqual(_run("init", "--agent", "bogus")[0], 2)
        self.assertEqual(_run("setup", "--agent", "bogus")[0], 2)

    def test_init_dry_run_json(self) -> None:
        with _temp_project({"a.py": PY_NO_TAGS}) as root:
            code, out, _ = _run("init", str(root), "--dry-run", "--json")
            self.assertEqual(code, 0)
            self.assertIsInstance(json.loads(out), dict)
