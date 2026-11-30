"""`topdown hook --pre-tool`: Claude Code asks the human before an agent's shell command
approves or removes Topdown's state (the trust point, the config, the trust ref, the remotes).

It only ever answers "ask" (never "deny"), and any payload it cannot read falls through to
Claude Code's normal permission flow."""

from __future__ import annotations

import json
import re
from collections.abc import Callable

SEGMENT_SPLIT = re.compile(r"&&|\|\||[;|&\n]")
WORD_SPLIT = re.compile(r"""[\s"'`()<>{}]+""")
TOPDOWN_WORDS = frozenset({"topdown", "topdown.exe"})
REMOVE_WORDS = frozenset(
    {"rm", "rmdir", "rd", "mv", "move", "del", "erase", "remove-item", "ri", "move-item", "mi"}
)
REMOTE_EDIT_WORDS = frozenset({"add", "remove", "rm", "rename", "set-url"})
STATE_NAMES = frozenset({".topdown", "topdown.toml"})
TRUST_REF = "refs/topdown"
REMOTE_REFS = "refs/remotes/"
APPROVE_TAIL = "This approves the current code as reviewed; only approve if you reviewed it."
PUSH_REASON = (
    "Pushing makes this code the reviewed base Topdown compares against; "
    "only approve if you reviewed it."
)


# [L0] Print An "ask" Decision For A Guarded Shell Command; Always Exit 0 (Never Block)
def run_pre_tool(raw_input: str) -> int:
    try:
        command = _command_of(raw_input)
        name = guarded_action(command) if command is not None else None
        if name is None:
            return 0
        decision = {
            "hookEventName": "PreToolUse",
            "permissionDecision": "ask",
            "permissionDecisionReason": GUARDED_ACTIONS[name][1],
        }
        print(json.dumps({"hookSpecificOutput": decision}))
    except Exception:  # Why: a guard bug must fall through to the normal permission flow.
        return 0
    return 0


# [L2] The Shell Command In A Hook Payload, Or None When The Payload Is Not Readable
def _command_of(raw_input: str) -> str | None:
    try:
        payload = json.loads(raw_input) if raw_input.strip() else None
    except json.JSONDecodeError:
        return None
    tool_input = payload.get("tool_input") if isinstance(payload, dict) else None
    command = tool_input.get("command") if isinstance(tool_input, dict) else None
    return command if isinstance(command, str) else None


# [L1] The Name Of The Guarded Action A Shell Command Performs, Or None
def guarded_action(command: str) -> str | None:
    for words in _segment_words(command):
        name = _first_match(words)
        if name is not None:
            return name
    return None


# [L2] The Matching Action Name For One Segment's Words, Or None
def _first_match(words: list[str]) -> str | None:
    return next((name for name, (matches, _why) in GUARDED_ACTIONS.items() if matches(words)), None)


# [L3] Each Shell Segment (Split On && || ; | &) As Lowercase Words With Quotes Dropped
def _segment_words(command: str) -> list[list[str]]:
    result: list[list[str]] = []
    for segment in SEGMENT_SPLIT.split(command):
        words = WORD_SPLIT.split(segment.replace("\\", "/").lower())
        result.append([word for word in words if word])
    return result


# [L2] `topdown trust`
def _is_trust(words: list[str]) -> bool:
    return _topdown_args(words)[:1] == ["trust"]


# [L2] `topdown init --force`
def _is_init_force(words: list[str]) -> bool:
    return _topdown_args(words)[:1] == ["init"] and "--force" in words


# [L2] Remove Or Move `.topdown` Or `topdown.toml`
def _is_remove_state(words: list[str]) -> bool:
    if not REMOVE_WORDS.intersection(words):
        return False
    return any(STATE_NAMES.intersection(word.rstrip("/").split("/")) for word in words)


# [L2] `git update-ref` On `refs/topdown`
def _is_update_ref(words: list[str]) -> bool:
    return "git" in words and "update-ref" in words and any(TRUST_REF in word for word in words)


# [L2] `git update-ref` On `refs/remotes/` (Forging The Remote Base)
def _is_remote_ref(words: list[str]) -> bool:
    return "git" in words and "update-ref" in words and any(REMOTE_REFS in word for word in words)


# [L2] `git push` (Any Form)
def _is_push(words: list[str]) -> bool:
    return "git" in words and "push" in words[words.index("git") + 1 :]


# [L2] `git remote add|remove|rm|rename|set-url`
def _is_remote_change(words: list[str]) -> bool:
    if "git" not in words or "remote" not in words:
        return False
    after = [word for word in words[words.index("remote") + 1 :] if not word.startswith("-")]
    return bool(after) and after[0] in REMOTE_EDIT_WORDS


# [L3] The Words Of A Topdown Call After "topdown", Option Words Left Out
def _topdown_args(words: list[str]) -> list[str]:
    start = next((index for index, word in enumerate(words) if word in TOPDOWN_WORDS), None)
    if start is None:
        return []
    return [word for word in words[start + 1 :] if not word.startswith("-")]


# One entry per guarded action: name -> (matcher over one segment's words, the reason shown)
GUARDED_ACTIONS: dict[str, tuple[Callable[[list[str]], bool], str]] = {
    "trust": (
        _is_trust,
        "`topdown trust` records the current commit and config as trusted. " + APPROVE_TAIL,
    ),
    "init-force": (
        _is_init_force,
        "`topdown init --force` rewrites the config and trust point. " + APPROVE_TAIL,
    ),
    "remove-state": (
        _is_remove_state,
        "This removes or moves Topdown's config or trust state. " + APPROVE_TAIL,
    ),
    "update-ref": (_is_update_ref, "This edits Topdown's trust ref. " + APPROVE_TAIL),
    "remote-ref": (
        _is_remote_ref,
        "This edits the remote base Topdown compares against. " + APPROVE_TAIL,
    ),
    "push": (_is_push, PUSH_REASON),
    "remote-change": (
        _is_remote_change,
        "This changes the git remotes Topdown compares against. " + APPROVE_TAIL,
    ),
}
