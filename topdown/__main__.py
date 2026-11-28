"""Entry point for `python -m topdown`; delegates to the shell CLI."""

from __future__ import annotations


# [L0] Delegate To Shell CLI
def run() -> int:
    from topdown.shell.cli import main_entry

    return main_entry()


if __name__ == "__main__":
    raise SystemExit(run())
