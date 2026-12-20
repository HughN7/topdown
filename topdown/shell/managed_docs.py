"""Idempotent managed documentation block helpers for AGENTS.md, CLAUDE.md, and Cursor rules."""

from __future__ import annotations

from pathlib import Path

from topdown.shell.assets import read_asset_text

AUDIT_RULE_HEAD = (
    "---\ntrigger: manual\n"
    "description: Human-only audit of agent work. A person starts it with @topdown-audit.\n---\n"
)
START_MARKER = "<!-- TOPDOWN_START -->"
END_MARKER = "<!-- TOPDOWN_END -->"
PRE_CODE_GATE = (
    "- **Pre-Code Gate:** Question & complete first -> reuse existing helpers -> stdlib first "
    "-> load-calibrated flat code."
)
INVARIANTS = (
    "- **Invariants:** Newspaper layout (callers above callees; optional `[entry]` marks the "
    "outer layer), nesting: aim 2, warn 3, block 4; functions: 60 code lines target, 80 cap; "
    "pure core / I/O shell, explicit boundary types."
)
LAYOUT_DEPTH = (
    "- **Layout & Depth:** Keep functions top-down (callers above callees; optional `[entry]` "
    "marks the outer layer), "
    "nesting: aim 2, warn 3, block 4; functions: 60 code lines target, 80 cap; "
    "pure core / I/O shell."
)
INSPECT_STEP = (
    "- **Inspect Before Editing:** Run `topdown rules <pack>`, `topdown --outline <path>`, "
    "`topdown --xray <path>`, and `topdown --receipt <path>`."
)
TASTE_RULINGS: tuple[str, ...] = (
    "- **No single-letter names** (x/y/z/w/u/v in math-shaped code excepted). `LLM-03/single-char`",
    "- **Early returns and guard clauses** over wrapping ifs and else-after-return. "
    "`CANON-05/guard-clause`",
    "- **Ternary chains of 2 conditions at most.** `CANON-05/nested-ternary`",
    "- **Avoid recursion**: a loop with an explicit stack; a depth or limit param documents "
    "the bound. `CANON-05/recursion`",
    "- **Avoid complex comprehensions** and iterator chains of 5+ adapters. "
    "`CANON-05/complex-comprehension`",
    "- **No tiny fragments** of 3 lines or fewer; name steps of 4+ lines. `LLM-01/single-use-tiny`",
    "- **No vague names** (data, info, result, item, ...) for anything living past 15 lines. "
    "`LLM-03/vague-name`",
)
ORDER_LINES: dict[str, str] = {
    "callers-first": (
        "- **Order (this project: callers-first):** callers above callees, "
        "optional `[entry]` entry points at the top. `CANON-01/order`"
    ),
    "callees-first": (
        "- **Order (this project: callees-first):** helpers above their callers, "
        "the orchestrator at the bottom. `CANON-01/order`"
    ),
}
ORDER_DIRECTION_POINTER = (
    "- **Order direction:** read `order` in the project's `topdown.toml` (`callers-first` "
    "when absent; `callees-first` puts helpers on top). The managed AGENTS.md block states it."
)
CONFIG_LINE = (
    "- **Config:** never change `topdown.toml` or run commands that change it unless a person "
    "asked; show them the edit first. Fix the code, not the setting."
)
HUMAN_AUDIT_LINE = (
    "- **Human audit (`/topdown-audit`):** limits and gaming routes are judged by the human audit, "
    "which only a person runs."
)
POINTER_LINES: tuple[str, ...] = (
    "Topdown rules are injected at session start (see the SessionStart digest).",
    "Inspect full packs with `topdown rules` or check edits with `topdown check --changed .`.",
)


# [entry]
def upsert_managed_agents_block(target_path: Path, block: str, *, dry_run: bool = False) -> str:
    """Create or idempotently update the Topdown managed block in an agent doc file."""
    if not target_path.exists():
        if dry_run:
            return "would_create"
        target_path.parent.mkdir(parents=True, exist_ok=True)
        target_path.write_text(block.rstrip("\n") + "\n", encoding="utf-8")
        return "created"
    existing_text = target_path.read_text(encoding="utf-8")
    updated_text = replace_or_append_managed_block(existing_text, block)
    if updated_text == existing_text:
        return "unchanged"
    if dry_run:
        return "would_update"
    target_path.write_text(updated_text, encoding="utf-8")
    return "updated"


# [entry]
def remove_managed_agents_block(target_path: Path, *, dry_run: bool = False) -> str:
    """Remove the Topdown managed block from an agent doc file while preserving user prose."""
    if not target_path.exists():
        return "missing"
    existing_text = target_path.read_text(encoding="utf-8")
    cleaned_text, had_block = strip_managed_block(existing_text)
    if not had_block:
        return "unchanged"
    if dry_run:
        return "would_remove"
    target_path.write_text(cleaned_text, encoding="utf-8")
    return "removed"


def build_agents_managed_block(
    *,
    languages: tuple[str, ...],
    packs: tuple[str, ...],
    verify_commands: tuple[str, ...],
    pure_dirs: tuple[str, ...] = (),
    shell_dirs: tuple[str, ...] = (),
    order: str = "callers-first",
) -> str:
    """Render a compact (<= 30 line) managed AGENTS.md/CLAUDE.md summary block.

    An unknown `order` raises KeyError; config validation rejects it earlier.
    """
    lang_summary = ", ".join(languages) if languages else "none detected"
    pack_summary = ", ".join(packs) if packs else "core/base.md"
    lines = [
        START_MARKER,
        "## Topdown Architecture Rules",
        PRE_CODE_GATE,
        INVARIANTS,
        *TASTE_RULINGS,
        ORDER_LINES[order],
        f"- **Languages:** {lang_summary}",
        f"- **Rule Packs (`topdown rules`):** {pack_summary}",
    ]
    boundary_parts: list[str] = []
    if pure_dirs:
        boundary_parts.append(f"pure_dirs={', '.join(pure_dirs)}")
    if shell_dirs:
        boundary_parts.append(f"shell_dirs={', '.join(shell_dirs)}")
    if boundary_parts:
        lines.append(f"- **Boundaries:** {'; '.join(boundary_parts)}")
    if verify_commands:
        lines.append(f"- **Suggested verify:** {', '.join(verify_commands)}")
    lines.append(
        "- **CLI:** `topdown --outline <file>`, `topdown --xray <file>`, "
        "`topdown check --changed .`, `topdown --receipt .`, "
        "`topdown rules`, `topdown doctor`."
    )
    lines.extend((CONFIG_LINE, HUMAN_AUDIT_LINE))
    lines.append(END_MARKER)
    return "\n".join(lines)


def build_agents_pointer_block() -> str:
    """Render a compact 2-line managed pointer block for repos with a SessionStart hook."""
    return "\n".join((START_MARKER, *POINTER_LINES, END_MARKER))


def build_antigravity_audit_rule() -> str:
    """The audit skill as an Antigravity manual rule: loaded only when a person @-mentions it.

    Antigravity documents no way to hide a skill from the model, so it is never a skill there.
    """
    _, _, body = (
        read_asset_text("skills/topdown-audit/SKILL.md").removeprefix("---\n").partition("\n---\n")
    )
    body = body.replace(
        " Use the commit they give you, `$ARGUMENTS`.", " Use the commit they give you."
    )
    return AUDIT_RULE_HEAD + body.replace("/topdown-audit", "@topdown-audit")


def build_cursor_rule_mdc(packs: tuple[str, ...]) -> str:
    """Render a thin project-local `.cursor/rules/topdown.mdc` rule shim."""
    pack_summary = ", ".join(packs) if packs else "core/base.md"
    lines = [
        "---",
        "description: Topdown architecture and Pre-Code Gate guardrails",
        "alwaysApply: true",
        "---",
        "",
        "# Topdown Guardrails",
        "",
        PRE_CODE_GATE,
        LAYOUT_DEPTH,
        *TASTE_RULINGS,
        ORDER_DIRECTION_POINTER,
        CONFIG_LINE,
        f"- **Active Rule Packs:** {pack_summary}",
        INSPECT_STEP,
        "",
    ]
    return "\n".join(lines)


def replace_or_append_managed_block(existing_text: str, block: str) -> str:
    """Replace an existing managed block slice or append cleanly with a blank separator."""
    clean_block = block.rstrip("\n")
    span = locate_managed_block_span(existing_text)
    if span is not None:
        start_idx, end_idx = span
        return existing_text[:start_idx] + clean_block + existing_text[end_idx:]
    stripped = existing_text.rstrip()
    if not stripped:
        return clean_block + "\n"
    return f"{stripped}\n\n{clean_block}\n"


def strip_managed_block(existing_text: str) -> tuple[str, bool]:
    """Remove the managed block slice and normalize surrounding blank separators."""
    span = locate_managed_block_span(existing_text)
    if span is None:
        return existing_text, False
    start_idx, end_idx = span
    before = existing_text[:start_idx].rstrip("\r\n")
    after = existing_text[end_idx:].lstrip("\r\n")
    if not before.strip():
        before = ""
    if not after.strip():
        after = ""
    if before and after:
        return f"{before}\n\n{after}", True
    if before:
        return f"{before}\n", True
    if after:
        return after, True
    return "", True


def locate_managed_block_span(content: str) -> tuple[int, int] | None:
    """Validate marker pairing and return `(start_idx, end_idx)` or `None` when absent."""
    start_count = content.count(START_MARKER)
    end_count = content.count(END_MARKER)
    if start_count == 0 and end_count == 0:
        return None
    if start_count != end_count or start_count > 1:
        raise ValueError(
            "Corrupted Topdown managed block markers: expected a single matched "
            f"{START_MARKER}/{END_MARKER} pair."
        )
    start_idx = content.index(START_MARKER)
    end_idx = content.index(END_MARKER)
    if end_idx < start_idx:
        raise ValueError(
            f"Corrupted Topdown managed block markers: {END_MARKER} appears before {START_MARKER}."
        )
    return start_idx, end_idx + len(END_MARKER)
