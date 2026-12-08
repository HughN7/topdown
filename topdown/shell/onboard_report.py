"""The end-of-run config report init, setup and doctor share: warnings, approval, the settings.

Everything here is a warning or a note: it never changes an exit code and never approves anything.
With --json the lines go to stderr, so stdout stays exactly what it was.
"""

from __future__ import annotations

import sys
from pathlib import Path

from topdown.shell.config_approval import approval_report
from topdown.shell.config_check import config_check_lines
from topdown.shell.config_summary import settings_summary
from topdown.shell.runner import find_config_path

CHECKS_HEADING = "Config checks (warnings only):"


# [entry] Print The Report For A Folder: Stdout In Text Mode, Stderr With --json (Stdout Unchanged)
def emit_onboard(folder: Path, *, as_json: bool) -> None:
    lines = onboard_lines(find_config_path(folder))
    if lines:
        print("\n".join(lines), file=sys.stderr if as_json else sys.stdout)


# [entry] The Full Onboarding Report: The Settings Summary, Then The Warnings And Approval Line
def onboard_lines(config_path: Path | None) -> list[str]:
    summary = settings_summary(config_path)
    checks = check_lines(config_path)
    return ["", *summary, *checks] if summary or checks else []


# [entry] The Warnings And The Approval Line For The Governing topdown.toml (No Settings List)
def check_lines(config_path: Path | None) -> list[str]:
    warnings = config_check_lines(config_path)
    lines = [CHECKS_HEADING, *(f"  - {line}" for line in warnings)] if warnings else []
    approval = approval_report(config_path)[1]
    return [*lines, approval] if approval else lines
