"""`topdown hook --harness antigravity`: Antigravity's hook JSON in and out of the shared checks.

Antigravity documents no exit-code or stderr channel, and its PostToolUse hook can return nothing.
So edit findings are stored in `.topdown/` and handed to the model by the next PreInvocation hook.
"""

from __future__ import annotations

import hashlib
import io
import json
import sys
from collections.abc import Callable
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import NamedTuple

from topdown.shell.event_log import LOG_DIR, append_log_lines
from topdown.shell.git import git_root_of
from topdown.shell.hook import first_payload_path, run_hook_payload, run_session_start_hook
from topdown.shell.pre_tool_guard import run_pre_tool
from topdown.shell.stop_check import run_stop_check

JsonMap = dict[str, object]
EXIT_BLOCK = 2
PENDING_FILE = "antigravity-{conversation}.jsonl"
NOT_STORED = "Topdown: could not store these findings for the agent ({reason}):\n{text}"
# Why: these ends are the user's, the harness's or an error's; the check must not restart the turn.
FINAL_REASONS = frozenset(
    {
        "ERROR",
        "MAX_FORCED_INVOCATIONS",
        "MAX_INVOCATIONS",
        "MAX_TOKEN_BUDGET_EXCEEDED",
        "USER_CANCELED",
    }
)


class _Ran(NamedTuple):
    """One shared check's exit code and captured output."""

    code: int
    stdout: str
    stderr: str


# [L0] PostToolUse: Check The Edited File; Keep Its Findings For The Next PreInvocation
def run_antigravity_edit(raw_input: str, *, always: bool = False) -> int:
    payload = _parsed(raw_input)
    call = payload.get("toolCall")
    path = first_payload_path(call.get("args") if isinstance(call, dict) else None)
    if path is None:
        return _reply({})
    folders = _folders(payload)
    target = folders[0] / path if folders else Path(path)
    shared = {
        "hook_event_name": "PostToolUse",
        "session_id": payload.get("conversationId"),
        "tool_input": {"file_path": str(target)},
    }
    ran = _captured(lambda: run_hook_payload(json.dumps(shared), always=always))
    output = _parsed(ran.stdout).get("hookSpecificOutput")
    note = output.get("additionalContext") if isinstance(output, dict) else None
    text = ran.stderr.strip() if ran.code == EXIT_BLOCK else note
    if not isinstance(text, str) or not text:
        return _reply({})
    pending = _pending_path(payload, folders)
    reason: str | None = "no workspace"
    if pending is not None:
        reason = append_log_lines(pending.parent.parent, pending.name, [json.dumps(text)])
    if reason is not None:
        print(NOT_STORED.format(reason=reason, text=text), file=sys.stderr)
        return _reply({}, code=EXIT_BLOCK)
    return _reply({})


# [L0] PreInvocation: Hand Stored Edit Findings To The Model, Once
def run_antigravity_pre_invocation(raw_input: str) -> int:
    payload = _parsed(raw_input)
    pending = _pending_path(payload, _folders(payload))
    if pending is None or not pending.is_file():
        return _reply({})
    taken = pending.with_suffix(".taken")
    pending.replace(taken)  # Why: an edit that finishes meanwhile starts a new file.
    texts = [json.loads(line) for line in taken.read_text(encoding="utf-8").splitlines() if line]
    taken.unlink()
    return _reply(_inject("\n\n".join(str(text) for text in texts)))


# [L0] Stop: Keep The Agent Working Once While Block Findings Remain In Any Workspace
def run_antigravity_stop(raw_input: str) -> int:
    payload = _parsed(raw_input)
    if payload.get("terminationReason") in FINAL_REASONS:
        return _reply({"decision": "stop"})
    reports: list[str] = []
    for root in dict.fromkeys(git_root_of(folder) or folder for folder in _folders(payload)):
        shared = {
            "hook_event_name": "Stop",
            "session_id": payload.get("conversationId"),
            "stop_hook_active": payload.get("continuationActive") is True,
            "cwd": str(root),
        }
        ran = _captured(lambda raw=json.dumps(shared): run_stop_check(raw))
        if ran.code == EXIT_BLOCK:
            reports.append(ran.stderr.strip())
    if not reports:
        return _reply({"decision": "stop"})
    return _reply({"decision": "continue", "reason": "\n\n".join(reports)})


# [L0] PreToolUse: Always Ask The Human About A Guarded Call, Else Leave Antigravity's Own Policy
def run_antigravity_pre_tool(raw_input: str) -> int:
    payload = _parsed(raw_input)
    call = payload.get("toolCall")
    args = call.get("args") if isinstance(call, dict) else None
    tool_input: JsonMap = {}
    if isinstance(args, dict):
        path = first_payload_path(args) if call.get("name") != "read_file" else None
        tool_input = {"command": args.get("CommandLine"), "file_path": path}
    folders = _folders(payload)
    shared = {"tool_input": tool_input, "cwd": str(folders[0]) if folders else ""}
    ran = _captured(lambda: run_pre_tool(json.dumps(shared)))
    decision = _parsed(ran.stdout).get("hookSpecificOutput")
    if not isinstance(decision, dict):
        return _reply({"decision": "allow"})
    reason = decision.get("permissionDecisionReason")
    return _reply({"decision": "force_ask", "reason": reason})


# [L0] SessionStart: Inject The Digest Where A topdown.toml Governs The Workspace
def run_antigravity_session_start(raw_input: str, *, always: bool = False) -> int:
    folders = _folders(_parsed(raw_input))
    if not folders:
        return _reply({})
    shared = json.dumps({"cwd": str(folders[0])})
    ran = _captured(lambda: run_session_start_hook(shared, always=always))
    text = ran.stdout.strip() if ran.code == 0 else ""
    return _reply(_inject(text) if text else {})


# [L3] The Payload As An Object ({} When It Is Not One)
def _parsed(raw_input: str) -> JsonMap:
    try:
        payload = json.loads(raw_input) if raw_input.strip() else {}
    except json.JSONDecodeError:
        return {}
    return payload if isinstance(payload, dict) else {}


# [L3] The Working Folder Then The Workspaces, Without Repeats (Empty For A Chat With No Workspace)
def _folders(payload: JsonMap) -> list[Path]:
    listed = payload.get("workspacePaths")
    named = [payload.get("cwd"), *(listed if isinstance(listed, list) else [])]
    paths = [Path(name).expanduser() for name in named if isinstance(name, str) and name.strip()]
    return list(dict.fromkeys(paths))


# [L2] Where One Conversation's Undelivered Findings Live (None Without A Workspace)
def _pending_path(payload: JsonMap, folders: list[Path]) -> Path | None:
    if not folders:
        return None
    root = git_root_of(folders[0]) or folders[0]
    name = hashlib.sha256(str(payload.get("conversationId")).encode()).hexdigest()[:16]
    return root / LOG_DIR / PENDING_FILE.format(conversation=name)


# [L3] Run A Shared Check With Its Output Captured
def _captured(check: Callable[[], int]) -> _Ran:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = check()
    return _Ran(code, out.getvalue(), err.getvalue())


# [L3] The Documented Shape That Adds A System Message To The Conversation
def _inject(text: str) -> JsonMap:
    return {"injectSteps": [{"systemMessage": {"systemMessage": text}}]}


# [L3] Print One JSON Reply
def _reply(body: JsonMap, code: int = 0) -> int:
    print(json.dumps(body))
    return code
