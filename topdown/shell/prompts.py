"""Interactive TTY prompt adapter with lazy `questionary` loading and stdlib fallback."""

from __future__ import annotations

import sys
from types import ModuleType


# [L0]
def ask_confirm(message: str, *, default: bool = True) -> bool | None:
    """Prompt for a yes/no confirmation, returning `None` on cancellation."""
    questionary_mod = _load_questionary()
    if questionary_mod is not None:
        try:
            answer = questionary_mod.confirm(message, default=default).ask()
        except (KeyboardInterrupt, EOFError):
            return None
        return answer if isinstance(answer, bool) else None
    hint = "Y/n" if default else "y/N"
    while True:
        raw_input = read_fallback_line(f"{message} [{hint}]: ")
        if raw_input is None:
            return None
        parsed = parse_confirm_input(raw_input, default=default)
        if parsed is not None:
            return parsed
        print("Please enter 'y' or 'n'.")


# [L0]
def ask_select(
    message: str,
    choices: tuple[tuple[str, str], ...],
    *,
    default: str | None = None,
) -> str | None:
    """Prompt to select one `(value, label)` choice, returning `None` on cancellation."""
    if not choices:
        return None
    questionary_mod = _load_questionary()
    if questionary_mod is not None:
        return _questionary_select(questionary_mod, message, choices, default=default)
    return _numbered_select(message, choices, default=default)


# [L1]
def _questionary_select(
    questionary_mod: ModuleType,
    message: str,
    choices: tuple[tuple[str, str], ...],
    *,
    default: str | None,
) -> str | None:
    """Single-choice prompt through `questionary` (`None` on Ctrl-C/EOF)."""
    q_choices = [questionary_mod.Choice(title=label, value=value) for value, label in choices]
    try:
        answer = questionary_mod.select(message, choices=q_choices, default=default).ask()
    except (KeyboardInterrupt, EOFError):
        return None
    return str(answer) if answer is not None else None


# [L1]
def _numbered_select(
    message: str, choices: tuple[tuple[str, str], ...], *, default: str | None
) -> str | None:
    """Numbered single-choice prompt on plain stdin."""
    print(message)
    for index, (value, label) in enumerate(choices, start=1):
        suffix = " (default)" if default is not None and value == default else ""
        print(f"  {index}. {label}{suffix}")
    prompt_text = (
        "Enter choice number (Enter for default): "
        if default is not None
        else "Enter choice number: "
    )
    while True:
        raw_input = read_fallback_line(prompt_text)
        if raw_input is None:
            return None
        selected = parse_select_input(raw_input, choices, default=default)
        if selected is not None:
            return selected
        print(f"Please enter a number between 1 and {len(choices)}.")


# [L0]
def ask_checkbox(
    message: str,
    choices: tuple[tuple[str, str], ...],
    *,
    defaults: tuple[str, ...] = (),
) -> tuple[str, ...] | None:
    """Prompt to select zero or more `(value, label)` choices, returning `None` on cancellation."""
    if not choices:
        return ()
    default_set = frozenset(defaults)
    questionary_mod = _load_questionary()
    if questionary_mod is not None:
        q_choices = [
            questionary_mod.Choice(title=label, value=value, checked=(value in default_set))
            for value, label in choices
        ]
        try:
            answer = questionary_mod.checkbox(message, choices=q_choices).ask()
        except (KeyboardInterrupt, EOFError):
            return None
        return tuple(str(entry) for entry in answer) if answer is not None else None
    print(message)
    for index, (value, label) in enumerate(choices, start=1):
        mark = "x" if value in default_set else " "
        print(f"  {index}. [{mark}] {label}")
    while True:
        raw_input = read_fallback_line("Enter comma-separated numbers (Enter for defaults): ")
        if raw_input is None:
            return None
        selected = parse_checkbox_input(raw_input, choices, defaults=defaults)
        if selected is not None:
            return selected
        print(f"Please enter comma-separated numbers between 1 and {len(choices)}.")


# [L2]
def read_fallback_line(prompt_text: str) -> str | None:
    """Read a line from stdin, returning `None` on EOF or keyboard interrupt."""
    try:
        return input(prompt_text)
    except (KeyboardInterrupt, EOFError):
        return None


# [L3]
def is_interactive_tty() -> bool:
    """Return `True` only when both stdin and stdout are attached to a TTY."""
    return bool(sys.stdin.isatty() and sys.stdout.isatty())


# [L3]
def _load_questionary() -> ModuleType | None:
    """Import `questionary` lazily so CLI cold paths never pay import overhead."""
    try:
        import questionary
    except ImportError:
        return None
    return questionary


# [L3]
def parse_confirm_input(raw_input: str, *, default: bool) -> bool | None:
    """Parse a yes/no fallback response, returning `None` when unrecognized."""
    normalized = raw_input.strip().lower()
    if not normalized:
        return default
    if normalized in {"y", "yes"}:
        return True
    if normalized in {"n", "no"}:
        return False
    return None


# [L3]
def parse_select_input(
    raw_input: str,
    choices: tuple[tuple[str, str], ...],
    *,
    default: str | None,
) -> str | None:
    """Parse a 1-based single-selection fallback response, returning `None` if invalid."""
    stripped = raw_input.strip()
    if not stripped:
        valid_values = frozenset(value for value, _ in choices)
        return default if default in valid_values else None
    if not stripped.isascii() or not stripped.isdigit():
        return None
    index = int(stripped)
    if index < 1 or index > len(choices):
        return None
    return choices[index - 1][0]


# [L3]
def parse_checkbox_input(
    raw_input: str,
    choices: tuple[tuple[str, str], ...],
    *,
    defaults: tuple[str, ...],
) -> tuple[str, ...] | None:
    """Parse comma-separated 1-based selections, returning `None` if invalid."""
    stripped = raw_input.strip()
    if not stripped:
        default_set = frozenset(defaults)
        return tuple(value for value, _ in choices if value in default_set)
    selected: list[str] = []
    seen: set[str] = set()
    for token in stripped.split(","):
        part = token.strip()
        if not part.isascii() or not part.isdigit():
            return None
        index = int(part)
        if index < 1 or index > len(choices):
            return None
        value = choices[index - 1][0]
        if value not in seen:
            seen.add(value)
            selected.append(value)
    return tuple(selected)
