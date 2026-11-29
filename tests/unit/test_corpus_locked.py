"""Locked pins: validated, skipped unless --include-locked (no network, no corpus checkout).

The harness is loaded by file path, as in test_corpus_script; pins are temp pins.toml files or
in-memory Pin objects, and every subcommand runs against stand-ins for the git and scan steps.
"""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.unit.test_corpus_script import load_corpus_module

corpus = load_corpus_module()
SHA = "e" * 40
PLAIN = corpus.Pin("plain", "https://github.com/x/plain", SHA, ("src",), "rust")
LOCKED = corpus.Pin(
    "locked", "https://github.com/x/locked", SHA, ("src",), "rust", held_out=True, locked=True
)


def repo_block(name, *extra):
    fields = [
        "[[repo]]",
        f'name = "{name}"',
        f'url = "https://github.com/x/{name}"',
        f'sha = "{SHA}"',
        'paths = ["src"]',
        'language = "rust"',
        *extra,
    ]
    return "\n".join(fields) + "\n"


def write_pins(scratch, *blocks):
    path = Path(scratch) / "pins.toml"
    path.write_text("".join(blocks), encoding="utf-8")
    return path


def scanned(seen):
    """A scan_all stand-in that records the pin names it was asked to scan."""

    def scan_all(pins, root, pin_configs=None):
        seen.append([pin.name for pin in pins])
        return []

    return scan_all


def fetched(seen):
    """A fetch_pin stand-in that records the pin names it was asked to fetch."""

    def fetch_pin(pin, root):
        seen.append(pin.name)
        return f"{pin.name}: fake"

    return fetch_pin


def finding(pin, rule, category, level, line):
    """A violation row as scan_pin returns it: Topdown's envelope fields plus pin and path."""
    return {
        "pin": pin,
        "path": f"src/{pin}.rs",
        "file": f"/checkout/{pin}/src/{pin}.rs",
        "line": line,
        "rule": rule,
        "category": category,
        "level": level,
        "message": f"{rule}/{category} at line {line}",
    }


def run_command(argv, patched, stand_in):
    """Run one subcommand over PLAIN and LOCKED; return (exit code, stderr text)."""
    err = io.StringIO()
    with (
        mock.patch.object(corpus, "load_all_pins", return_value=[PLAIN, LOCKED]),
        mock.patch.object(corpus, patched, side_effect=stand_in),
        mock.patch.object(corpus, "corpus_root", return_value=Path(".")),
        contextlib.redirect_stdout(io.StringIO()),
        contextlib.redirect_stderr(err),
    ):
        code = corpus.main(argv)
    return code, err.getvalue()


class LockedPinTests(unittest.TestCase):
    def test_locked_pins_are_dropped_by_default(self):
        with tempfile.TemporaryDirectory() as scratch:
            pins_file = write_pins(
                scratch, repo_block("a"), repo_block("b", "held_out = true", "locked = true")
            )
            self.assertEqual([pin.name for pin in corpus.load_pins(pins_file)], ["a"])
            self.assertEqual(
                [pin.name for pin in corpus.load_pins(pins_file, include_locked=True)], ["a", "b"]
            )
            self.assertIs(corpus.load_all_pins(pins_file)[1].locked, True)

    def test_locked_requires_held_out(self):
        with tempfile.TemporaryDirectory() as scratch:
            pins_file = write_pins(scratch, repo_block("b", "locked = true"))
            with self.assertRaisesRegex(ValueError, 'locked pin "b" must also be held_out'):
                corpus.load_all_pins(pins_file)

    def test_config_mode_is_validated(self):
        with tempfile.TemporaryDirectory() as scratch:
            pins_file = write_pins(scratch, repo_block("a"))
            self.assertEqual(corpus.load_all_pins(pins_file)[0].config, "neutral")
            pins_file = write_pins(scratch, repo_block("a", 'config = "init"'))
            self.assertEqual(corpus.load_all_pins(pins_file)[0].config, "init")
            pins_file = write_pins(scratch, repo_block("a", 'config = "fancy"'))
            with self.assertRaisesRegex(ValueError, "config must be one of neutral, init"):
                corpus.load_all_pins(pins_file)

    def test_locked_must_be_boolean(self):
        with tempfile.TemporaryDirectory() as scratch:
            pins_file = write_pins(scratch, repo_block("b", "held_out = true", 'locked = "yes"'))
            with self.assertRaisesRegex(ValueError, "locked must be true or false"):
                corpus.load_all_pins(pins_file)


class LockedCommandTests(unittest.TestCase):
    def test_measure_skips_locked_and_says_so(self):
        seen = []
        code, err = run_command(["measure", "--json"], "scan_all", scanned(seen))
        self.assertEqual(code, 0)
        self.assertEqual(seen, [["plain"]])
        self.assertIn("skipped 1 locked pin(s): locked", err)

        seen = []
        code, err = run_command(
            ["measure", "--json", "--include-locked"], "scan_all", scanned(seen)
        )
        self.assertEqual(code, 0)
        self.assertEqual(seen, [["plain", "locked"]])
        self.assertNotIn("skipped", err)

    def test_fetch_and_compare_skip_locked(self):
        fetch_seen = []
        run_command(["fetch"], "fetch_pin", fetched(fetch_seen))
        self.assertEqual(fetch_seen, ["plain"])

        compare_seen = []
        run_command(["compare"], "scan_all", scanned(compare_seen))
        self.assertEqual(compare_seen, [["plain"]])

        fetch_seen = []
        run_command(["fetch", "--include-locked"], "fetch_pin", fetched(fetch_seen))
        self.assertEqual(fetch_seen, ["plain", "locked"])


class SampleFilterTests(unittest.TestCase):
    def test_rule_all_writes_one_file_per_block_rule_of_one_pin(self):
        pin_a = corpus.Pin("a", "https://github.com/x/a", SHA, ("src",), "rust")
        pin_b = corpus.Pin("b", "https://github.com/x/b", SHA, ("src",), "rust")
        a_rows = [finding("a", "CANON-03", "arity", "block", line) for line in (1, 2, 3)]
        a_rows.append(finding("a", "LLM-03", "vague-name", "warn", 4))
        b_rows = [finding("b", "CANON-03", "arity", "block", 5)]
        scans = [
            corpus.PinScan("a", "rust", a_rows, 1.0, []),
            corpus.PinScan("b", "rust", b_rows, 1.0, []),
        ]

        def snippets(rows):
            return [{**row, "snippet": ""} for row in rows]

        with (
            tempfile.TemporaryDirectory() as out,
            mock.patch.object(corpus, "load_all_pins", return_value=[pin_a, pin_b]),
            mock.patch.object(corpus, "scan_all", return_value=scans),
            mock.patch.object(corpus, "corpus_root", return_value=Path(".")),
            mock.patch.object(corpus, "attach_snippets", side_effect=snippets),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            code = corpus.main(
                [
                    "sample",
                    "--rule",
                    "all",
                    "--pin",
                    "a",
                    "--level",
                    "block",
                    "--n",
                    "2",
                    "--out",
                    out,
                ]
            )
            written = sorted(Path(out).iterdir())
            records = [
                json.loads(line) for line in written[0].read_text(encoding="utf-8").splitlines()
            ]
        self.assertEqual(code, 0)
        self.assertEqual([path.name for path in written], ["CANON-03_arity.jsonl"])
        self.assertEqual(len(records), 2)
        for record in records:
            self.assertEqual(record["pin"], "a")
            self.assertEqual(record["level"], "block")
            self.assertEqual(record["rule"], "CANON-03/arity")

    def test_sample_by_locked_pin_name_is_refused(self):
        seen = []
        code, err = run_command(
            ["sample", "--rule", "all", "--pin", "locked"], "scan_all", scanned(seen)
        )
        self.assertEqual(code, 2)
        self.assertIn("no pin named locked (locked pins need --include-locked)", err)
        self.assertEqual(seen, [], "a refused pin name must be refused before any scan")


if __name__ == "__main__":
    unittest.main()
