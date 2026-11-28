"""Idempotent managed documentation block helpers for AGENTS.md, CLAUDE.md, and Cursor rules."""

from __future__ import annotations

from pathlib import Path

START_MARKER = "<!-- TOPDOWN_START -->"
END_MARKER = "<!-- TOPDOWN_END -->"
PRE_CODE_GATE = (
    "- **Pre-Code Gate:** Question & complete first -> reuse L1-L3 -> stdlib first "
    "-> load-calibrated flat L0->L3."
)
INVARIANTS = (
    "- **Invariants:** Newspaper layout (`[L0]->[L1]->[L2]->[L3]`), max nesting 2, "
    "<= 80 lines/fn, pure core / I/O shell, explicit boundary types."
)
LAYOUT_DEPTH = (
    "- **Layout & Depth:** Keep functions top-down (`L0 -> L1 -> L2 -> L3`), max nesting 2, "
    "<= 80 lines/fn, pure core / I/O shell."
)
INSPECT_STEP = (
    "- **Inspect Before Editing:** Run `topdown rules <pack>`, `topdown --outline <path>`, "
    "`topdown --xray <path>`, and `topdown --receipt <path>`."
)


# [L0]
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


# [L0]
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


# [L2]
def build_agents_managed_block(
    *,
    languages: tuple[str, ...],
    packs: tuple[str, ...],
    verify_commands: tuple[str, ...],
    pure_dirs: tuple[str, ...] = (),
    shell_dirs: tuple[str, ...] = (),
) -> str:
    """Render a compact (<= 30 line) managed AGENTS.md/CLAUDE.md summary block."""
    lang_summary = ", ".join(languages) if languages else "none detected"
    pack_summary = ", ".join(packs) if packs else "core/base.md"
    lines = [
        START_MARKER,
        "## Topdown Architecture Rules",
        PRE_CODE_GATE,
        INVARIANTS,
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
        "- **CLI:** `topdown --outline`, `topdown --xray`, `topdown --changed`, "
        "`topdown --receipt`, `topdown rules`, `topdown config`, `topdown setup`, "
        "`topdown doctor`, `topdown uninstall`."
    )
    lines.append(END_MARKER)
    return "\n".join(lines)


# [L2]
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
        f"- **Active Rule Packs:** {pack_summary}",
        INSPECT_STEP,
        "",
    ]
    return "\n".join(lines)


# [L2]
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


# [L2]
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


# [L3]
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
