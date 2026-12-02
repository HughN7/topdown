"""`topdown hook --pre-tool`: Claude Code asks the human before an agent's shell command or
settings edit approves or removes Topdown's state (the trust point, the config, the trust ref,
the remotes, the hooks themselves).

It only ever answers "ask" (never "deny"), stays quiet outside a Topdown-governed repo (except for
uninstall and settings edits), and any payload it cannot read falls through to Claude Code's
normal permission flow. It imports only the standard library so each call stays fast."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from pathlib import Path

SEGMENT_SPLIT = re.compile(r"&&|\|\||[;|&\n]")
WORD_SPLIT = re.compile(r"""[\s"'`()<>{}]+""")
REMOVE_WORDS = frozenset(
    {"rm", "rmdir", "rd", "mv", "move", "del", "erase", "remove-item", "ri", "move-item", "mi"}
)
REMOTE_EDIT_WORDS = frozenset({"add", "remove", "rm", "rename", "set-url"})
GIT_VALUE_OPTIONS = frozenset({"-c", "--git-dir", "--work-tree", "--namespace"})
STATE_NAMES = frozenset({".topdown", "topdown.toml"})
TRUST_REF = "refs/topdown"
REMOTE_REFS = "refs/remotes/"
SETTINGS_FILES = (
    ".claude/settings.json",
    ".claude/settings.local.json",
    ".agents/hooks.json",
    ".gemini/config/hooks.json",
    ".opencode/plugins/topdown.js",
    "opencode/plugins/topdown.js",
    "opencode.json",
    "opencode.jsonc",
)
EDIT_TARGET_KEYS = ("file_path", "notebook_path", "path")
ALWAYS_ASK = frozenset({"uninstall"})
APPROVE_TAIL = "This approves the current code as reviewed; only approve if you reviewed it."
PUSH_REASON = (
    "Pushing makes this code the reviewed base Topdown compares against; "
    "only approve if you reviewed it."
)
SETTINGS_REASON = "This changes the hooks that check the agent's work."
UNINSTALL_REASON = "This removes the hooks that check the agent's work. Only approve if asked."


# [L0] Print An "ask" Decision For A Guarded Tool Call; Always Exit 0 (Never Block)
def run_pre_tool(raw_input: str) -> int:
    try:
        payload = json.loads(raw_input) if raw_input.strip() else None
        reason = _reason_for(payload) if isinstance(payload, dict) else None
        if reason is not None:
            decision = {
                "hookEventName": "PreToolUse",
                "permissionDecision": "ask",
                "permissionDecisionReason": reason,
            }
            print(json.dumps({"hookSpecificOutput": decision}))
    except Exception:  # Why: a guard bug must fall through to the normal permission flow.
        return 0
    return 0


# [L1] Why The Human Must Be Asked About This Tool Call, Or None
def _reason_for(payload: dict[str, object]) -> str | None:
    tool_input = payload.get("tool_input")
    if not isinstance(tool_input, dict):
        return None
    for key in EDIT_TARGET_KEYS:
        target = tool_input.get(key)
        path = ("/" + target.replace("\\", "/").lower()) if isinstance(target, str) else ""
        if any(path.endswith("/" + name) for name in SETTINGS_FILES):
            return SETTINGS_REASON
    command = tool_input.get("command")
    segments = _segment_words(command) if isinstance(command, str) else []
    name = guarded_action(segments)
    if name is None:
        return None
    if name not in ALWAYS_ASK and not _is_governed(payload.get("cwd"), segments):
        return None
    return GUARDED_ACTIONS[name][1]


# [L2] The Name Of The Guarded Action The Shell Segments Perform, Or None
def guarded_action(segments: list[list[str]]) -> str | None:
    for words in segments:
        name = _first_match([word.lower() for word in words])
        if name is not None:
            return name
    return None


# [L3] The Matching Action Name For One Segment's Words, Or None
def _first_match(words: list[str]) -> str | None:
    return next((name for name, (matches, _why) in GUARDED_ACTIONS.items() if matches(words)), None)


# [L3] Each Shell Segment (Split On && || ; | &) As Words With Quotes Dropped, Slashes Forward
def _segment_words(command: str) -> list[list[str]]:
    result: list[list[str]] = []
    for segment in SEGMENT_SPLIT.split(command):
        words = WORD_SPLIT.split(segment.replace("\\", "/"))
        result.append([word for word in words if word])
    return result


# [L2] Is The Command Running In A Repo Topdown Governs (Config Above, Or Its Trust Directory)
def _is_governed(cwd: object, segments: list[list[str]]) -> bool:
    start = _start_dir(cwd, segments)
    root = next((up for up in [start, *start.parents] if (up / ".git").exists()), None)
    if root is None:
        return False
    if (root / ".topdown").is_dir():
        return True
    chain = [start, *start.parents]
    return any((folder / "topdown.toml").is_file() for folder in chain[: chain.index(root) + 1])


# [L3] Where The Command Runs: The Payload's cwd Moved By An Obvious `cd X` Or `git -C X`
def _start_dir(cwd: object, segments: list[list[str]]) -> Path:
    base = Path(cwd) if isinstance(cwd, str) and cwd else Path.cwd()
    target = ""
    for words in segments:
        if len(words) > 1 and words[0] == "cd":
            target = words[1]
        elif "-C" in words[:-1] and not target:
            target = words[words.index("-C") + 1]
    return (base / Path(target).expanduser()) if target else base


# [L2] `topdown trust`
def _is_trust(words: list[str]) -> bool:
    return _topdown_args(words)[:1] == ["trust"]


# [L2] `topdown hook` (The Harness Runs Hooks Itself; By Hand It Could Forge A Clean Stop)
def _is_hook(words: list[str]) -> bool:
    return _topdown_args(words)[:1] == ["hook"]


# [L2] `topdown init --force`
def _is_init_force(words: list[str]) -> bool:
    return _topdown_args(words)[:1] == ["init"] and "--force" in words


# [L2] `topdown uninstall` or `topdown setup --uninstall`
def _is_uninstall(words: list[str]) -> bool:
    args = _topdown_args(words)[:1]
    return args == ["uninstall"] or (args == ["setup"] and "--uninstall" in words)


# [L2] Remove Or Move `.topdown` Or `topdown.toml`
def _is_remove_state(words: list[str]) -> bool:
    if not REMOVE_WORDS.intersection(words):
        return False
    return any(STATE_NAMES.intersection(word.rstrip("/").split("/")) for word in words)


# [L2] `git update-ref` On `refs/topdown`
def _is_update_ref(words: list[str]) -> bool:
    sub, rest = _git_call(words)
    return sub == "update-ref" and any(TRUST_REF in word for word in rest)


# [L2] `git update-ref` On `refs/remotes/` (Forging The Remote Base)
def _is_remote_ref(words: list[str]) -> bool:
    sub, rest = _git_call(words)
    return sub == "update-ref" and any(REMOTE_REFS in word for word in rest)


# [L2] `git push` (Any Form), `gh repo create --push`, `gh pr merge`, `gh repo sync`
def _is_push(words: list[str]) -> bool:
    return _git_call(words)[0] == "push" or _is_gh_remote_move(words)


# [L3] `gh repo create ... --push`, `gh pr merge` or `gh repo sync` (Each Can Move The Remote Base)
def _is_gh_remote_move(words: list[str]) -> bool:
    programs = [word.rsplit("/", 1)[-1].removesuffix(".exe") for word in words]
    if "gh" not in programs:
        return False
    rest = [word for word in words[programs.index("gh") + 1 :] if not word.startswith("-")]
    if rest[:2] == ["repo", "sync"]:
        return True
    return rest[:2] == ["pr", "merge"] or (rest[:2] == ["repo", "create"] and "--push" in words)


# [L2] `git remote add|remove|rm|rename|set-url`
def _is_remote_change(words: list[str]) -> bool:
    sub, rest = _git_call(words)
    verbs = [word for word in rest if not word.startswith("-")][:1]
    return sub == "remote" and verbs != [] and verbs[0] in REMOTE_EDIT_WORDS


# [L3] The Words After The First `topdown` Program Word, Option Words Left Out
def _topdown_args(words: list[str]) -> list[str]:
    programs = [word.rsplit("/", 1)[-1].split("@")[0].removesuffix(".exe") for word in words]
    start = next((index for index, name in enumerate(programs) if name == "topdown"), None)
    if start is None:
        return []
    return [word for word in words[start + 1 :] if not word.startswith("-")]


# [L3] The Git Subcommand (After Global Options Such As `-C dir`, `-c k=v`) And The Words After It
def _git_call(words: list[str]) -> tuple[str, list[str]]:
    programs = [word.rsplit("/", 1)[-1] for word in words]
    start = next((index for index, name in enumerate(programs) if name in {"git", "git.exe"}), None)
    index = len(words) if start is None else start + 1
    while index < len(words) and words[index].startswith("-"):
        index += 2 if words[index] in GIT_VALUE_OPTIONS else 1
    if index >= len(words):
        return "", []
    return words[index], words[index + 1 :]


# One entry per guarded action: name -> (matcher over one segment's lowercase words, the reason)
GUARDED_ACTIONS: dict[str, tuple[Callable[[list[str]], bool], str]] = {
    "trust": (
        _is_trust,
        "`topdown trust` records the commit and config as trusted. " + APPROVE_TAIL,
    ),
    "hook": (
        _is_hook,
        "`topdown hook` is run by the harness, not by hand; running it can forge a hook result. "
        + APPROVE_TAIL,
    ),
    "init-force": (
        _is_init_force,
        "`topdown init --force` rewrites the trust point. " + APPROVE_TAIL,
    ),
    "uninstall": (_is_uninstall, UNINSTALL_REASON),
    "remove-state": (_is_remove_state, "This removes or moves Topdown's state. " + APPROVE_TAIL),
    "update-ref": (_is_update_ref, "This edits Topdown's trust ref. " + APPROVE_TAIL),
    "remote-ref": (_is_remote_ref, "This edits the remote base. " + APPROVE_TAIL),
    "push": (_is_push, PUSH_REASON),
    "remote-change": (_is_remote_change, "This changes the git remotes. " + APPROVE_TAIL),
}
