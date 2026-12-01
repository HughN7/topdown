"""Seed files for the fuzz tests: small real fixtures from `examples/` and `tests/slop/`."""

from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SLOP = REPO_ROOT / "tests" / "slop" / "fixtures"
SEED_PATHS = {
    ".py": REPO_ROOT / "examples" / "fixtures" / "python_after.py",
    ".ts": REPO_ROOT / "examples" / "fixtures" / "ts_after.ts",
    ".rs": REPO_ROOT / "examples" / "fixtures" / "rust_after.rs",
    ".swift": SLOP / "swift" / "core" / "Pricing.swift",
    ".go": SLOP / "go" / "core" / "pricing.go",
    ".c": SLOP / "c" / "core" / "pricing.c",
    ".zig": SLOP / "zig" / "core" / "pricing.zig",
}
SVELTE_SEED = (
    '<script lang="ts">\n  let count = 0;\n  function bump() { count += 1; }\n</script>\n'
    "<button on:click={bump}>{count}</button>\n"
)


# [L0] The Seed Text For One File Suffix (A Repo Fixture, Or The Inline Svelte Snippet)
def seed_text(suffix: str) -> str:
    if suffix == ".svelte":
        return SVELTE_SEED
    return SEED_PATHS[suffix].read_text(encoding="utf-8")


# [L0] Every Suffix That Has A Seed
def seed_suffixes() -> list[str]:
    return [*sorted(SEED_PATHS), ".svelte"]
