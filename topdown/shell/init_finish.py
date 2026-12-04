"""What `topdown init` does after its writes: onboarding report and CI baseline."""

from __future__ import annotations

import sys
from pathlib import Path

from topdown.shell.check_options import CheckOptions
from topdown.shell.check_run import run_check
from topdown.shell.onboard_report import emit_onboard

CI_BASELINE_NAME = ".topdown-baseline.json"
CI_RATCHET_COMMAND = f"CI: topdown check --baseline {CI_BASELINE_NAME} ."
CI_RATCHET_NOTE = (
    "Violations an agent commits become legacy for the hook; the CI ratchet is what catches them."
)


# [L1] Onboarding Report And Ratchet Baseline After A Successful Init (Skipped On Failure/--dry-run)
def finish_init(
    code: int,
    root_dir: Path,
    *,
    dry_run: bool,
    as_json: bool,
    baseline: bool,
) -> int:
    if code == 0:
        emit_onboard(root_dir, as_json=as_json)
    if code != 0 or dry_run or not baseline:
        return code
    return write_ci_baseline(root_dir)


# [L2] Write The CI Ratchet Baseline Through The Check Pipeline, Then Print How CI Uses It
def write_ci_baseline(root_dir: Path) -> int:
    code = run_check(
        CheckOptions(paths=(str(root_dir),), write_baseline=root_dir / CI_BASELINE_NAME)
    )
    if code != 0:
        return code
    print(CI_RATCHET_COMMAND, file=sys.stderr)
    print(CI_RATCHET_NOTE, file=sys.stderr)
    return 0
