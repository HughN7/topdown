"""Typer CLI spine: `topdown <paths...>` and `topdown check <paths...>` plus extension points.

Extension points for later lanes:
  * New check-mode flags (--outline, --xray, --receipt, --baseline, --refactor-plan, ...): add
    options to `check` and dispatch inside `run_check` before the default violation report.
  * New subcommands (config, init, setup, hook, doctor): define a function and register it with
    `@app.command("name")`; the group routes any other first argument to `check`.
"""

from __future__ import annotations

import importlib.metadata
import json
from collections.abc import Sequence
from pathlib import Path

import typer
from typer.core import TyperGroup

import topdown
from topdown.core.models import Violation, format_rule_label
from topdown.shell import runner

DIST_NAME = "topdown-arch"
GROUP_FLAGS = frozenset({"--help", "--version"})
EXIT_OK, EXIT_VIOLATIONS, EXIT_ERROR = 0, 1, 2


class DefaultCheckGroup(TyperGroup):
    """Route `topdown <paths...>` (anything that is not a subcommand or group flag) to `check`."""

    def parse_args(self, ctx: typer.Context, args: list[str]) -> list[str]:
        if args and args[0] not in self.commands and args[0] not in GROUP_FLAGS:
            args = ["check", *args]
        return super().parse_args(ctx, _expand_bare_changed(args))


app = typer.Typer(
    cls=DefaultCheckGroup,
    name="topdown",
    add_completion=False,
    no_args_is_help=True,
    help="Topdown: tree-sitter architecture checker. `topdown <paths...>` equals `topdown check`.",
)


# [L0] Console-Script And `python -m topdown` Entry Point
def main_entry(argv: Sequence[str] | None = None) -> int:
    try:
        app(args=None if argv is None else list(argv), prog_name="topdown")
    except SystemExit as exc:
        return _exit_code(exc)
    return EXIT_OK


# [L0] Group Callback Carrying --version
@app.callback()
def root(
    version: bool = typer.Option(
        False,
        "--version",
        help="Show the Topdown version and exit.",
        callback=lambda v: _show_version(v),
        is_eager=True,
    ),
) -> None:
    """Topdown: tree-sitter architecture checker."""


# [L0] Default Check Command
@app.command("check")
def check(
    paths: list[str] = typer.Argument(..., help="Files or directories to check."),
    as_json: bool = typer.Option(False, "--json", help="Emit machine-readable JSON."),
    config: Path | None = typer.Option(None, "--config", help="Path to topdown.toml."),
    changed: str | None = typer.Option(
        None,
        "--changed",
        help="Only files changed vs git. Bare --changed = HEAD; use --changed=REF for a ref.",
    ),
) -> None:
    """Check source files against Topdown rules (exit 0 clean, 1 violations, 2 errors)."""
    raise typer.Exit(run_check(paths, as_json=as_json, config_path=config, changed_ref=changed))


# [L1] Scan, Evaluate, And Report; Returns The Process Exit Code
def run_check(
    paths: Sequence[str], *, as_json: bool, config_path: Path | None, changed_ref: str | None
) -> int:
    session, error = runner.scan_paths(paths, config_path=config_path, changed_ref=changed_ref)
    if session is None:
        typer.echo(error or "Scan failed.", err=True)
        return EXIT_ERROR
    violations = runner.evaluate_session(session)
    errors = session.parse_errors
    _emit(violations, errors, as_json=as_json)
    if errors:
        return EXIT_ERROR
    return EXIT_VIOLATIONS if violations else EXIT_OK


# [L2] Print Violations (Text Or JSON) And Parse Errors
def _emit(violations: Sequence[Violation], errors: Sequence[str], *, as_json: bool) -> None:
    if as_json:
        typer.echo(json.dumps(_json_payload(violations, errors), indent=2))
        return
    for entry in violations:
        label = format_rule_label(entry.rule, entry.category)
        typer.echo(f"{entry.path}:{entry.line}: {label} {entry.message}")
    for message in errors:
        typer.echo(message, err=True)
    typer.echo(f"topdown: {len(violations)} violations", err=True)


# [L1] Print The Version And Exit When --version Was Passed
def _show_version(requested: bool) -> None:
    if requested:
        typer.echo(f"topdown {resolve_version()}")
        raise typer.Exit(EXIT_OK)


# [L3] Version From Package Metadata, Falling Back To topdown.__version__
def resolve_version() -> str:
    try:
        return importlib.metadata.version(DIST_NAME)
    except importlib.metadata.PackageNotFoundError:
        return topdown.__version__


# [L3] JSON Envelope For Violations And Parse Errors
def _json_payload(violations: Sequence[Violation], errors: Sequence[str]) -> dict[str, object]:
    rows: list[dict[str, object]] = [
        {
            "path": entry.path,
            "line": entry.line,
            "rule": entry.rule,
            "category": entry.category,
            "message": entry.message,
            "confidence": entry.confidence,
        }
        for entry in violations
    ]
    return {"violations": rows, "parse_errors": list(errors)}


# [L3] Integer Exit Code Carried By A SystemExit
def _exit_code(exc: SystemExit) -> int:
    if isinstance(exc.code, int):
        return exc.code
    return EXIT_OK if exc.code is None else EXIT_VIOLATIONS


# [L3] Rewrite A Bare `--changed` Flag To `--changed=HEAD` (Paths Are Never Taken As Refs)
def _expand_bare_changed(args: list[str]) -> list[str]:
    return ["--changed=HEAD" if arg == "--changed" else arg for arg in args]
