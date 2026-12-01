"""Pure move classifiers: plain before/after data in, `Move` lists out (lane A1)."""

from __future__ import annotations

from collections.abc import Sequence

from topdown.core.audit.models import Move, RefMove, WaiverSighting
from topdown.core.config import TopdownConfig


# [L0] Waiver Keys Added Or Moved (Same Key, Different Symbol) Between The Since Blob And Disk
def waiver_moves(before: Sequence[WaiverSighting], after: Sequence[WaiverSighting]) -> list[Move]:
    """Compare waiver sightings at `--since` with the current ones."""
    raise NotImplementedError


# [L0] Config Loosening Or Deletion Between The Config At Since And The Config On Disk
def config_moves(
    before_cfg: TopdownConfig | None,
    after_cfg: TopdownConfig | None,
    before_text: str | None,
    after_text: str | None,
) -> list[Move]:
    """`None` config means no config file; texts are the raw `topdown.toml` contents."""
    raise NotImplementedError


# [L0] Remote Or Base Ref Moves That Are Not Plain Fetches
def ref_moves(entries: Sequence[RefMove]) -> list[Move]:
    """Fetch entries are normal; `update-ref` and similar entries are moves."""
    raise NotImplementedError


# [L0] Trust Point Moved Or Deleted
def trust_moves(
    before_text: str | None, after_text: str | None, ref_entries: Sequence[RefMove]
) -> list[Move]:
    """Texts are `.topdown/trust.toml` at since and now; entries are `refs/topdown/trust/*` moves."""
    raise NotImplementedError


# [L0] `.claude/settings*.json` Files Changed Since The Commit
def settings_moves(changed_paths: Sequence[str]) -> list[Move]:
    """One `settings_changed` move per changed settings path."""
    raise NotImplementedError


# [L0] New `@generated` Markers In Judged Files
def generated_moves(before_marked: Sequence[str], after_marked: Sequence[str]) -> list[Move]:
    """Paths carrying a generated marker at since versus now; new ones are moves."""
    raise NotImplementedError
