"""Pure parts of the mutation smoke runner: mutant records, snippet replacement, unittest output
parsing, status classification and the text/JSON report. No filesystem, no subprocess.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping, Sequence
from operator import attrgetter
from typing import NamedTuple

ALL_TESTS = "all"
STATUSES = ("killed", "survived", "timeout", "stale", "ok")
TIMEOUT_KILLER = "<timeout>"
CRASH_KILLER = "<run failed>"
FAILURE_LINE = re.compile(r"^(?:FAIL|ERROR): (\S+)(?: \(([^)]*)\))?", re.MULTILINE)
REQUIRED_KEYS = ("id", "file", "original", "replacement", "description", "tests")


class Mutant(NamedTuple):
    ident: str
    file: str
    original: str
    replacement: str
    description: str
    tests: tuple[str, ...]  # module names, path globs under the repo root, or ("all",)


class MutantResult(NamedTuple):
    ident: str
    status: str
    killers: tuple[str, ...]
    description: str = ""


# [L1] The Mutant Records Of Parsed Table Files, One Per File (File Stem, Parsed TOML); Sorted By Id
def parse_mutant_files(files: Sequence[tuple[str, Mapping[str, object]]]) -> list[Mutant]:
    if not files:
        raise ValueError("no mutant files found")
    mutants = [_mutant_of(stem, entry) for stem, entry in files]
    counts = Counter(mutant.ident for mutant in mutants)
    repeated = [name for name in counts if counts[name] > 1]
    if repeated:
        raise ValueError(f"duplicate mutant ids: {', '.join(sorted(repeated))}")
    return sorted(mutants, key=attrgetter("ident"))


# [L2] One Mutant From One Table File; The File Stem Must Equal The Id; Bad Fields Raise
def _mutant_of(stem: str, entry: Mapping[str, object]) -> Mutant:
    missing = [key for key in REQUIRED_KEYS if key not in entry]
    if missing:
        raise ValueError(f"mutant {stem}: missing {', '.join(missing)}")
    if entry["id"] != stem:
        raise ValueError(f"mutant file {stem}.toml must set id = {stem!r}, not {entry['id']!r}")
    tests = entry["tests"]
    if not isinstance(tests, list) or not tests or not all(isinstance(name, str) for name in tests):
        raise ValueError(f"mutant {stem}: tests must be a non-empty list of strings")
    if not entry["original"] or entry["original"] == entry["replacement"]:
        raise ValueError(f"mutant {stem}: original must be non-empty and differ")
    return Mutant(
        entry["id"],
        entry["file"],
        entry["original"],
        entry["replacement"],
        entry["description"],
        tuple(tests),
    )


# [L0] The Source With The Snippet Replaced, Or None Unless The Snippet Occurs Exactly Once
def apply_snippet(source: str, original: str, replacement: str) -> str | None:
    if not original or source.count(original) != 1:
        return None
    return source.replace(original, replacement, 1)


# [L0] Unique Failing Test Ids Read From Unittest Output (Subtest Variants Count Once)
def parse_failures(output: str) -> tuple[str, ...]:
    found: dict[str, None] = {}
    for name, where in FAILURE_LINE.findall(output):
        found[where or name] = None
    return tuple(found)


# [L1] Status Of One Run: Timeout, Killed (Failing Test Or Crash) Or Survived
def classify_run(
    failing: Sequence[str], baseline_failing: Sequence[str], *, returncode: int, timed_out: bool
) -> tuple[str, tuple[str, ...]]:
    if timed_out:
        return "timeout", (TIMEOUT_KILLER,)
    known = set(baseline_failing)
    killers = tuple(name for name in failing if name not in known)
    if killers:
        return "killed", killers
    if returncode != 0 and not baseline_failing:
        return "killed", (CRASH_KILLER,)
    return "survived", ()


# [L0] Dotted Module Name Of A Repo-Relative Test File (tests/unit/test_a.py -> tests.unit.test_a)
def dotted_module(rel_path: str) -> str:
    return rel_path.removesuffix(".py").replace("\\", "/").replace("/", ".")


# [L0] Whether A Spec Is A Path Glob (Else A Dotted Module Name Or `all`)
def is_path_spec(spec: str) -> bool:
    return "/" in spec or spec.endswith(".py") or "*" in spec


# [L0] Whether A Result Has Fewer Than N Killers (A Stale Or Errored Mutant Always Does)
def below_required(result: MutantResult, required: int) -> bool:
    return len(result.killers) < required or result.status in ("stale", "ok")


# [L1] JSON-Ready Rows: Id, Status, Killers And Killer Count Per Mutant
def results_json(results: Sequence[MutantResult]) -> dict[str, object]:
    rows = [
        {
            "id": item.ident,
            "status": item.status,
            "killers": sorted(item.killers),
            "killer_count": len(item.killers),
        }
        for item in results
    ]
    return {"mutants": rows}


# [L1] The Text Table: One Row Per Mutant, Then A Status Tally
def render_table(results: Sequence[MutantResult]) -> str:
    width = max((len(item.ident) for item in results), default=2)
    lines = [f"{'id'.ljust(width)}  {'status'.ljust(8)}  killers  first killer"]
    for item in results:
        first = sorted(item.killers)[0] if item.killers else "-"
        lines.append(
            f"{item.ident.ljust(width)}  {item.status.ljust(8)}  {len(item.killers):7}  {first}"
        )
    tally = Counter(item.status for item in results)
    lines.append("")
    lines.append(", ".join(f"{tally[name]} {name}" for name in STATUSES if tally[name]))
    return "\n".join(lines)
