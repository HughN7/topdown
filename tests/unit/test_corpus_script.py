"""Pure helpers of scripts/corpus/corpus.py, tested on in-memory data only.

No network, no corpus checkout, no subprocess: the harness is loaded by file path.
"""

import argparse
import contextlib
import importlib.util
import io
import json
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

CORPUS_PATH = Path(__file__).resolve().parents[2] / "scripts" / "corpus" / "corpus.py"
# Spec §7 lists call-depth and tier-tag as taste. R8 makes call-depth count methods, a deliberate
# rate change rather than drift, so both are reported and never gated or floored.
TASTE = frozenset(
    {
        "CANON-01/order",
        "CANON-01/fn-lines",
        "CANON-01/type-lines",
        "CANON-01/fn-target",
        "CANON-01/type-target",
        "CANON-01/file-target",
        "CANON-01/call-depth",
        "CANON-01/tier-tag",
    }
)
ENVELOPE_BASE = Path(__file__).resolve().parent


def load_corpus_module():
    spec = importlib.util.spec_from_file_location("corpus_harness", CORPUS_PATH)
    module = importlib.util.module_from_spec(spec)
    # Registered first: @dataclass resolves its module through sys.modules at class creation.
    sys.modules[spec.name] = module
    # The harness modules (corpus_pins, corpus_scan, corpus_limits) sit beside corpus.py.
    sys.path.insert(0, str(CORPUS_PATH.parent))
    spec.loader.exec_module(module)
    return module


corpus = load_corpus_module()


class PerKlocTests(unittest.TestCase):
    def test_per_kloc(self):
        rates = corpus.per_kloc({"CANON-03/arity": 6, "LLM-06/unlinked-todo": 3}, 2.0)
        self.assertEqual(rates, {"CANON-03/arity": 3.0, "LLM-06/unlinked-todo": 1.5})
        self.assertEqual(corpus.per_kloc({}, 4.0), {})

    def test_per_kloc_rejects_non_positive_kloc(self):
        with self.assertRaises(ValueError):
            corpus.per_kloc({"CANON-03/arity": 1}, 0.0)


class OverCeilingTests(unittest.TestCase):
    def test_over_ceiling_ignores_taste(self):
        measured = {
            "rust": {
                "CANON-01/order": 50.0,
                "CANON-01/fn-lines": 9.0,
                "CANON-01/type-lines": 4.0,
                "CANON-01/fn-target": 2.0,
                "CANON-01/type-target": 1.0,
                "CANON-01/file-target": 1.0,
            }
        }
        ceilings = {
            "rust": {
                "CANON-01/order": 0.0,
                "CANON-01/fn-lines": 0.0,
                "CANON-01/type-lines": 0.0,
                "CANON-01/fn-target": 0.0,
                "CANON-01/type-target": 0.0,
                "CANON-01/file-target": 0.0,
            }
        }
        self.assertEqual(corpus.over_ceiling(measured, ceilings, TASTE), [])

    def test_over_ceiling_reports_rule_and_lang(self):
        measured = {
            "swift": {"CANON-03/arity": 2.5, "CANON-03/escape-bag": 1.0, "CANON-05/ternary": 0.4},
            "c": {"CANON-03/arity": 1.0},
            "zig": {"CANON-03/arity": 99.0},
        }
        ceilings = {
            "swift": {"CANON-03/arity": 2.0, "CANON-03/escape-bag": 1.0},
            "c": {"CANON-03/arity": 1.0},
        }
        breaches = corpus.over_ceiling(measured, ceilings, TASTE)
        self.assertEqual(len(breaches), 1)
        self.assertIn("swift", breaches[0])
        self.assertIn("CANON-03/arity", breaches[0])

    def test_empty_ceilings_gate_nothing(self):
        measured = {"c": {"CANON-03/arity": 99.0}}
        self.assertEqual(corpus.over_ceiling(measured, {}, TASTE), [])


class UnderDriftFloorTests(unittest.TestCase):
    def test_rate_below_floor_is_a_breach(self):
        measured = {"rust": {"CANON-03/arity": 0.1}}
        floors = {"rust": {"CANON-03/arity": 0.4}}
        breaches = corpus.under_drift_floor(measured, floors, TASTE)
        self.assertEqual(len(breaches), 1)
        self.assertIn("rust CANON-03/arity", breaches[0])
        self.assertIn("< drift floor", breaches[0])

    def test_breach_text_is_exact(self):
        measured = {"rust": {"CANON-03/arity": 0.5}}
        floors = {"rust": {"CANON-03/arity": 1.0}}
        self.assertEqual(
            corpus.under_drift_floor(measured, floors, TASTE),
            ["rust CANON-03/arity: 0.50 < drift floor 1.00"],
        )

    def test_rule_gone_silent_is_a_breach(self):
        measured = {"rust": {"LLM-06/unlinked-todo": 1.0}}
        floors = {"rust": {"CANON-03/arity": 0.4}}
        self.assertEqual(len(corpus.under_drift_floor(measured, floors, TASTE)), 1)

    def test_rate_at_or_above_floor_passes(self):
        measured = {"rust": {"CANON-03/arity": 0.4, "LLM-06/unlinked-todo": 3.0}}
        floors = {"rust": {"CANON-03/arity": 0.4, "LLM-06/unlinked-todo": 1.0}}
        self.assertEqual(corpus.under_drift_floor(measured, floors, TASTE), [])

    def test_taste_rules_and_unmeasured_languages_are_never_gated(self):
        measured = {"rust": {}}
        floors = {"rust": {"CANON-01/order": 5.0}, "zig": {"CANON-03/arity": 1.0}}
        self.assertEqual(corpus.under_drift_floor(measured, floors, TASTE), [])

    def test_drift_floors_file_validates_like_ceilings(self):
        with self.assertRaises(ValueError):
            corpus.validate_ceilings({"rust": {"CANON-03/arity": "x"}}, "drift_floors.json")

    def test_committed_drift_floors_are_valid_and_non_taste(self):
        floors = corpus.load_drift_floors(corpus.DRIFT_FLOORS_PATH)
        self.assertTrue(floors)
        for rules in floors.values():
            self.assertFalse(set(rules) & TASTE)
            self.assertTrue(all(value > 0 for value in rules.values()))

    def test_old_floor_names_are_gone(self):
        self.assertFalse(hasattr(corpus, "under_floor"))
        self.assertFalse((corpus.HARNESS_DIR / "floors.json").exists())
        self.assertTrue(corpus.DRIFT_FLOORS_PATH.is_file())


def absolute(relative):
    return str((ENVELOPE_BASE / relative).resolve())


class TasteSetTests(unittest.TestCase):
    def test_taste_set_matches_controller_ruling(self):
        self.assertEqual(corpus.TASTE_RULES, TASTE)

    def test_limit_files_hold_no_taste_keys(self):
        limit_files = (
            corpus.load_ceilings(corpus.CEILINGS_PATH),
            corpus.load_drift_floors(corpus.DRIFT_FLOORS_PATH),
        )
        for limits in limit_files:
            for language, rules in limits.items():
                with self.subTest(language=language):
                    self.assertFalse(set(rules) & TASTE)


class EnvelopeTests(unittest.TestCase):
    def test_parse_errors_are_split_from_violations(self):
        envelope = {
            "violations": [
                {"path": "src/a.rs", "rule": "CANON-03", "category": "arity", "line": 4}
            ],
            "parse_errors": [
                "src/broken.rs:3: syntax error in rust source; rules ran on partial tree"
            ],
        }
        run = corpus.read_envelope(json.dumps(envelope), ENVELOPE_BASE)
        self.assertEqual([row["file"] for row in run.rows], [absolute("src/a.rs")])
        self.assertEqual(run.parse_errors, [absolute("src/broken.rs")])

    def test_clean_envelope_has_no_parse_errors(self):
        run = corpus.read_envelope(json.dumps({"violations": []}), ENVELOPE_BASE)
        self.assertEqual((run.rows, run.parse_errors), ([], []))

    def test_parse_error_message_forms(self):
        for message, relative in (
            ("src/x.rs: unreadable source file.", "src/x.rs"),
            ("C:/repo/src/x.zig:12: syntax error in zig source", "C:/repo/src/x.zig"),
        ):
            with self.subTest(message=message):
                envelope = json.dumps({"violations": [], "parse_errors": [message]})
                run = corpus.read_envelope(envelope, ENVELOPE_BASE)
                self.assertEqual(run.parse_errors, [absolute(relative)])
        with self.assertRaises(RuntimeError):
            bad = json.dumps({"violations": [], "parse_errors": ["no path in this message"]})
            corpus.read_envelope(bad, ENVELOPE_BASE)


class KlocTests(unittest.TestCase):
    def test_kloc_counts_only_requested_extensions(self):
        with tempfile.TemporaryDirectory() as scratch:
            source_dir = Path(scratch)
            (source_dir / "lib.rs").write_text("fn one() {}\n\nfn two() {}\n", encoding="utf-8")
            (source_dir / "notes.py").write_text("count = 1\n" * 50, encoding="utf-8")
            kloc = corpus.count_kloc([source_dir], (".rs",))
        self.assertAlmostEqual(kloc, 0.002)

    def test_kloc_mirrors_topdown_discovery(self):
        with tempfile.TemporaryDirectory() as scratch:
            source_dir = Path(scratch)
            (source_dir / "keep.ts").write_text("const a = 1;\n", encoding="utf-8")
            (source_dir / "types.d.ts").write_text("declare const b: number;\n", encoding="utf-8")
            (source_dir / "node_modules").mkdir()
            (source_dir / "node_modules" / "dep.ts").write_text("const c = 1;\n", encoding="utf-8")
            (source_dir / "gen.ts").write_text("// @generated\nconst d = 1;\n", encoding="utf-8")
            kloc = corpus.count_kloc([source_dir], (".ts",))
        self.assertAlmostEqual(kloc, 0.001)


class PinScanTests(unittest.TestCase):
    def test_scan_counts_only_pin_language_and_keeps_partial_files(self):
        import corpus_scan

        with tempfile.TemporaryDirectory() as scratch:
            checkout = (Path(scratch) / "ghostty").resolve()
            source = checkout / "src"
            source.mkdir(parents=True)
            (source / "main.zig").write_text("const limit = 1;\n", encoding="utf-8")
            (source / "broken.zig").write_text("fn broken( {\n", encoding="utf-8")
            (source / "helper.py").write_text("count = 1\n", encoding="utf-8")
            (source / "shim.h").write_text("int shim(void);\n", encoding="utf-8")
            rows = [
                {"file": str(source / "main.zig"), "rule": "LLM-03", "category": "x", "line": 1},
                {"file": str(source / "broken.zig"), "rule": "LLM-03", "category": "x", "line": 1},
                {"file": str(source / "helper.py"), "rule": "CANON-03", "category": "arity"},
                {"file": str(source / "shim.h"), "rule": "CANON-03", "category": "arity"},
            ]
            run = corpus.TopdownRun(rows, [str(source / "broken.zig")])
            pin = corpus.Pin("zig-pin", "https://github.com/x/ghostty", "c" * 40, ("src",), "zig")
            with (
                mock.patch.object(corpus_scan, "run_topdown", return_value="{}"),
                mock.patch.object(corpus_scan, "read_envelope", return_value=run),
            ):
                scan = corpus.scan_pin(pin, Path(scratch))
        self.assertEqual([row["path"] for row in scan.rows], ["src/main.zig", "src/broken.zig"])
        self.assertEqual(scan.unparsed, ["src/broken.zig"])
        self.assertAlmostEqual(scan.kloc, 0.002)


class WholeLanguageFailureTests(unittest.TestCase):
    def test_scan_fails_when_no_file_parsed(self):
        import corpus_scan

        with tempfile.TemporaryDirectory() as scratch:
            source = (Path(scratch) / "repo").resolve() / "src"
            source.mkdir(parents=True)
            (source / "main.c").write_text("int main(void);\n", encoding="utf-8")
            run = corpus.TopdownRun([], [str(source / "main.c")])
            pin = corpus.Pin("c-pin", "https://github.com/x/repo", "c" * 40, ("src",), "c")
            with (
                mock.patch.object(corpus_scan, "run_topdown", return_value="{}"),
                mock.patch.object(corpus_scan, "read_envelope", return_value=run),
                self.assertRaisesRegex(RuntimeError, "0 of 1"),
            ):
                corpus.scan_pin(pin, Path(scratch))


class PinsFileTests(unittest.TestCase):
    def test_pins_have_full_shas_and_known_languages(self):
        pins = corpus.load_pins(corpus.PINS_PATH)
        for pin in pins:
            with self.subTest(pin=pin.name):
                self.assertRegex(pin.sha, r"^[0-9a-f]{40}$")
                self.assertIn(pin.language, corpus.LANGUAGE_EXTENSIONS)
        self.assertLessEqual({"typescript", "python", "go"}, {pin.language for pin in pins})


class HeldOutPinTests(unittest.TestCase):
    def raw_repos(self):
        return tomllib.loads(corpus.PINS_PATH.read_text(encoding="utf-8"))["repo"]

    def test_held_out_field_parses_as_boolean(self):
        for repo in self.raw_repos():
            with self.subTest(pin=repo["name"]):
                self.assertIsInstance(repo.get("held_out", False), bool)

    def test_held_out_pins_are_exactly_the_locked_pins(self):
        pins = corpus.load_all_pins(corpus.PINS_PATH)
        self.assertEqual(
            {pin.name for pin in pins if pin.held_out}, {pin.name for pin in pins if pin.locked}
        )
        self.assertEqual(sorted(pin.language for pin in pins if pin.locked), ["rust", "swift"])
        for pin in pins:
            if pin.locked:
                with self.subTest(pin=pin.name):
                    self.assertEqual(pin.config, "init")

    def test_former_held_out_pins_are_tuning_pins(self):
        pins = {pin.name: pin for pin in corpus.load_all_pins(corpus.PINS_PATH)}
        for name in ("ripgrep-crates", "swift-composable-architecture-core", "vitest-src"):
            with self.subTest(pin=name):
                self.assertIs(pins[name].held_out, False)
                self.assertIs(pins[name].locked, False)

    def test_default_load_has_no_locked_pins(self):
        self.assertTrue(all(not pin.locked for pin in corpus.load_pins(corpus.PINS_PATH)))

    def test_readme_does_not_call_tuned_pins_held_out(self):
        readme = (CORPUS_PATH.parent / "README.md").read_text(encoding="utf-8")
        self.assertFalse(
            any("ripgrep" in line and "held-out" in line for line in readme.splitlines())
        )
        self.assertIn("locked = true", readme)
        self.assertIn("--include-locked", readme)

    def test_load_pins_accepts_held_out_field(self):
        sha = "d" * 40
        entry = "\n".join(
            [
                "[[repo]]",
                'name = "held"',
                'url = "https://github.com/x/held"',
                f'sha = "{sha}"',
                'paths = ["src"]',
                'language = "rust"',
                "held_out = true",
                "",
            ]
        )
        with tempfile.TemporaryDirectory() as scratch:
            pins_file = Path(scratch) / "pins.toml"
            pins_file.write_text(entry, encoding="utf-8")
            pins = corpus.load_pins(pins_file)
        self.assertEqual([(pin.name, pin.language) for pin in pins], [("held", "rust")])
        self.assertTrue(pins[0].held_out)


class HeldOutGatingTests(unittest.TestCase):
    def scan(self, name, count, *, held_out):
        rows = [{"rule": "CANON-03", "category": "arity"}] * count
        return corpus.PinScan(name, "rust", rows, 1.0, [], held_out)

    def test_split_scans_separates_held_out(self):
        tuning, held = corpus.split_scans(
            [self.scan("a", 1, held_out=False), self.scan("b", 9, held_out=True)]
        )
        self.assertEqual([s.pin_name for s in tuning], ["a"])
        self.assertEqual([s.pin_name for s in held], ["b"])

    def test_held_out_findings_do_not_move_gated_rates(self):
        tuning, _ = corpus.split_scans(
            [self.scan("a", 2, held_out=False), self.scan("b", 50, held_out=True)]
        )
        rates = corpus.language_rates(corpus.totals_by_language(tuning))
        self.assertEqual(rates["rust"]["CANON-03/arity"], 2.0)
        ceilings = {"rust": {"CANON-03/arity": 2.0}}
        self.assertEqual(corpus.over_ceiling(rates, ceilings, corpus.TASTE_RULES), [])

    def test_held_out_only_language_is_not_gated_or_floored(self):
        tuning, held = corpus.split_scans([self.scan("b", 50, held_out=True)])
        self.assertEqual(corpus.totals_by_language(tuning), {})
        self.assertIn("rust", corpus.totals_by_language(held))
        self.assertEqual(corpus.under_drift_floor({}, {"rust": {"CANON-03/arity": 1.0}}, set()), [])

    def test_measure_json_reports_held_out_in_separate_section(self):
        scans = [self.scan("a", 2, held_out=False), self.scan("b", 5, held_out=True)]
        with (
            mock.patch.object(corpus, "load_all_pins", return_value=[]),
            mock.patch.object(corpus, "corpus_root", return_value=Path(".")),
            mock.patch.object(corpus, "scan_all", return_value=scans),
            contextlib.redirect_stdout(io.StringIO()) as out,
        ):
            arguments = argparse.Namespace(as_json=True, include_locked=False, pin_config=[])
            code = corpus.cmd_measure(arguments)
        payload = json.loads(out.getvalue())
        self.assertEqual(code, 0)
        self.assertEqual(payload["rust"]["findings"], {"CANON-03/arity": 2})
        self.assertEqual(payload["held_out"]["rust"]["findings"], {"CANON-03/arity": 5})


class CeilingsShapeTests(unittest.TestCase):
    def test_validate_ceilings_accepts_numbers(self):
        self.assertEqual(corpus.validate_ceilings({}), {})
        self.assertEqual(
            corpus.validate_ceilings({"c": {"CANON-03/arity": 2}}), {"c": {"CANON-03/arity": 2.0}}
        )

    def test_validate_ceilings_rejects_malformed_shapes(self):
        malformed = ([], {"c": []}, {"c": {"CANON-03/arity": "2"}}, {"c": {"CANON-03/arity": True}})
        for raw in malformed:
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                corpus.validate_ceilings(raw)


class ModuleSplitTests(unittest.TestCase):
    def test_harness_modules_hold_their_parts(self):
        import corpus_limits
        import corpus_pins
        import corpus_scan

        self.assertIs(corpus.Pin, corpus_pins.Pin)
        self.assertIs(corpus.scan_pin, corpus_scan.scan_pin)
        self.assertIs(corpus.over_ceiling, corpus_limits.over_ceiling)
        harness = CORPUS_PATH.parent
        for name in (
            "corpus.py",
            "corpus_args.py",
            "corpus_pins.py",
            "corpus_scan.py",
            "corpus_limits.py",
            "corpus_config.py",
            "corpus_judge.py",
        ):
            with self.subTest(module=name):
                lines = (harness / name).read_text(encoding="utf-8").splitlines()
                code = [line for line in lines if line.strip() and not line.strip().startswith("#")]
                self.assertLessEqual(len(code), 300)


if __name__ == "__main__":
    unittest.main()
