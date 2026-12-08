"""Entry point for `python -m topdown`; delegates to the shell CLI."""

from __future__ import annotations


# [entry] Delegate To Shell CLI
def run() -> int:
    from topdown.shell.entry import main

    return main()


if __name__ == "__main__":
    raise SystemExit(run())
