"""Console entry point: `topdown hook --pre-tool` and `--version` skip the full CLI import;
everything else goes to the shell CLI."""

from __future__ import annotations

import sys

PRE_TOOL_ARGV = ["hook", "--pre-tool"]
VERSION_ARGV = ["--version"]
VERSION_JSON_ARGVS = (["--version", "--json"], ["--json", "--version"])
EXIT_ERROR = 2


# [entry] Fast Path For PreToolUse And --version, Else Delegate To The Shell CLI
def main() -> int:
    argv = sys.argv[1:]
    if argv == PRE_TOOL_ARGV:
        try:
            from topdown.shell.pre_tool_guard import run_pre_tool
        except ImportError as exc:
            detail = " ".join(str(exc).splitlines()).strip() or type(exc).__name__
            print(f"topdown: hook import failed: {detail}", file=sys.stderr)
            return EXIT_ERROR

        return run_pre_tool(sys.stdin.buffer.read().decode("utf-8", errors="replace"))
    if argv == VERSION_ARGV:
        import topdown

        print(f"topdown {topdown.__version__}")
        return 0
    if argv in VERSION_JSON_ARGVS:
        import json

        import topdown
        from topdown.core.report.schema import version_json_payload

        print(json.dumps(version_json_payload(topdown.__version__)))
        return 0
    return _run_cli()


# Import And Run The Full CLI, Turning Missing Dependencies Into One Error Line
def _run_cli() -> int:
    try:
        from topdown.shell.grammar_probe import install_pack_notice

        install_pack_notice()  # Why: the first pack grammar load may download; say so (stderr).
        from topdown.shell.cli import main_entry
    except ModuleNotFoundError as exc:
        print(_missing_dependency_message(exc), file=sys.stderr)
        return EXIT_ERROR
    return main_entry()


# One Concise Line Naming A Missing Runtime Dependency (No Traceback)
def _missing_dependency_message(exc: ModuleNotFoundError) -> str:
    name = exc.name or str(exc)
    if name == "tree_sitter" or name.startswith("tree_sitter_"):
        from topdown.shell.install_text import REINSTALL_COMMAND

        return f"topdown: missing dependency '{name}'; reinstall ({REINSTALL_COMMAND})"
    return f"topdown: missing dependency '{name}': {exc}"
