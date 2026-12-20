"""Baseline paths for `check` across several governing configs (shell: reads real paths).

A baseline file belongs to the invocation, not to one package: its entries name files relative to
one base directory, whichever nested topdown.toml governs them. A single governing config keeps
its own root as the base (the Wave 6 form). With several, the base is the baseline file's
directory when it holds every governing root, else the first root.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

import typer

from topdown.core.config import TopdownConfig
from topdown.core.models import Violation
from topdown.core.report.baseline import (
    STALE_NOTE,
    BaselineCounts,
    filter_with_baseline,
    stale_from_leftover,
)
from topdown.shell.check_options import load_baseline
from topdown.shell.runner import relative_posix

BASELINE_ERROR_NOTICE = "Topdown baseline error: {error}; findings are not filtered by baseline."


# [entry] Filter Findings With config.baseline Without Echoing Stale Notes To Stderr
def apply_config_baseline(
    findings: Sequence[Violation], config: TopdownConfig
) -> tuple[tuple[Violation, ...], int, tuple[str, ...]]:
    counts, error = load_config_baseline(config)
    if error is not None:
        return tuple(findings), 0, (BASELINE_ERROR_NOTICE.format(error=error),)
    if counts is None or not findings:
        return tuple(findings), 0, ()
    outcome = filter_with_baseline(findings, counts)
    return tuple(outcome.remaining), outcome.suppressed_count, ()


# [entry] Notice Line When A Configured Baseline Cannot Be Loaded (Empty When Valid Or Unset)
def baseline_error_notice(config: TopdownConfig) -> tuple[str, ...]:
    _counts, error = load_config_baseline(config)
    return (BASELINE_ERROR_NOTICE.format(error=error),) if error is not None else ()


# [entry] Load The Baseline Configured By topdown.toml, Or (None, None) When Unset
def load_config_baseline(config: TopdownConfig) -> tuple[BaselineCounts | None, str | None]:
    if config.baseline is None:
        return None, None
    root = Path(config.root_posix) if config.root_posix else Path.cwd()
    return load_baseline(resolve_config_baseline(root, config.baseline))


# [entry] Cache Stamp For config.baseline ("" When Unset, "missing" When Absent, Else SHA-256)
def config_baseline_stamp(config: TopdownConfig) -> str:
    if config.baseline is None:
        return ""
    root = Path(config.root_posix) if config.root_posix else Path.cwd()
    path = resolve_config_baseline(root, config.baseline)
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return "missing"


# [entry] Resolve A Config's baseline Path Relative To Its Governing Root (Absolute Passes Through)
def resolve_config_baseline(config_root: Path, configured: str) -> Path:
    path = Path(configured)
    return path if path.is_absolute() else config_root / path


# [entry] The Directory Baseline Entry Paths Are Relative To
def baseline_base(baseline_file: Path, roots: Sequence[Path]) -> Path:
    first = roots[0].resolve()
    if len(roots) == 1:
        return first
    folder = baseline_file.resolve().parent
    return folder if all(root.resolve().is_relative_to(folder) for root in roots) else first


# [entry] Violations With Paths Re-Based From Their Governing Root To The Baseline Base
def rebase_paths(
    violations: Sequence[Violation], origins: Sequence[Path], base: Path
) -> list[Violation]:
    return [
        violation
        if origin.resolve() == base
        else replace(violation, path=relative_posix(origin / violation.path, base))
        for violation, origin in zip(violations, origins, strict=True)
    ]


# [entry] Positions Of The Violations The Baseline Does Not Absorb, And How Many It Absorbed
def unsuppressed_positions(
    rebased: Sequence[Violation], counts: BaselineCounts
) -> tuple[list[int], int]:
    outcome = filter_with_baseline(rebased, counts)
    _note_stale(counts, outcome.leftover)
    kept = {id(violation) for violation in outcome.remaining}
    positions = [index for index, violation in enumerate(rebased) if id(violation) in kept]
    return positions, outcome.suppressed_count


# One stderr line naming stale version-2 `<module>` entries; not a finding, exit unchanged
def _note_stale(counts: BaselineCounts, leftover: BaselineCounts) -> None:
    stale = stale_from_leftover(counts, leftover)
    if stale:
        typer.echo(STALE_NOTE.format(count=len(stale), path=stale[0][0]), err=True)
