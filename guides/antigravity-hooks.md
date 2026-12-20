# Antigravity Hook Shape Contract

This document defines the exact JSON configuration emitted by `topdown setup --agent antigravity` and the exact stdin/stdout contract handled by `topdown hook --harness antigravity`.

> **Verification status:**
> - **Verified from Topdown emitter and adapter:** the emitted `hooks.json` structure ([`topdown/shell/harness_hooks.py`](../topdown/shell/harness_hooks.py)), stdin field parsing, stdout replies, and exit codes ([`topdown/shell/antigravity.py`](../topdown/shell/antigravity.py)). [`tests/unit/test_antigravity_hooks.py`](../tests/unit/test_antigravity_hooks.py) asserts that the JSON block below equals `merge_hooks("antigravity", {}, uninstall=False)`.
> - **Synthetic fixtures awaiting a live Antigravity runtime stdin capture:** the sample stdin payloads in [`tests/unit/test_antigravity_hooks.py`](../tests/unit/test_antigravity_hooks.py) are synthetic fixtures based on the fields `topdown/shell/antigravity.py` reads. No live Antigravity runtime stdin capture has been recorded yet.

## Inspecting the Emitted Config

Run setup in dry-run JSON mode to inspect the exact hook block without writing any files:

```bash
topdown setup --agent antigravity --dry-run --json
```

Topdown writes the block under the top-level `"topdown-guard"` key in `.agents/hooks.json` (`--scope local`) or `~/.gemini/config/hooks.json` (`--scope global`). Other top-level keys are preserved on install and uninstall.

Note the flag difference: `setup` takes `--agent antigravity`, while `hook` takes `--harness antigravity`.

## Exact Emitted `hooks.json` Block

Tool events (`PostToolUse`, `PreToolUse`) are **matcher groups** (`{ "matcher": ..., "hooks": [...] }`). Lifecycle events (`PreInvocation`, `Stop`, `SessionStart`) are **flat handler lists** (no `matcher` wrapper and no nested `hooks` array). Passing `--no-digest` omits `SessionStart`.

```json
{
  "topdown-guard": {
    "PostToolUse": [
      {
        "matcher": "edit_file|write_file|replace_file_content|multi_replace_file_content|write_to_file",
        "hooks": [
          {
            "type": "command",
            "command": "topdown hook --harness antigravity",
            "timeout": 15
          }
        ]
      }
    ],
    "PreToolUse": [
      {
        "matcher": "run_command|edit_file|write_file|replace_file_content|multi_replace_file_content|write_to_file",
        "hooks": [
          {
            "type": "command",
            "command": "topdown hook --harness antigravity --pre-tool",
            "timeout": 15
          }
        ]
      }
    ],
    "PreInvocation": [
      {
        "type": "command",
        "command": "topdown hook --harness antigravity --event pre-invocation",
        "timeout": 15
      }
    ],
    "Stop": [
      {
        "type": "command",
        "command": "topdown hook --harness antigravity --event stop",
        "timeout": 60
      }
    ],
    "SessionStart": [
      {
        "type": "command",
        "command": "topdown hook --harness antigravity --event session-start",
        "timeout": 15
      }
    ]
  }
}
```

## Event Stdin / Stdout / Exit-Code Contract

All five handlers share workspace and conversation resolution:

- `cwd` (optional string) and `workspacePaths` (optional list of strings) are combined and deduplicated (`cwd` first).
- `conversationId` is passed as the session ID and hashed (`sha256[:16]`) to name the per-conversation pending file `.topdown/antigravity-<hash>.jsonl`.
- Empty or non-JSON stdin is treated as `{}` (never crashes).

| Event | Command | Stdin JSON fields read | Exit code | Stdout JSON |
| --- | --- | --- | --- | --- |
| `PostToolUse` | `topdown hook --harness antigravity` | `toolCall.args` (first key in `Path`, `TargetFile`, `AbsolutePath`, `file_path`, `path`), `cwd`, `workspacePaths`, `conversationId` | `0` (clean, skip, or stored); `2` if findings could not be stored (writes error to stderr) | `{}` |
| `PreToolUse` | `topdown hook --harness antigravity --pre-tool` | `toolCall.name`, `toolCall.args.CommandLine`, `toolCall.args` path keys (ignored when `toolCall.name == "read_file"`), `cwd`, `workspacePaths` | `0` | `{"decision": "force_ask", "reason": "..."}` when guarded; `{"decision": "allow"}` otherwise |
| `PreInvocation` | `topdown hook --harness antigravity --event pre-invocation` | `cwd`, `workspacePaths`, `conversationId` | `0` | `{"injectSteps": [{"systemMessage": {"systemMessage": "..."}}]}` if pending findings exist (atomically drained once); `{}` otherwise |
| `Stop` | `topdown hook --harness antigravity --event stop` | `terminationReason`, `continuationActive`, `conversationId`, `cwd`, `workspacePaths` | `0` | `{"decision": "continue", "reason": "..."}` when any workspace reports exit `2`; `{"decision": "stop"}` otherwise |
| `SessionStart` | `topdown hook --harness antigravity --event session-start` | `cwd`, `workspacePaths` (uses first folder) | `0` | `{"injectSteps": [{"systemMessage": {"systemMessage": "..."}}]}` when governed by `topdown.toml` (or `--always`); `{}` otherwise |

### `Stop` Terminal Reasons

When `terminationReason` is one of the following values, `Stop` returns `{"decision": "stop"}` immediately without running checks:

- `ERROR`
- `MAX_FORCED_INVOCATIONS`
- `MAX_INVOCATIONS`
- `MAX_TOKEN_BUDGET_EXCEEDED`
- `USER_CANCELED`

When `continuationActive` is `true`, the shared stop check receives `stop_hook_active: true` so it lets the turn end instead of looping.

## Capturing Live Antigravity Stdin

To verify payload fields against a future Antigravity release, temporarily wrap the command in `.agents/hooks.json` to tee raw stdin before forwarding:

```bash
tee -a /tmp/ag-stdin.jsonl | topdown hook --harness antigravity
```

Compare each captured line against the table above, update `topdown/shell/antigravity.py` and the synthetic fixtures in `tests/unit/test_antigravity_hooks.py` if Antigravity changed a field name, and remove the `tee` wrapper afterward.
