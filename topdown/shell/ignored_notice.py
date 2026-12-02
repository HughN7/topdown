"""The Stop notice for git-ignored source files: which ones count, and how the line reads."""

from __future__ import annotations

from pathlib import Path

from topdown.core.config import TopdownConfig
from topdown.shell import runner
from topdown.shell.base_config import base_config_for
from topdown.shell.git import BaseRef
from topdown.shell.git_ignored import IgnoredListing
from topdown.shell.hook_basis import is_excluded

IGNORED_LINE = "{count} git-ignored source files were not checked: {names}"
PARTIAL_LINE = "at least {count} git-ignored source files were not checked: {names}"
IGNORED_NAMED = 3


# [L1] The Notice Line For A Listing: Exact Count Only When Complete; Names Made Printable
def ignored_line(listing: IgnoredListing) -> str:
    template = IGNORED_LINE if listing.complete else PARTIAL_LINE
    names = ", ".join(printable(name) for name in listing.paths[:IGNORED_NAMED])
    return template.format(count=len(listing.paths), names=names)


# [L3] A Name With Every Control Or Unprintable Character Spelled As An Escape
def printable(name: str) -> str:
    return "".join(
        char if char.isprintable() else char.encode("unicode_escape").decode("ascii")
        for char in name
    )


class ApprovedExcluder:
    """A root-relative path the APPROVED config governing it excludes (never the disk's)."""

    # [L2] One Excluder For A Checkout And Its Base; Each Directory's Config Is Resolved Once
    def __init__(self, root: Path, base: BaseRef) -> None:
        self.root = root
        self.base = base
        self._configs: dict[Path, TopdownConfig] = {}

    # [L1] Whether The Approved Config Governing REL Excludes It (A Disk-Only Exclusion Never Does)
    def __call__(self, rel: str) -> bool:
        path = self.root / rel
        config = self._configs.get(path.parent)
        if config is None:
            disk = runner.load_effective_config(path.parent, None)[0]
            config = base_config_for(path.parent, self.base, disk).config
            self._configs[path.parent] = config
        return is_excluded(runner.relative_posix(path, Path(config.root_posix)), config)
