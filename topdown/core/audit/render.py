"""Audit report rendering: text grouped Blocks / Moves / Not covered / Summary, and JSON (lane A3)."""

from __future__ import annotations

from topdown.core.audit.models import AuditReport


# [L0] Human-Readable Report
def render_text(report: AuditReport) -> str:
    raise NotImplementedError


# [L0] Machine-Readable Report With The Same Groups
def render_json(report: AuditReport) -> dict[str, object]:
    raise NotImplementedError
