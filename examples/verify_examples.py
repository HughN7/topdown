"""Runs `python -m topdown` on Before/After examples and prints a violation summary table."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
FIXTURES_DIR = ROOT_DIR / "examples" / "fixtures"
CLEAN_EXIT_CODES = frozenset({0, 1})


@dataclass(frozen=True)
class ExampleSpec:
    language: str
    before_path: Path
    after_path: Path


@dataclass(frozen=True)
class ExampleRow:
    language: str
    before_count: int | None
    after_count: int | None
    status: str


# [L0] CLI Entrypoint
def main() -> int:
    rows = [
        build_example_row(
            spec.language,
            count_topdown_violations(spec.before_path),
            count_topdown_violations(spec.after_path),
        )
        for spec in build_example_specs()
    ]
    print(format_summary_table(rows))
    return 1 if any(row.status == "FAIL" for row in rows) else 0


# [L1] Run `topdown --json` On One Fixture And Count Its Violations (None On Tool Failure)
def count_topdown_violations(target_path: Path) -> int | None:
    env = {**os.environ, "PYTHONPATH": str(ROOT_DIR), "PYTHONIOENCODING": "utf-8"}
    proc = subprocess.run(
        [sys.executable, "-m", "topdown", "--json", str(target_path)],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    if proc.returncode not in CLEAN_EXIT_CODES:
        return None
    try:
        envelope = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return None
    rows = envelope.get("violations") if isinstance(envelope, dict) else None
    return len(rows) if isinstance(rows, list) else None


# [L3] Build Example Spec Matrix
def build_example_specs() -> tuple[ExampleSpec, ...]:
    return (
        ExampleSpec("Python", FIXTURES_DIR / "python_before.py", FIXTURES_DIR / "python_after.py"),
        ExampleSpec("TypeScript", FIXTURES_DIR / "ts_before.ts", FIXTURES_DIR / "ts_after.ts"),
        ExampleSpec("Rust", FIXTURES_DIR / "rust_before.rs", FIXTURES_DIR / "rust_after.rs"),
    )


# [L3] Build Example Summary Row
def build_example_row(
    language: str, before_count: int | None, after_count: int | None
) -> ExampleRow:
    passed = (
        before_count is not None
        and after_count is not None
        and before_count > 0
        and after_count == 0
    )
    return ExampleRow(language, before_count, after_count, "PASS" if passed else "FAIL")


# [L3] Format Markdown Summary Table
def format_summary_table(rows: list[ExampleRow]) -> str:
    header = [
        "| Language | Before Violations | After Violations | Delta | Status |",
        "|---|---:|---:|---:|---|",
    ]
    body_lines: list[str] = []
    for row in rows:
        if row.before_count is None or row.after_count is None:
            body_lines.append(f"| {row.language} | - | - | - | {row.status} |")
            continue
        delta = row.after_count - row.before_count
        body_lines.append(
            f"| {row.language} | {row.before_count} | {row.after_count} | {delta} | {row.status} |"
        )
    return "\n".join(header + body_lines)


if __name__ == "__main__":
    raise SystemExit(main())
