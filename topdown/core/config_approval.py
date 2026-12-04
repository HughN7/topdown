"""Where topdown.toml stands with approval: one state, one line, one true next step (pure).

"Approved" means the hooks' base (the remote base branch or HEAD) holds the same config the disk
does. The facts come from the same basis code the hooks use; nothing here approves anything, and
the only steps named are ones a human takes.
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
)
LINES: dict[str, str] = {
    APPROVED: "Approval: topdown.toml is approved ({source}); the hooks judge by it.",
    HEAD_ONLY: "Approval: no remote base branch is set; the hooks use the last commit (HEAD) of "
    "topdown.toml. Next: push a default branch (e.g. origin/main) to lock it to a remote base.",
    NO_GIT: "Approval: not a git repository, so the hooks judge the topdown.toml on disk. "
    "To lock it in, put the project under git and push a default branch.",
    NO_GIT_TOOL: "Approval: git is not installed, so the hooks judge the topdown.toml on disk. "
    "To lock it in, install git, put the project under git, and push a default branch.",
    NO_BASE: "Approval: no base branch yet, so the hooks judge the topdown.toml on disk. "
    "Next: commit topdown.toml.",
    IGNORED: "Approval: topdown.toml is git-ignored, so the hooks use {source}. Next: {fix}",
    UNTRACKED: "Approval: topdown.toml is not committed, so the hooks use {source}. Next: {fix}",
    UNCOMMITTED: "Approval: topdown.toml has uncommitted edits; the hooks judge by {source}. "
    "Next: {fix}",
    NOT_ON_BASE: "Approval: this topdown.toml is committed but not on the base branch; the hooks "
    "use {source}. Next: {fix}",
}


@dataclass(frozen=True)
class ApprovalFacts:
    """What the shell learned about one topdown.toml (all read from git and the hooks' basis)."""

    has_git: bool
    origin: str  # the hooks' BaseOrigin: "same", "base" or "defaults"
    base_source: str  # the base's source: "remote", "head" or "none"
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
    if facts.origin == "base" and facts.same_as_approved:
        return HEAD_ONLY if facts.base_source == "head" else APPROVED
    if facts.ignored:
        return IGNORED
    if not facts.in_head:
        return UNTRACKED
    if not facts.matches_head:
        return UNCOMMITTED
    return NOT_ON_BASE


# [L0] The One-Line Text For A State; source Is The hooks' Origin Phrase (Escaped By The Caller)
def approval_text(state: str, facts: ApprovalFacts, source: str) -> str:
    fix = _next_step(state, facts)
    return LINES[state].format(source=source, fix=fix)


# [L1] The Human Step That Clears A State: Merge Into The Base Branch Only Where A Remote Base
# Holds An Older topdown.toml; Otherwise Commit It
def _next_step(state: str, facts: ApprovalFacts) -> str:
    unignore = "un-ignores and " if state == IGNORED else ""
    if facts.base_source == "remote":
        return f"a human {unignore}commits topdown.toml and merges it into the base branch."
    return f"a human {unignore}commits topdown.toml."
