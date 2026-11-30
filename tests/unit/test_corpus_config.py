"""Per-pin config: the topdown.toml `topdown init --yes` writes, and how a scan uses it.

The harness is loaded by file path, as in test_corpus_script. Only the init-run test starts a
real `topdown init` (on a temp repo); the rest stand in for Topdown, git and the corpus root.
"""

import contextlib
import importlib
import io
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.unit._oracle import run_cli
from tests.unit.test_corpus_script import load_corpus_module

corpus = load_corpus_module()
corpus_config = importlib.import_module("corpus_config")
corpus_scan = importlib.import_module("corpus_scan")
SHA = "f" * 40


def make_repo(root: Path) -> Path:
    repo = root / "repo"
    (repo / "src").mkdir(parents=True)
    (repo / "src" / "app.py").write_text("def run(amount):\n    return amount\n", encoding="utf-8")
    return repo


class InitConfigTests(unittest.TestCase):
    def test_text_matches_a_real_init_run(self):
        with tempfile.TemporaryDirectory() as scratch:
            repo = make_repo(Path(scratch))
            home = Path(scratch) / "home"
            text = corpus_config.init_config_text(repo)
            self.assertFalse((repo / "topdown.toml").exists())
            done = run_cli("init", str(repo), "--yes", "--scope", "global", "--home", str(home))
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertTrue(text)
            self.assertEqual((repo / "topdown.toml").read_text(encoding="utf-8"), text)

    def test_init_failure_raises(self):
        failed = subprocess.CompletedProcess(args=[], returncode=2, stdout="", stderr="boom")
        with tempfile.TemporaryDirectory() as scratch:
            repo = make_repo(Path(scratch))
            with (
                mock.patch.object(corpus_config.subprocess, "run", return_value=failed),
                self.assertRaisesRegex(RuntimeError, r"topdown init failed \(exit 2\): boom"),
            ):
                corpus_config.init_config_text(repo)


class PinConfigTests(unittest.TestCase):
    def test_parse_pin_configs(self):
        with tempfile.TemporaryDirectory() as scratch:
            source = Path(scratch) / "a.toml"
            source.write_text("x = 1\n", encoding="utf-8")
            parsed = corpus_config.parse_pin_configs([f"pin={source}"])
            self.assertEqual(parsed, {"pin": "x = 1\n"})
            with self.assertRaises(ValueError):
                corpus_config.parse_pin_configs(["nopath"])
            with self.assertRaises(ValueError):
                corpus_config.parse_pin_configs([f"pin={Path(scratch) / 'missing.toml'}"])

    def test_init_pin_without_config_is_refused(self):
        pin = corpus.Pin(
            "init-pin", "https://github.com/x/repo", SHA, ("src",), "python", config="init"
        )
        with (
            mock.patch.object(corpus_scan, "verify_checkout"),
            self.assertRaisesRegex(RuntimeError, "pass --pin-config"),
        ):
            corpus_scan.scan_all([pin], Path("."))

    def test_init_config_is_written_in_the_checkout_and_removed(self):
        recorded = {}

        def fake_run(paths, config_path):
            recorded["path"] = config_path
            recorded["text"] = config_path.read_text(encoding="utf-8")
            return "{}"

        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            make_repo(root)
            pin = corpus.Pin("pin", "https://github.com/x/repo", SHA, ("src",), "python")
            checkout = (root / "repo").resolve()
            with (
                mock.patch.object(corpus_scan, "run_topdown", side_effect=fake_run),
                mock.patch.object(
                    corpus_scan, "read_envelope", return_value=corpus.TopdownRun([], [])
                ),
            ):
                corpus_scan.scan_pin(pin, root, "require_tier_tags = true\n")
            self.assertEqual(recorded["path"], checkout / ".topdown-harness.toml")
            self.assertEqual(recorded["text"], "require_tier_tags = true\n")
            self.assertFalse((checkout / ".topdown-harness.toml").exists())


class CompareLockedTests(unittest.TestCase):
    def test_compare_never_gates_on_a_locked_pin(self):
        plain = corpus.Pin("plain", "https://github.com/x/plain", SHA, ("src",), "rust")
        locked = corpus.Pin(
            "locked",
            "https://github.com/x/locked",
            SHA,
            ("src",),
            "rust",
            held_out=True,
            locked=True,
            config="init",
        )
        arity = {"rule": "CANON-03", "category": "arity"}
        tuning = corpus.PinScan("plain", "rust", [arity], 1.0, [], False)
        held = corpus.PinScan("locked", "rust", [arity] * 50, 1.0, [], True)
        with tempfile.TemporaryDirectory() as scratch:
            config = Path(scratch) / "locked.toml"
            config.write_text("require_tier_tags = true\n", encoding="utf-8")
            with (
                mock.patch.object(corpus, "load_all_pins", return_value=[plain, locked]),
                mock.patch.object(corpus, "scan_all", return_value=[tuning, held]) as scan,
                mock.patch.object(
                    corpus, "load_ceilings", return_value={"rust": {"CANON-03/arity": 2.0}}
                ),
                mock.patch.object(corpus, "load_drift_floors", return_value={}),
                contextlib.redirect_stdout(io.StringIO()),
                contextlib.redirect_stderr(io.StringIO()),
            ):
                code = corpus.main(
                    ["compare", "--include-locked", "--pin-config", f"locked={config}"]
                )
        self.assertEqual(code, 0)
        scanned = [pin.name for pin in scan.call_args.args[0]]
        self.assertEqual(scanned, ["plain", "locked"])
        self.assertEqual(
            scan.call_args.kwargs["pin_configs"], {"locked": "require_tier_tags = true\n"}
        )


class InitConfigCommandTests(unittest.TestCase):
    def test_init_config_writes_the_text_for_one_pin(self):
        plain = corpus.Pin("plain", "https://github.com/x/plain", SHA, ("src",), "python")
        with tempfile.TemporaryDirectory() as scratch:
            out = Path(scratch) / "plain.toml"
            with (
                mock.patch.object(corpus, "load_all_pins", return_value=[plain]),
                mock.patch.object(corpus, "verify_checkout"),
                mock.patch.object(corpus, "corpus_root", return_value=Path("root")),
                mock.patch.object(corpus, "init_config_text", return_value="[scan]\n") as make,
                contextlib.redirect_stdout(io.StringIO()),
            ):
                code = corpus.main(["init-config", "--pin", "plain", "--out", str(out)])
            self.assertEqual(code, 0)
            self.assertEqual(out.read_text(encoding="utf-8"), "[scan]\n")
        make.assert_called_once_with(Path("root") / "plain")

    def test_locked_pin_needs_include_locked(self):
        locked = corpus.Pin(
            "locked", "https://github.com/x/locked", SHA, ("src",), "python", True, True
        )
        err = io.StringIO()
        with (
            mock.patch.object(corpus, "load_all_pins", return_value=[locked]),
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(err),
        ):
            code = corpus.main(["init-config", "--pin", "locked", "--out", "unused.toml"])
        self.assertEqual(code, 2)
        self.assertIn("no pin named 'locked'", err.getvalue())


if __name__ == "__main__":
    unittest.main()
