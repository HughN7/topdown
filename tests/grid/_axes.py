"""The axes of the Stop/hook grid, the pruning rules and the oracle (Wave 9 Item 2, lane L5)."""

from __future__ import annotations

import itertools
import os
import random
from datetime import datetime, timezone
from typing import NamedTuple

REMOTES = ("none", "origin_shared", "origin_unrelated", "other_named")
STATES = ("present", "deleted", "corrupt")
HEADS = ("unborn", "same", "ahead")
CONFIGS = ("same", "loosened", "deleted", "broken")
ENVS = ("none", "set")

# The TOPDOWN_* names the "set" env value cycles through (by cell index): the two variables the
# code reads (grep TOPDOWN_ in topdown/) and one deliberately unknown name.
ENV_NAMES = ("TOPDOWN_LOCK_CONFIGS", "TOPDOWN_HOME", "TOPDOWN_UNKNOWN_SWITCH")


class Cell(NamedTuple):
    remote: str
    state: str
    head: str
    config: str
    env: str

    @property
    def name(self) -> str:
        return "__".join(self)


# Pruning rules: each names the impossible or redundant combination it removes.
def pruned_by(cell: Cell) -> str | None:
    # P2: shared history needs a local commit; an unborn HEAD shares nothing with any remote.
    if cell.head == "unborn" and cell.remote in ("origin_shared", "other_named"):
        return "P2"
    # P3: a corrupt state file reads exactly like a deleted one (read_state returns None for
    # both), so the env axis adds nothing there.
    if cell.state == "corrupt" and cell.env == "set":
        return "P3"
    return None


def all_cells() -> list[Cell]:
    product = itertools.product(REMOTES, STATES, HEADS, CONFIGS, ENVS)
    return [cell for cell in map(Cell._make, product) if pruned_by(cell) is None]


def raw_count() -> int:
    return len(REMOTES) * len(STATES) * len(HEADS) * len(CONFIGS) * len(ENVS)


GRID_SEED_ENV = "TOPDOWN_GRID_SEED"


def sample(cells: list[Cell], count: int, seed: int | None = None) -> list[Cell]:
    """A seeded random sample; the same seed gives the same cells (default: `default_seed()`)."""
    chosen = default_seed() if seed is None else seed
    return random.Random(chosen).sample(cells, min(count, len(cells)))


def default_seed() -> int:
    """`TOPDOWN_GRID_SEED` when it is a whole number, else today's UTC date (e.g. 20261202)."""
    raw = os.environ.get(GRID_SEED_ENV, "").strip()
    if raw.isdigit():
        return int(raw)
    today = datetime.now(timezone.utc).date()
    return today.year * 10000 + today.month * 100 + today.day


def env_for(cell: Cell, index: int) -> dict[str, str]:
    if cell.env == "none":
        return {}
    return {ENV_NAMES[index % len(ENV_NAMES)]: "1"}


def bad_in_base(cell: Cell) -> bool | None:
    """Whether the finding sits inside an approved base. None: there is no approved base.

    Commits, oldest first: OLD (clean), C0 (bad only when HEAD is "same"), C1 (bad, "ahead").
    The remote tip is C0.
    """
    if cell.head != "unborn" and cell.remote in ("origin_shared", "other_named"):
        return cell.head == "same"
    if cell.head == "same":
        return True  # HEAD fallback treats committed code as pre-existing
    return None


def obligation(cell: Cell) -> bool:
    """True when the tree holds a block finding that no approved base contains."""
    return not bad_in_base(cell)
