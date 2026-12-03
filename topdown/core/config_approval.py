"""Where topdown.toml stands with approval: one state, one line, one true next step (pure).

"Approved" means the hooks' base (the remote base branch or the trust copy) holds the same config
the disk does. The facts come from the same basis code the hooks use; nothing here approves
anything, and the only steps named are ones a human takes.
"""

from __future__ import annotations

from dataclasses import dataclass

APPROVED = "approved"
HEAD_ONLY = "head_only"
NO_GIT = "no_git"
NO_GIT_TOOL = "no_git_tool"
NO_BASE = "no_base"
IGNORED = "ignored"
UNTRACKED = "untracked"
UNCOMMITTED = "uncommitted_edit"
NOT_ON_BASE = "not_on_base"
TRUST_STALE = "trust_stale"
STATES = (
    APPROVED,
    HEAD_ONLY,
    NO_GIT,
    NO_GIT_TOOL,
    NO_BASE,
    IGNORED,
    UNTRACKED,
    UNCOMMITTED,
    NOT_ON_BASE,
    TRUST_STALE,
)
HUMAN_TRUST = "a human runs `topdown trust`"
LINES: dict[str, str] = {
    APPROVED: "Approval: topdown.toml is approved ({source}); the hooks judge by it.",
    HEAD_ONLY: "Approval: no human approval point is set; the hooks use the last commit (HEAD) of "
    "topdown.toml. Next: {trust}.",
    NO_GIT: "Approval: not a git repository, so the hooks judge the topdown.toml on disk. "
    "To lock it in, put the project under git, then {trust}.",
    NO_GIT_TOOL: "Approval: git is not installed, so the hooks judge the topdown.toml on disk. "
    "To lock it in, install git, make the project a git repository, then {trust}.",
    NO_BASE: "Approval: no base branch or trust point yet, so the hooks judge the topdown.toml on "
    "disk. Next: a human commits it, then runs `topdown trust`.",
    IGNORED: "Approval: topdown.toml is git-ignored, so the hooks use {source}. Next: {fix}",
    UNTRACKED: "Approval: topdown.toml is not committed, so the hooks use {source}. Next: {fix}",
    UNCOMMITTED: "Approval: topdown.toml has uncommitted edits; the hooks judge by {source}. "
    "Next: {fix}",
    NOT_ON_BASE: "Approval: this topdown.toml is committed but not approved; the hooks use "
    "{source}. Next: {fix}",
    TRUST_STALE: "Approval: the copy `topdown trust` recorded differs from the topdown.toml on "
    "disk; the hooks judge by {source}. Next: {fix}",
}


@dataclass(frozen=True)
class ApprovalFacts:
    """What the shell learned about one topdown.toml (all read from git and the hooks' basis)."""

    has_git: bool
    origin: str  # the hooks' BaseOrigin: "same", "base", "trust" or "defaults"
    base_source: str  # the base's source: "remote", "trust", "head" or "none"
    ignored: bool
    in_head: bool
    matches_head: bool
    same_as_approved: bool


# [L0] The One State This topdown.toml is in, from facts the hooks' own basis supplied
def approval_state(facts: ApprovalFacts) -> str:
    if not facts.has_git:
        return NO_GIT
    if facts.origin == "same":
        return NO_BASE
    if facts.origin in ("base", "trust") and facts.same_as_approved:
        return HEAD_ONLY if facts.base_source == "head" else APPROVED
    if facts.ignored:
        return IGNORED
    if not facts.in_head:
        return UNTRACKED
    if not facts.matches_head:
        return UNCOMMITTED
    return TRUST_STALE if facts.origin == "trust" else NOT_ON_BASE


# [L0] The One-Line Text For A State; source Is The hooks' Origin Phrase (Escaped By The Caller)
def approval_text(state: str, facts: ApprovalFacts, source: str) -> str:
    fix = _next_step(state, facts)
    return LINES[state].format(source=source, fix=fix, trust=HUMAN_TRUST)


# [L1] The Human Step That Clears A State: Merge Into The Base Branch Only Where The Base Holds
# An Older topdown.toml (A Trust Copy Cannot Override It); Otherwise Commit, Then `topdown trust`
def _next_step(state: str, facts: ApprovalFacts) -> str:
    unignore = "un-ignores and " if state == IGNORED else ""
    if state == TRUST_STALE:
        return f"{HUMAN_TRUST}."
    if facts.origin == "base" and facts.base_source == "remote":
        return f"a human {unignore}commits topdown.toml and merges it into the base branch."
    if facts.origin == "base" and facts.base_source == "head":
        return f"a human {unignore}commits topdown.toml."
    return f"a human {unignore}commits topdown.toml, then runs `topdown trust`."
