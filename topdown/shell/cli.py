"""Typer CLI: `topdown <paths...>` / `topdown check` plus the config, init, setup, hook, doctor,
rules subcommands (handlers live in `cli_commands.py`, check orchestration in `check_run.py`)."""

from __future__ import annotations

import io
import json
import sys
from collections.abc import Sequence
from pathlib import Path

import typer
from typer.core import TyperGroup

import topdown
from topdown.core.report.schema import version_json_payload
from topdown.shell import cli_commands
from topdown.shell.check_options import EXIT_ERROR, EXIT_OK, EXIT_VIOLATIONS, CheckOptions
from topdown.shell.check_run import run_check
from topdown.shell.entry import VERSION_JSON_ARGVS

GROUP_FLAGS = frozenset({"--help", "--version"})


class DefaultCheckGroup(TyperGroup):
    """Route `topdown <paths...>` (anything that is not a subcommand or group flag) to `check`."""

    def parse_args(self, ctx: typer.Context, args: list[str]) -> list[str]:
        if args and args[0] not in self.commands and args[0] not in GROUP_FLAGS:
            args = ["check", *args]
        # A bare `--changed` means HEAD; a path after it is never taken as the ref.
        args = ["--changed=HEAD" if arg == "--changed" else arg for arg in args]
        return super().parse_args(ctx, args)


app = typer.Typer(
    cls=DefaultCheckGroup,
    name="topdown",
    add_completion=False,
    no_args_is_help=True,
    help="Topdown: tree-sitter architecture checker. `topdown <paths...>` equals `topdown check`.",
)

app.add_typer(cli_commands.COMMANDS)


# [entry] Console-Script And `python -m topdown` Entry Point
def main_entry(argv: Sequence[str] | None = None) -> int:
    _use_utf8_streams()
    effective = sys.argv[1:] if argv is None else list(argv)
    if effective in VERSION_JSON_ARGVS:
        typer.echo(json.dumps(version_json_payload(resolve_version())))
        return EXIT_OK
    try:
        app(args=None if argv is None else list(argv), prog_name="topdown")
    except SystemExit as exc:
        return _exit_code(exc)
    except Exception as exc:  # internal crash: report it, never masquerade as "violations" (1)
        typer.echo(f"topdown: internal error: {type(exc).__name__}: {exc}", err=True)
        return EXIT_ERROR
    return EXIT_OK


# [entry] Group Callback Carrying --version
@app.callback()
def root(
    version: bool = typer.Option(
        False,
        "--version",
        help="Show the Topdown version and exit.",
        callback=lambda value: _show_version(value),
        is_eager=True,
    ),
) -> None:
    """Topdown: tree-sitter architecture checker."""


# [entry] Default Check Command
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
    outline: bool = typer.Option(
        False, "--outline", help="Per-file function/tier outline. Only one mode per run."
    ),
    xray: bool = typer.Option(
        False, "--xray", help="Per-function async/error/IO signals. Only one mode per run."
    ),
    receipt: bool = typer.Option(
        False,
        "--receipt",
        help="Verification receipt (Markdown; JSON with --json). Only one mode per run.",
    ),
    refactor_plan: bool = typer.Option(
        False, "--refactor-plan", help="Phased refactor queue. Only one mode per run."
    ),
    churn: bool = typer.Option(False, "--churn", help="Rank --refactor-plan by git churn."),
    baseline: Path | None = typer.Option(None, "--baseline", help="Suppress known violations."),
    write_baseline: Path | None = typer.Option(
        None,
        "--write-baseline",
        help="Write current violations as a baseline file. Only one mode per run.",
    ),
    accept_new: bool = typer.Option(
        False, "--accept-new", help="Let --write-baseline add entries (default: refuse growth)."
    ),
    strict: bool = typer.Option(
        False,
        "--strict",
        help="Promote warn findings to block (target categories excepted).",
    ),
) -> None:
    """Check source files against Topdown rules (exit 0 clean or warn-only, 1 block, 2 errors)."""
    options = CheckOptions(
        paths=tuple(paths),
        as_json=as_json,
        config_path=config,
        changed_ref=changed,
        outline=outline,
        xray=xray,
        receipt=receipt,
        refactor_plan=refactor_plan,
        churn=churn,
        baseline_path=baseline,
        write_baseline=write_baseline,
        accept_new=accept_new,
        strict=strict,
    )
    raise typer.Exit(run_check(options))


# Print The Version And Exit When --version Was Passed
def _show_version(requested: bool) -> None:
    if not requested:
        return
    typer.echo(f"topdown {resolve_version()}")
    raise typer.Exit(EXIT_OK)


# Version From Package Source (Matches The Running Code Even With Stale Editable Metadata)
def resolve_version() -> str:
    return topdown.__version__


# Emit UTF-8 on stdout/stderr whatever the console code page (Windows pipes default to cp1252)
def _use_utf8_streams() -> None:
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8", errors="replace")


# Integer Exit Code Carried By A SystemExit
def _exit_code(exc: SystemExit) -> int:
    if isinstance(exc.code, int):
        return exc.code
    return EXIT_OK if exc.code is None else EXIT_VIOLATIONS
