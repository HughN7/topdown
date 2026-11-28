import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
WITNESS_DIR = ROOT_DIR / "tests" / "positive_witness"
WITNESS_FILES: tuple[str, ...] = ("python_idioms.py", "rust_idioms.rs", "ts_idioms.ts")


def run_topdown_json(target: Path) -> tuple[int, dict[str, object], str]:
    """Run `python -m topdown --json <target>` from the repo root (this checkout's package)."""
    env = {**os.environ, "PYTHONPATH": str(ROOT_DIR), "PYTHONIOENCODING": "utf-8"}
    proc = subprocess.run(
        [sys.executable, "-m", "topdown", "--json", str(target)],
        cwd=str(ROOT_DIR),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError:
        payload = {}
    return proc.returncode, payload, proc.stderr


class TestPositiveWitness(unittest.TestCase):
    def assert_witness_is_clean(self, filename: str) -> None:
        target = WITNESS_DIR / filename
        self.assertNotIn("topdown-ignore", target.read_text(encoding="utf-8"))
        returncode, payload, stderr = run_topdown_json(target)
        self.assertEqual(payload.get("violations"), [], msg=f"{filename}: {payload} {stderr}")
        self.assertEqual(returncode, 0, msg=stderr)

    def test_python_idioms_pass_with_zero_violations_and_zero_waivers(self) -> None:
        self.assert_witness_is_clean("python_idioms.py")

    def test_rust_idioms_pass_with_zero_violations_and_zero_waivers(self) -> None:
        self.assert_witness_is_clean("rust_idioms.rs")

    def test_ts_idioms_pass_with_zero_violations_and_zero_waivers(self) -> None:
        self.assert_witness_is_clean("ts_idioms.ts")

    def test_witness_directory_contains_only_known_idiom_files(self) -> None:
        self.assertEqual(sorted(path.name for path in WITNESS_DIR.iterdir()), sorted(WITNESS_FILES))


if __name__ == "__main__":
    unittest.main()
