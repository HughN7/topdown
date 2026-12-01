"""Fuzz 2: corrupt config and state files never cause a traceback or a silent clean pass.

Each example builds a temp git repo with a clean base commit, a trust point, and a working tree
that holds a new blocking finding. It runs `check`, `hook` (edit payload) and `hook --event stop`
once to create the state files, then corrupts one config or state file and runs all three again.
"""

from __future__ import annotations

import json
import subprocess
import unittest

from tests.fuzz._budget import examples
from tests.fuzz._cli import (
    BLOCKING_SOURCE,
    CLEAN_SOURCE,
    DOCUMENTED_EXIT_CODES,
    TempRepo,
)
from tests.fuzz._corrupt import corrupted
from tests.support.hypothesis_profiles import require_hypothesis

require_hypothesis()

from hypothesis import given, settings  # noqa: E402
from hypothesis import strategies as st  # noqa: E402

from topdown.shell.trust import write_trust  # noqa: E402

EXTRA_TARGETS = (
    "topdown.toml",
    ".topdown/trust.toml",
    ".topdown/events.jsonl",
    ".topdown/stop-state.json",
    ".topdown/cache/stop-verdicts.json",
    ".topdown/cache/stop-unjudged.json",
    ".topdown/cache/skeletons.json",
    ".topdown/cache/stop-duplicates.json",
)


# [L1] A repo whose tree has a new block finding against a trusted clean base
def blocked_repo() -> TempRepo:
    repo = TempRepo(source=CLEAN_SOURCE)
    write_trust(repo.root)
    repo.write("a.py", BLOCKING_SOURCE)
    return repo


# [L1] The three commands under test, as (label, args, stdin)
def commands(repo: TempRepo) -> list[tuple[str, list[str], str]]:
    edit = json.dumps({"tool_input": {"file_path": str(repo.root / "a.py")}})
    stop = json.dumps({"hook_event_name": "Stop", "cwd": str(repo.root)})
    return [
        ("check", ["check", "a.py"], ""),
        ("hook", ["hook"], edit),
        ("stop", ["hook", "--event", "stop"], stop),
    ]


# [L1] Run every command; returns {label: CompletedProcess}
def run_all(repo: TempRepo) -> dict[str, subprocess.CompletedProcess[str]]:
    return {label: repo.run(args, stdin) for label, args, stdin in commands(repo)}


# [L1] Existing `.topdown` files plus the named extra targets (absent ones start as `{}`)
def target_paths(repo: TempRepo) -> list[str]:
    found = [
        str(path.relative_to(repo.root))
        for path in sorted((repo.root / ".topdown").rglob("*"))
        if path.is_file()
    ]
    return sorted({*found, *EXTRA_TARGETS})


class CorruptStateProperties(unittest.TestCase):
    def check_loud(self, label: str, proc: subprocess.CompletedProcess[str], context: str) -> None:
        text = proc.stdout + proc.stderr
        self.assertNotIn("Traceback", text, f"{label} after {context}: {text[-800:]}")
        self.assertIn(proc.returncode, DOCUMENTED_EXIT_CODES, f"{label} after {context}")
        if label == "check":
            self.assertNotEqual(proc.returncode, 0, f"{label} passed clean after {context}")
            return
        silent = proc.returncode == 0 and not text.strip()
        self.assertFalse(silent, f"{label} passed silently with a block finding after {context}")

    def test_control_run_blocks_without_corruption(self) -> None:
        repo = blocked_repo()
        try:
            results = run_all(repo)
        finally:
            repo.close()
        for label, proc in results.items():
            self.check_loud(label, proc, "no corruption")

    @settings(max_examples=examples(5, 60))
    @given(st.data())
    def test_corrupt_file_never_tracebacks_or_passes_silently(self, data) -> None:
        repo = blocked_repo()
        try:
            run_all(repo)  # let the hooks create their own state files
            rel_path = data.draw(st.sampled_from(target_paths(repo)))
            target = repo.root / rel_path
            original = target.read_bytes() if target.is_file() else b"{}"
            repo.write(rel_path, data.draw(corrupted(original)))
            for label, proc in run_all(repo).items():
                self.check_loud(label, proc, rel_path)
        finally:
            repo.close()


if __name__ == "__main__":
    unittest.main()
