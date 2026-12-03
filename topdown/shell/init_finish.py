"""What `topdown init` does after its writes: trust point, onboarding report, CI baseline."""

from __future__ import annotations

import sys
from pathlib import Path

from topdown.shell.check_options import CheckOptions
from topdown.shell.check_run import run_check
from topdown.shell.git import git_root_of
from topdown.shell.onboard_report import emit_onboard
from topdown.shell.trust import write_trust
from topdown.shell.trust_ref import trust_point_known

CI_BASELINE_NAME = ".topdown-baseline.json"
CI_RATCHET_COMMAND = f"CI: topdown check --baseline {CI_BASELINE_NAME} ."
CI_RATCHET_NOTE = (
    "Violations an agent commits become legacy for the hook; the CI ratchet is what catches them."
)
TRUST_UNCHANGED_MESSAGE = (
    "Trust point unchanged (topdown.toml was kept); "
    "a human runs `topdown trust` to approve the current state."
)
TRUST_KEPT_MESSAGE = "Topdown trust point kept; a human runs `topdown trust` to approve new code."


# [L1] Trust Point And Ratchet Baseline After A Successful Init (Skipped On Failure And --dry-run)
def finish_init(
    code: int,
    root_dir: Path,
    toml_written: bool,
    *,
    dry_run: bool,
    force: bool,
    as_json: bool,
    baseline: bool,
) -> int:
    if code == 0 and not dry_run:
        _record_trust_point(root_dir, toml_written, force)
    if code == 0:  # Why: after the trust point, so the approval line says what the hooks will see
        emit_onboard(root_dir, as_json=as_json)
    if code != 0 or dry_run or not baseline:
        return code
    return write_ci_baseline(root_dir)


# [L2] Record The Trust Point Only On A First Setup (Or --force) That Wrote topdown.toml
def _record_trust_point(root_dir: Path, toml_written: bool, force: bool) -> None:
    if not toml_written:
        print(TRUST_UNCHANGED_MESSAGE, file=sys.stderr)
        return
    git_top = git_root_of(root_dir)
    if not force and git_top is not None and trust_point_known(git_top):
        print(TRUST_KEPT_MESSAGE, file=sys.stderr)
        return
    record, reason = write_trust(root_dir)
    if record is None:
        print(f"Topdown trust point not recorded: {reason}.", file=sys.stderr)
        return
    if reason is not None:
        print(f"Topdown trust point recorded; backup ref not written: {reason}.", file=sys.stderr)
    print(
        "Topdown trust point recorded (.topdown/trust.toml); commit it with topdown.toml.",
        file=sys.stderr,
    )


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
