"""The OpenCode plugin file `topdown setup --agent opencode` installs."""

from __future__ import annotations

from pathlib import Path

PLUGIN_RELPATH = "plugins/topdown.js"
PLUGIN_SOURCE = Path(__file__).with_name("opencode_plugin.js")
DIGEST_ON = "const DIGEST = true"
DIGEST_OFF = "const DIGEST = false"


# [entry] The Plugin Text, With The Always-On Digest Switched On Or Off
def build_opencode_plugin(*, digest: bool) -> str:
    text = PLUGIN_SOURCE.read_text(encoding="utf-8")
    return text if digest else text.replace(DIGEST_ON, DIGEST_OFF)
