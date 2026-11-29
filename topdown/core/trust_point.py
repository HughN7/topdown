"""Trust point record: the approved commit, a hash of the config tree and a copy of each config.

Pure text in, text out (no file, git or clock access): `topdown/shell/trust.py` reads and writes
`.topdown/trust.toml` around these functions.
"""

from __future__ import annotations

import hashlib
import json
import tomllib
from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class TrustRecord:
    commit: str
    config_hash: str
    configs: tuple[tuple[str, str], ...] = ()


# [L0] SHA-256 Over The Config Copies Sorted By Path, Each Entry NUL-Framed, CRLF Read As LF
def config_tree_hash(files: Sequence[tuple[str, str]]) -> str:
    digest = hashlib.sha256()
    for path, text in sorted(files, key=_entry_path):
        normalized = text.replace("\r\n", "\n")
        digest.update(f"{path}\0{normalized}\0".encode())
    return digest.hexdigest()


# [L0] The Trust File's TOML Text: Commit, Config Hash, Then One `[configs]` Line Per Copy
def render_trust(record: TrustRecord) -> str:
    lines = [
        f"commit = {_toml_string(record.commit)}",
        f"config_hash = {_toml_string(record.config_hash)}",
        "",
        "[configs]",
    ]
    lines += [f"{_toml_string(path)} = {_toml_string(text)}" for path, text in record.configs]
    return "\n".join(lines) + "\n"


# [L0] A Trust Record From Its TOML Text; None On Bad TOML, A Missing Key Or A Non-String Value
def parse_trust(text: str) -> TrustRecord | None:
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return None
    commit = data.get("commit")
    config_hash = data.get("config_hash")
    configs = data.get("configs", {})
    if not isinstance(commit, str) or not isinstance(config_hash, str):
        return None
    if not isinstance(configs, dict) or not all(isinstance(item, str) for item in configs.values()):
        return None
    entries = tuple(sorted(configs.items(), key=_entry_path))
    return TrustRecord(commit, config_hash, entries)


# [L3] The Sort Key Of A (Path, Text) Entry
def _entry_path(entry: tuple[str, str]) -> str:
    return entry[0]


# [L3] A TOML Basic String For A Value: JSON Escapes, With DEL Escaped Too (TOML Rejects It Raw)
def _toml_string(value: str) -> str:
    return json.dumps(value, ensure_ascii=False).replace("\x7f", "\\u007f")
