"""Console entry point: `topdown hook --pre-tool` skips the full CLI import (it runs on every
shell command an agent makes); everything else goes to the shell CLI."""

from __future__ import annotations

import sys

PRE_TOOL_ARGV = ["hook", "--pre-tool"]


# [entry] Fast Path For The PreToolUse Guard, Else Delegate To The Shell CLI
def main() -> int:
    if sys.argv[1:] == PRE_TOOL_ARGV:
        from topdown.shell.pre_tool_guard import run_pre_tool

        return run_pre_tool(sys.stdin.buffer.read().decode("utf-8", errors="replace"))
    from topdown.shell.grammar_probe import install_pack_notice

    install_pack_notice()  # Why: the first pack grammar load may download; say so (stderr).
    from topdown.shell.cli import main_entry

    return main_entry()
