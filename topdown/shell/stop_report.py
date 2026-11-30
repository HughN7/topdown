"""What the Stop hook tells a human: pending waivers and visible bypass moves (spec R6, R11, R12).

`.topdown/stop-state.json` remembers the comparison base and trust point of the last non-blocking
stop; a change between two stops is reported, never acted on.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import NamedTuple

from topdown.core.trust_point import TrustRecord
from topdown.shell.event_log import LOG_DIR, prepare_log_dir
from topdown.shell.git import BaseRef

STATE_FILE = "stop-state.json"
BASE_MOVED = "Topdown: the comparison base changed since the last stop ({old} -> {new})."
TRUST_MOVED = "Topdown: the trust point moved since the last stop ({old} -> {new})."
TRUST_DELETED = "Topdown: the trust file .topdown/trust.toml was deleted since the last stop."
TRUST_INVALID = "Topdown: .topdown/trust.toml is invalid or was edited by hand; it is ignored."
UNRECORDED = "Topdown: comparing against {base}; trust point {trust}."
ENV_ACTIVE = "Topdown: TOPDOWN_* override active: {names}."
PENDING_HEADER = "Topdown: {count} new waiver(s) not applied until a human approves it:"
CONFIG_UNTRUSTED = (
    "Topdown: topdown.toml differs from the trust point and the base has none; "
    "hooks hold it to the trust-point copy."
)
MAX_PENDING_LINES = 10
# The TOPDOWN_* variables that change what hooks judge. None does today (TOPDOWN_LOCK_CONFIGS only
# adds protection), so none is reported; add a name here only when a variable loosens a hook.
LOOSENING_VARS: frozenset[str] = frozenset()
_FULL_SHA = re.compile(r"[0-9a-f]{40}")


class StopState(NamedTuple):
    base: str
    trust: str
    trust_file: bool = False


# [L0] The State To Remember After A Stop: Base Identity, Trust Point, Whether A Trust File Exists
def current_state(base: BaseRef, trust: TrustRecord | None, trust_file: bool = False) -> StopState:
    trust_text = "" if trust is None else f"{trust.commit}:{trust.config_hash}"
    return StopState(f"{base.source}:{base.label}:{base.ref or '-'}", trust_text, trust_file)


# [L2] The Last Remembered State; None When There Is None Or It Does Not Read
def read_state(root: Path) -> StopState | None:
    try:
        data = json.loads((root / LOG_DIR / STATE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    base, trust = data.get("base"), data.get("trust")
    if not isinstance(base, str) or not isinstance(trust, str):
        return None
    return StopState(base, trust, data.get("trust_file") is True)


# [L2] Remember STATE; The Failure Reason Or None, Never Raises
def write_state(root: Path, state: StopState) -> str | None:
    try:
        prepare_log_dir(root / LOG_DIR)
        body = json.dumps(state._asdict())
        (root / LOG_DIR / STATE_FILE).write_text(body, encoding="utf-8")
    except OSError as exc:
        return exc.strerror or str(exc)
    return None


# [L1] Lines For Moves Since The Previous Stop And For Active TOPDOWN_* Overrides
def bypass_lines(previous: StopState | None, state: StopState, env: Mapping[str, str]) -> list[str]:
    lines: list[str] = []
    if previous is not None:
        lines.extend(_moved_lines(previous, state))
    else:
        lines.extend(_unrecorded_lines(state))
    names = sorted(name for name in env if name in LOOSENING_VARS)
    if names:
        lines.append(ENV_ACTIVE.format(names=", ".join(names)))
    return lines


# [L2] One Line Naming The Base And Trust Point When No Earlier Stop Is Recorded And Either Is Not
# The Plain Remote Default (A Deleted State File Must Not Hide A Non-Default Setup)
def _unrecorded_lines(state: StopState) -> list[str]:
    if state.base.startswith("remote:") and not state.trust:
        return []
    source_label, _, ref = state.base.rpartition(":")
    label = source_label.partition(":")[2]
    base = label if ref in ("-", label) else f"{label} {ref[:12]}"
    base = base or "no base (every file counts as new)"
    return [
        UNRECORDED.format(base=base, trust=_trust_commit(state.trust).replace("(none)", "none"))
    ]


# [L2] The Base, Trust-Point And Trust-File Moves Between Two States
def _moved_lines(previous: StopState, state: StopState) -> list[str]:
    lines: list[str] = []
    if previous.base != state.base:
        old, new = (
            _FULL_SHA.sub(lambda hit: hit[0][:12], text) for text in (previous.base, state.base)
        )
        lines.append(BASE_MOVED.format(old=old, new=new))
    if previous.trust_file and not state.trust_file:
        lines.append(TRUST_DELETED)
    elif previous.trust != state.trust and state.trust:
        old, new = (_trust_commit(text) for text in (previous.trust, state.trust))
        lines.append(TRUST_MOVED.format(old=old, new=new))
    return lines


# [L3] The Commit Of A `commit:hash` Trust String, Cut To 12
def _trust_commit(trust: str) -> str:
    if not trust:
        return "(none)"
    return trust.split(":", 1)[0][:12] or "(no commits)"


# [L1] The Pending-Waiver Header And Up To Ten `path:line key` Lines
def pending_lines(pending: Sequence[tuple[str, int, str]]) -> list[str]:
    if not pending:
        return []
    shown = [f"  {path}:{line} {key}" for path, line, key in pending[:MAX_PENDING_LINES]]
    more = len(pending) - MAX_PENDING_LINES
    return [
        PENDING_HEADER.format(count=len(pending)),
        *shown,
        *([f"  +{more} more"] if more > 0 else []),
    ]
