"""The one-question offer that opens the settings menu after onboarding (setup and init)."""

from __future__ import annotations

from pathlib import Path

from topdown.shell.config_editor import run_editor
from topdown.shell.hook import is_lock_enabled
from topdown.shell.prompts import ask_confirm, is_interactive_tty

SETTINGS_OFFER = "Change any other setting now?"


# [L2] Init Offers The Menu Only When Onboarding Finished Cleanly And Wrote Something
def offer_menu_after_init(repo_root: Path, *, finished: bool, code: int, skip: bool) -> None:
    if finished and code == 0 and not skip:
        offer_settings_menu(repo_root)  # the offer only edits config; hooks judge against base


# [L3] After Interactive Onboarding Only: One Default-No Question, Then The Settings Menu On Yes
def offer_settings_menu(repo_root: Path) -> None:
    if is_lock_enabled() or not is_interactive_tty():
        return
    if not ask_confirm(SETTINGS_OFFER, default=False):
        return
    toml_path = repo_root / "topdown.toml"
    run_editor(toml_path if toml_path.is_file() else None)
