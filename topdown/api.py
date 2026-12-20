"""Public Python library API for Topdown (`topdown.api.check`)."""

from __future__ import annotations

import contextlib
import io
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from topdown.core.report.schema import SCHEMA_VERSION
from topdown.core.rule_levels import has_blocking
from topdown.shell import check_output, check_run, runner
from topdown.shell.check_options import (
    EXIT_ERROR,
    EXIT_OK,
    EXIT_VIOLATIONS,
    CheckOptions,
    validate_options,
)

__all__ = ["CheckFinding", "CheckResult", "check"]


@dataclass(frozen=True)
class CheckFinding:
    """Single rule finding returned by `topdown.api.check`."""

    file: str
    line: int
    rule: str
    category: str
    level: str
    message: str
    symbol: str | None = None
    waived: bool = False

    def to_dict(self) -> dict[str, object]:
        return {
            "file": self.file,
            "line": self.line,
            "rule": self.rule,
            "category": self.category,
            "level": self.level,
            "message": self.message,
            "symbol": self.symbol,
            "waived": self.waived,
        }


@dataclass(frozen=True)
class CheckResult:
    """Structured outcome returned by `topdown.api.check`."""

    schema_version: int
    exit_code: int
    files_checked: int
    blocking_count: int
    advisory_count: int
    findings: tuple[CheckFinding, ...]
    changed_ref: str | None = None

    @property
    def passed(self) -> bool:
        return self.exit_code == EXIT_OK

    def to_dict(self) -> dict[str, object]:
        return {
            "schema_version": self.schema_version,
            "exit_code": self.exit_code,
            "passed": self.passed,
            "files_checked": self.files_checked,
            "blocking_count": self.blocking_count,
            "advisory_count": self.advisory_count,
            "changed_ref": self.changed_ref,
            "findings": [finding.to_dict() for finding in self.findings],
        }


# [entry] Run Topdown Checks Programmatically And Return A Structured Result
def check(
    paths: str | Path | Sequence[str | Path],
    *,
    changed: bool | str | None = None,
    baseline: str | Path | None = None,
    config: str | Path | None = None,
    cwd: str | Path | None = None,
) -> CheckResult:
    """Check source files against Topdown rules without printing or raising SystemExit."""
    changed_ref = _normalize_changed(changed)
    options = CheckOptions(
        paths=_normalize_paths(paths),
        config_path=Path(config) if config is not None else None,
        changed_ref=changed_ref,
        baseline_path=Path(baseline) if baseline is not None else None,
    )
    usage_error = validate_options(options)
    if usage_error is not None:
        return _error_result(changed_ref)
    with contextlib.ExitStack() as stack:
        stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
        stack.enter_context(contextlib.redirect_stderr(io.StringIO()))
        if not _enter_cwd(stack, cwd):
            return _error_result(changed_ref)
        return _execute_check(options)


# Enter `cwd` On The Context Stack; Returns False When The Directory Cannot Be Entered
def _enter_cwd(stack: contextlib.ExitStack, cwd: str | Path | None) -> bool:
    if cwd is None:
        return True
    try:
        stack.enter_context(contextlib.chdir(cwd))
    except OSError:
        return False
    return True


# Delegate Scan, Baseline Filtering, And Exit-Code Mapping To `topdown.shell.check_run`
def _execute_check(options: CheckOptions) -> CheckResult:
    sessions, _error = runner.scan_grouped(
        options.paths,
        config_path=options.config_path,
        changed_ref=options.changed_ref,
        single_root=False,
    )
    if not sessions:
        return _error_result(options.changed_ref)
    baseline, baseline_error = check_run._load_optional_baseline(options)
    if baseline_error is not None:
        return _error_result(options.changed_ref)
    configured, cfg_error = check_run._load_configured_baselines(options, sessions)
    if cfg_error is not None:
        return _error_result(options.changed_ref)
    findings = check_run._collect_findings(options, sessions)
    filtered = check_run._apply_baseline(
        options, findings, baseline, sessions, configured=configured
    )
    return _build_result(options, sessions, filtered)


# Assemble The Immutable CheckResult Using The Same Path Ordering And Exit Rules As The CLI
def _build_result(
    options: CheckOptions,
    sessions: Sequence[runner.ScanSession],
    filtered: check_run.Findings,
) -> CheckResult:
    rows = check_output._ordered_rows(filtered.violations, filtered.roots)
    items = tuple(
        CheckFinding(
            file=row.shown,
            line=row.violation.line,
            rule=row.violation.rule,
            category=row.violation.category or "",
            level=row.violation.level,
            message=row.violation.message,
            symbol=row.violation.symbol or None,
            waived=False,
        )
        for row in rows
    )
    blocking_count = sum(1 for item in items if item.level == "block")
    advisory_count = len(items) - blocking_count
    blocked = has_blocking(filtered.violations) or filtered.syntax_blocked
    if blocked:
        exit_code = EXIT_VIOLATIONS
    elif any(session.parse_errors for session in sessions):
        exit_code = EXIT_ERROR
    else:
        exit_code = EXIT_OK
    return CheckResult(
        schema_version=SCHEMA_VERSION,
        exit_code=exit_code,
        files_checked=sum(len(session.targets.files) for session in sessions),
        blocking_count=blocking_count,
        advisory_count=advisory_count,
        findings=items,
        changed_ref=options.changed_ref,
    )


# Normalize Single Path Or Sequence Of Paths Into String Tuple
def _normalize_paths(paths: str | Path | Sequence[str | Path]) -> tuple[str, ...]:
    if isinstance(paths, (str, Path)):
        return (str(paths),)
    return tuple(str(entry) for entry in paths)


# Normalize `changed` Argument (`True` -> `"HEAD"`, `False`/`None` -> `None`, `str` -> ref)
def _normalize_changed(changed: bool | str | None) -> str | None:
    if changed is None or changed is False:
        return None
    if changed is True:
        return "HEAD"
    return changed


# Error-State CheckResult Returned When Scanning Or Configuration Fails
def _error_result(changed_ref: str | None) -> CheckResult:
    return CheckResult(
        schema_version=SCHEMA_VERSION,
        exit_code=EXIT_ERROR,
        files_checked=0,
        blocking_count=0,
        advisory_count=0,
        findings=(),
        changed_ref=changed_ref,
    )
