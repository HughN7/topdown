"""Typer subcommand handlers (config, init, setup, uninstall, hook, doctor, rules).

Each handler only translates CLI flags into the option records / arguments of the command module
and raises `typer.Exit` with its exit code; `cli.py` registers them on the app.
"""

from __future__ import annotations

import sys
from dataclasses import replace
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

import typer
from typer.core import TyperCommand

from topdown.shell.assets import collect_rule_pack_paths, run_rules_cli
from topdown.shell.audit_cmd import run_audit
from topdown.shell.harness_configs import parse_agent_tokens
from topdown.shell.report_cmd import ReportOptions, run_report
from topdown.shell.triage_cmd import TriageOptions, run_triage

if TYPE_CHECKING:
    from topdown.shell.setup_cmd import SetupOptions

EXIT_ERROR = 2
SCOPES = frozenset({"local", "global"})
UNINSTALL_SCOPES = frozenset({"local", "global", "all"})
CONFIG_HELP = "Path to topdown.toml."
AGENT_HELP = "Harness(es); comma-separated or repeated."
LOOP_NAMES_HELP = (
    "Allow i, j and k declared in a loop header (writes allow_loop_index_names = true/false)."
)
TIER_TAGS_HELP = "Deprecated no-op: require_tier_tags was removed (tags are optional [entry])."
COMMANDS = typer.Typer(add_completion=False)


class HookEvent(str, Enum):
    """`topdown hook --event` values."""

    EDIT = "edit"
    STOP = "stop"
    SESSION_START = "session-start"
    PRE_INVOCATION = "pre-invocation"


class HookHarness(str, Enum):
    """`topdown hook --harness` values: whose JSON the hook reads and prints."""

    CLAUDE = "claude"
    ANTIGRAVITY = "antigravity"


class SetupTarget(NamedTuple):
    """Raw `target/--scope/--agent/--home` flags shared by setup and uninstall."""

    target: Path
    scope: str | None
    agent: list[str]
    home: str | None


# Check Whether Both Standard Streams Are Connected To A Terminal (Lazy For Hook Isolation)
def is_terminal() -> bool:
    from topdown.shell.config_editor import is_terminal as _is_terminal

    return _is_terminal()


# Open The Interactive Config Editor Menu (Lazy So Importing cli_commands Skips Hook Modules)
def run_editor(config_path: Path | None) -> int:
    from topdown.shell.config_editor import run_editor as _run_editor

    return _run_editor(config_path)


class ConfigCommand(TyperCommand):
    """`topdown config` that opens the settings menu when typed bare on a terminal."""

    # Bare (Or Only --config PATH) On A Terminal Opens The Menu; Else Parses As Before
    def parse_args(self, ctx: typer.Context, args: list[str]) -> list[str]:
        explicit = _bare_config_path(args)
        if explicit is not None and is_terminal():
            ctx.exit(run_editor(explicit or None))
        return super().parse_args(ctx, args)


# "" For No Arguments, The Path For `--config PATH`/`--config=PATH` (None When Empty)
def _bare_config_path(args: list[str]) -> Path | str | None:
    if not args:
        return ""
    if len(args) == 2 and args[0] == "--config":
        return Path(args[1]) if args[1] else None
    if len(args) == 1 and args[0].startswith("--config="):
        value = args[0].split("=", 1)[1]
        return Path(value) if value else None
    return None


# [entry] `topdown config {show,enable,disable,set,reset} [key] [value]`
@COMMANDS.command("config", cls=ConfigCommand)
def config_command(
    action: str = typer.Argument(..., help="show | enable | disable | set | reset"),
    key: str | None = typer.Argument(
        None, help="Rule id, rule/category, or setting key; for `show`, a file path."
    ),
    value: str | None = typer.Argument(None, help="Value for `set`."),
    config: Path | None = typer.Option(None, "--config", help=CONFIG_HELP),
    as_json: bool = typer.Option(False, "--json", help="Machine-readable `show` output."),
) -> None:
    """Show or edit the effective topdown.toml (exit 2 on unknown keys or values)."""
    from topdown.shell.config_cmd import run_config

    raise typer.Exit(run_config(action, key, value, config_path=config, as_json=as_json))


# [entry] `topdown init [dir]`
@COMMANDS.command("init")
def init_command(
    target: Path = typer.Argument(Path("."), help="Directory to initialize."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Preview without writing."),
    force: bool = typer.Option(False, "--force", help="Overwrite an existing topdown.toml."),
    as_json: bool = typer.Option(False, "--json", help="Machine-readable manifest."),
    interactive: bool = typer.Option(False, "--interactive", help="Prompt for choices."),
    yes: bool = typer.Option(False, "--yes", help="Accept defaults (non-interactive)."),
    write_agents: bool = typer.Option(False, "--write-agents", help="Write the AGENTS.md block."),
    agents_file: str | None = typer.Option(None, "--agents-file", help="Agents doc file name."),
    scope: str | None = typer.Option(None, "--scope", help="local | global"),
    agent: list[str] = typer.Option([], "--agent", help=AGENT_HELP),
    no_hooks: bool = typer.Option(False, "--no-hooks", help="Skip hook installation."),
    no_skills: bool = typer.Option(False, "--no-skills", help="Skip skill installation."),
    no_digest: bool = typer.Option(False, "--no-digest", help="Skip the SessionStart digest hook."),
    home: str | None = typer.Option(None, "--home", help="Home directory for global scope."),
    pure_dirs: list[str] = typer.Option([], "--pure-dirs", help="Pure (no-I/O) dirs, repeatable."),
    shell_dirs: list[str] = typer.Option([], "--shell-dirs", help="Shell (I/O) dirs, repeatable."),
    baseline: bool = typer.Option(
        False, "--baseline", help="Write .topdown-baseline.json for the CI ratchet."
    ),
    tier_tags: bool | None = typer.Option(None, "--tier-tags/--no-tier-tags", help=TIER_TAGS_HELP),
    loop_names: bool | None = typer.Option(
        None, "--loop-names/--no-loop-names", help=LOOP_NAMES_HELP
    ),
) -> None:
    """Create topdown.toml and optionally wire agent harnesses."""
    from topdown.shell.init_cmd import InitOptions, run_init

    agents, error = _parse_agents(agent)
    home_dir, home_error = _home_path(home)
    error = error or home_error
    if error is None and scope is not None and scope not in SCOPES:
        error = f"Invalid --scope value: {scope}"
    if error is not None:
        typer.echo(error, err=True)
        raise typer.Exit(EXIT_ERROR)
    options = InitOptions(
        target_dir=target,
        dry_run=dry_run,
        force=force,
        as_json=as_json,
        interactive=interactive,
        yes=yes,
        write_agents=write_agents,
        agents_file=agents_file,
        scope=scope,
        agents=agents,
        install_hooks=not no_hooks,
        install_skills=not no_skills,
        install_digest=not no_digest,
        home_dir=home_dir,
        pure_dirs=tuple(pure_dirs),
        shell_dirs=tuple(shell_dirs),
        baseline=baseline,
        tier_tags=tier_tags,
        loop_names=loop_names,
    )
    raise typer.Exit(run_init(options))


# [entry] `topdown setup [dir]`
@COMMANDS.command("setup")
def setup_command(
    target: Path = typer.Argument(Path("."), help="Repository directory."),
    scope: str | None = typer.Option(None, "--scope", help="local | global"),
    agent: list[str] = typer.Option([], "--agent", help=AGENT_HELP),
    no_hooks: bool = typer.Option(False, "--no-hooks", help="Skip hook installation."),
    no_skills: bool = typer.Option(False, "--no-skills", help="Skip skill installation."),
    no_digest: bool = typer.Option(False, "--no-digest", help="Skip the SessionStart digest hook."),
    uninstall: bool = typer.Option(False, "--uninstall", help="Remove instead of install."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Preview without writing."),
    yes: bool = typer.Option(False, "--yes", help="Skip prompts."),
    as_json: bool = typer.Option(False, "--json", help="Machine-readable manifest."),
    home: str | None = typer.Option(None, "--home", help="Home directory for global scope."),
    tier_tags: bool | None = typer.Option(None, "--tier-tags/--no-tier-tags", help=TIER_TAGS_HELP),
    loop_names: bool | None = typer.Option(
        None, "--loop-names/--no-loop-names", help=LOOP_NAMES_HELP
    ),
) -> None:
    """Install (or with --uninstall remove) harness hooks and skills."""
    from topdown.shell.setup_cmd import run_setup, run_uninstall

    allowed = UNINSTALL_SCOPES if uninstall else SCOPES
    base, error = _setup_options(SetupTarget(target, scope, agent, home), allowed=allowed)
    if base is None:
        typer.echo(error, err=True)
        raise typer.Exit(EXIT_ERROR)
    options = replace(
        base,
        install_hooks=not no_hooks,
        install_skills=not no_skills,
        install_digest=not no_digest,
        uninstall=uninstall,
        dry_run=dry_run,
        yes=yes,
        as_json=as_json,
        tier_tags=tier_tags,
        loop_names=loop_names,
    )
    runner_fn = run_uninstall if uninstall else run_setup
    raise typer.Exit(runner_fn(options))


# [entry] `topdown uninstall [dir]`
@COMMANDS.command("uninstall")
def uninstall_command(
    target: Path = typer.Argument(Path("."), help="Repository directory."),
    scope: str | None = typer.Option(None, "--scope", help="local | global | all"),
    agent: list[str] = typer.Option([], "--agent", help=AGENT_HELP),
    keep_agents_block: bool = typer.Option(False, "--keep-agents-block", help="Keep AGENTS block."),
    remove_config: bool = typer.Option(False, "--remove-config", help="Also delete topdown.toml."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Preview without writing."),
    yes: bool = typer.Option(False, "--yes", help="Skip prompts."),
    as_json: bool = typer.Option(False, "--json", help="Machine-readable manifest."),
    home: str | None = typer.Option(None, "--home", help="Home directory for global scope."),
) -> None:
    """Remove Topdown hooks, skills, and managed docs."""
    from topdown.shell.setup_cmd import run_uninstall

    base, error = _setup_options(SetupTarget(target, scope, agent, home), allowed=UNINSTALL_SCOPES)
    if base is None:
        typer.echo(error, err=True)
        raise typer.Exit(EXIT_ERROR)
    options = replace(
        base,
        uninstall=True,
        dry_run=dry_run,
        yes=yes,
        as_json=as_json,
        keep_agents_block=keep_agents_block,
        remove_config=remove_config,
        full_uninstall=True,
    )
    raise typer.Exit(run_uninstall(options))


# [entry] `topdown hook [--always]` (reads the harness payload from stdin)
@COMMANDS.command("hook")
def hook_command(
    always: bool = typer.Option(False, "--always", help="Run even without a topdown.toml."),
    pre_tool: bool = typer.Option(
        False, "--pre-tool", help="PreToolUse guard: ask the human before push/setup changes."
    ),
    event: HookEvent = typer.Option(
        HookEvent.EDIT,
        "--event",
        help="edit (post-edit, default), stop (end-of-turn check), session-start (digest) or "
        "pre-invocation (Antigravity: deliver edit findings).",
    ),
    harness: HookHarness = typer.Option(
        HookHarness.CLAUDE, "--harness", help="Hook JSON dialect: claude or antigravity."
    ),
) -> None:
    """Harness hook: exit 2 blocks on new violations, 0 is silent-safe."""
    if harness is HookHarness.CLAUDE and event is HookEvent.PRE_INVOCATION:
        raise typer.BadParameter("--event pre-invocation needs --harness antigravity")
    try:
        if harness is HookHarness.ANTIGRAVITY:
            code = _antigravity_hook(event, pre_tool=pre_tool, always=always)
        else:
            code = _claude_hook(event, pre_tool=pre_tool, always=always)
    except ImportError as exc:
        detail = " ".join(str(exc).splitlines()).strip() or type(exc).__name__
        typer.echo(f"topdown: hook import failed: {detail}", err=True)
        raise typer.Exit(EXIT_ERROR) from None
    raise typer.Exit(code)


# Route One Claude Hook Event (Lazy-Imported So ImportError Prints One Line)
def _claude_hook(event: HookEvent, *, pre_tool: bool, always: bool) -> int:
    if pre_tool:
        from topdown.shell.pre_tool_guard import run_pre_tool

        return run_pre_tool(sys.stdin.buffer.read().decode("utf-8", errors="replace"))
    if event is HookEvent.STOP:
        from topdown.shell.stop_check import run_stop_check

        raw_input = sys.stdin.buffer.read().decode("utf-8", errors="replace")
        return run_stop_check(raw_input)
    if event is HookEvent.SESSION_START:
        from topdown.shell.hook import run_session_start_hook

        return run_session_start_hook(always=always)
    from topdown.shell.hook import run_hook_payload

    return run_hook_payload(always=always)


# Route One Antigravity Hook Event (Lazy-Imported So ImportError Prints One Line)
def _antigravity_hook(event: HookEvent, *, pre_tool: bool, always: bool) -> int:
    from topdown.shell.antigravity import (
        run_antigravity_edit,
        run_antigravity_pre_invocation,
        run_antigravity_pre_tool,
        run_antigravity_session_start,
        run_antigravity_stop,
    )

    raw_input = sys.stdin.buffer.read().decode("utf-8", errors="replace")
    if pre_tool:
        return run_antigravity_pre_tool(raw_input)
    if event is HookEvent.STOP:
        return run_antigravity_stop(raw_input)
    if event is HookEvent.SESSION_START:
        return run_antigravity_session_start(raw_input, always=always)
    if event is HookEvent.PRE_INVOCATION:
        return run_antigravity_pre_invocation(raw_input)
    return run_antigravity_edit(raw_input, always=always)


# [entry] `topdown doctor`
@COMMANDS.command("doctor")
def doctor_command(
    config: Path | None = typer.Option(None, "--config", help=CONFIG_HELP),
    as_json: bool = typer.Option(False, "--json", help="Machine-readable checks."),
    prefetch: bool = typer.Option(
        False,
        "--prefetch",
        help="Download and load every grammar through the language pack (offline prep).",
    ),
) -> None:
    """Check the Python version, tree-sitter grammars (provenance, ABI), PATH, and config."""
    from topdown.shell.doctor import run_doctor, run_prefetch

    if prefetch:
        raise typer.Exit(run_prefetch(as_json=as_json))
    raise typer.Exit(run_doctor(config_path=config, as_json=as_json))


# [entry] `topdown rules [--list | --table [--json] | --digest [--max-lines N]] [<pack> ...]`
@COMMANDS.command("rules")
def rules_command(
    packs: list[str] = typer.Argument(None, help="Rule pack names to print."),
    list_packs: bool = typer.Option(False, "--list", help="List available rule packs."),
    table: bool = typer.Option(False, "--table", help="Print the rule table, one line per row."),
    as_json: bool = typer.Option(False, "--json", help="With --table: print the rows as JSON."),
    digest: bool = typer.Option(False, "--digest", help="Print the short style digest."),
    max_lines: int | None = typer.Option(
        None, "--max-lines", help="With --digest: cap output to at most N lines (>= 1)."
    ),
) -> None:
    """Print bundled rule packs (default: core/base.md), the rule table, or the style digest."""
    pointer = rules_pack_pointer(packs or [])
    if pointer is not None:
        typer.echo(pointer, err=True)
        raise typer.Exit(2)
    raw_args = ["--list"] if list_packs else []
    raw_args += ["--digest"] if digest else []
    if max_lines is not None:
        raw_args += ["--max-lines", str(max_lines)]
    raw_args += ["--table"] if table else []
    raw_args += ["--json"] if as_json else []
    raise typer.Exit(run_rules_cli([*raw_args, *(packs or [])]))


# Pointer To `topdown rules --list` For A Pack Name That Does Not Resolve (None When All Do)
def rules_pack_pointer(packs: list[str]) -> str | None:
    for pack in packs:
        try:
            collect_rule_pack_paths((pack,))
        except ValueError:
            return f"Unknown rule pack: {pack}. Run `topdown rules --list` to see the pack names."
    return None


# [entry] `topdown triage [--sample N] [--rule KEY] [--seed S] [PATH]`
@COMMANDS.command("triage")
def triage_command(
    path: Path | None = typer.Argument(
        None,
        help=(
            "Scan PATH instead of the event log. When omitted, sample from .topdown/events.jsonl "
            "if it has findings, else scan '.'."
        ),
    ),
    sample: int = typer.Option(20, "--sample", help="Most findings to add per rule key."),
    rule: str | None = typer.Option(None, "--rule", help="Only sample this rule key."),
    seed: int = typer.Option(0, "--seed", help="Seed for the deterministic sample."),
) -> None:
    """Sample findings into .topdown/triage.jsonl for a verdict of tp, fp or meh."""
    options = TriageOptions(
        path=Path(".") if path is None else path,
        sample=sample,
        rule=rule,
        seed=seed,
        scan_path=path is not None,
    )
    raise typer.Exit(run_triage(options))


# [entry] `topdown report [--json] [PATH]`
@COMMANDS.command("report")
def report_command(
    path: Path = typer.Argument(Path("."), help="Repo or directory the report covers."),
    as_json: bool = typer.Option(False, "--json", help="Machine-readable report."),
) -> None:
    """Field report: block rate, hook timing, per-rule triage rates and recommendations."""
    raise typer.Exit(run_report(ReportOptions(path=path, as_json=as_json)))


# [entry] `topdown audit --since <commit> [--json] [PATH]`
@COMMANDS.command("audit")
def audit_command(
    path: Path = typer.Argument(Path("."), help="Repo or directory to audit."),
    since: str = typer.Option(..., "--since", help="Commit the audit re-judges everything since."),
    as_json: bool = typer.Option(False, "--json", help="Machine-readable report."),
) -> None:
    """A human runs this: re-judge all work since a commit and list every move an agent made."""
    raise typer.Exit(run_audit(since, path, as_json))


# Common Setup/Uninstall Target, Scope, Agents, And Home Resolution
def _setup_options(
    flags: SetupTarget, *, allowed: frozenset[str] = SCOPES
) -> tuple[SetupOptions | None, str | None]:
    agents, error = _parse_agents(flags.agent)
    home_dir, home_error = _home_path(flags.home)
    error = error or home_error
    if error is None and flags.scope is not None and flags.scope not in allowed:
        error = f"Invalid --scope value: {flags.scope}"
    if error is not None:
        return None, error
    from topdown.shell.setup_cmd import SetupOptions, resolve_home_dir

    options = SetupOptions(flags.target, resolve_home_dir(home_dir), flags.scope, agents)
    return options, None


# Parse Repeated/Comma `--agent` Values (error message on an unsupported name)
def _parse_agents(raw_agents: list[str]) -> tuple[tuple[str, ...], str | None]:
    parsed: list[str] = []
    for raw in raw_agents:
        tokens = parse_agent_tokens(raw)
        if tokens is None:
            return (), f"Unsupported agent value: {raw}"
        parsed.extend(tokens)
    return tuple(dict.fromkeys(parsed)), None


# Raw `--home` Text To A Path (An Empty Value Is An Error, Not The Current Directory)
def _home_path(raw_home: str | None) -> tuple[Path | None, str | None]:
    if raw_home is None:
        return None, None
    if not raw_home.strip():
        return None, "Invalid --home value: path cannot be empty."
    return Path(raw_home), None
