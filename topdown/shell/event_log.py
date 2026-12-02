"""Local git-ignored event log: `.topdown/events.jsonl` append and read (shell: I/O, clock)."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path

LOG_DIR = ".topdown"
LOG_FILE = "events.jsonl"
GITIGNORE_FILE = ".gitignore"
# Bodies earlier releases wrote; they ignore trust.toml, so they are upgraded in place.
OLD_GITIGNORE_BODIES = ("*\n", "*\n!.gitignore\n")
GITIGNORE_BODY = "*\n!.gitignore\n!trust.toml\n"


# [L1] Append One Event Line To `.topdown/events.jsonl`; A Reason On Failure, Never Raises
def append_event(config_root: Path, event: Mapping[str, object]) -> str | None:
    return append_log_lines(config_root, LOG_FILE, [json.dumps(event)])


# [L2] Append Lines To A File In `.topdown/` (Created With Its `.gitignore`); A Reason On Failure
def append_log_lines(config_root: Path, file_name: str, lines: Sequence[str]) -> str | None:
    body = "".join(f"{line}\n" for line in lines)
    try:
        prepare_log_dir(config_root / LOG_DIR)
        log_path = config_root / LOG_DIR / file_name
        lead = "" if _ends_cleanly(log_path) else "\n"
        with log_path.open("a", encoding="utf-8") as handle:
            handle.write(lead + body)
    except OSError as exc:
        # Why: the hook runs after every edit. A log that cannot be written (read-only or missing
        # directory, full disk) must never fail or block the edit, so the caller prints one stderr
        # notice and the hook's exit code is left alone.
        return exc.strerror or str(exc)
    return None


# [L3] Whether The File Is Missing, Empty Or Already Ends In A Newline (Hand Edits May Not)
def _ends_cleanly(log_path: Path) -> bool:
    if not log_path.is_file() or log_path.stat().st_size == 0:
        return True
    with log_path.open("rb") as handle:
        handle.seek(-1, 2)
        return handle.read(1) == b"\n"


# [L0] Events Logged So Far (Oldest First) And How Many Lines Were Skipped As Unparsable;
# OSError/ValueError When The Log Is Unreadable Or Hostile (Too Deep Or Large To Parse)
def read_events(config_root: Path) -> tuple[tuple[dict[str, object], ...], int]:
    log_path = config_root / LOG_DIR / LOG_FILE
    if not log_path.is_file():
        return (), 0
    try:
        text = log_path.read_text(encoding="utf-8", errors="replace")
    except MemoryError as exc:  # Why: a hostile huge log is an unreadable one, never a crash
        raise OSError("the event log is too large to read") from exc
    events: list[dict[str, object]] = []
    skipped = 0
    for line in text.splitlines():
        if not line.strip():
            continue
        event = _parse_event(line)
        if event is None:
            skipped += 1
            continue
        events.append(event)
    return tuple(events), skipped


# [L2] UTC Timestamp For A Log Record, ISO-8601 To The Second
def utc_timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# [L3] Create `.topdown/` And Its `.gitignore` (An Old Body Is Upgraded); Raises OSError
def prepare_log_dir(log_dir: Path) -> None:
    log_dir.mkdir(parents=True, exist_ok=True)
    ignore = log_dir / GITIGNORE_FILE
    if not ignore.exists():
        ignore.write_text(GITIGNORE_BODY, encoding="utf-8")
    elif ignore.read_text(encoding="utf-8").replace("\r\n", "\n") in OLD_GITIGNORE_BODIES:
        ignore.write_text(GITIGNORE_BODY, encoding="utf-8")


# [L3] One Event Object From A Log Line; None When The Line Is Not A JSON Object
def _parse_event(line: str) -> dict[str, object] | None:
    try:
        value = json.loads(line)
    except json.JSONDecodeError:
        return None
    except (RecursionError, MemoryError) as exc:  # Why: a hostile line makes the whole log unread
        raise ValueError("the event log holds a line too deep or large to read") from exc
    return value if isinstance(value, dict) else None
