# Antigravity Hook Shape Contract

This document defines the exact JSON configuration emitted by `topdown setup --agent antigravity` and the exact stdin/stdout contract handled by `topdown hook --harness antigravity`.

> **Verification status:**
> - **Live-verified (2026-12-20, Antigravity CLI):** stdin payloads for all five events (`SessionStart` x2, `PreInvocation` x10, `PreToolUse` x6, `PostToolUse` x3, `Stop` x2) were captured via temporary `tee -a` wrappers on `.agents/hooks.json`. Matcher-group entries (`PostToolUse`, `PreToolUse`) and flat handlers (`PreInvocation`, `Stop`, `SessionStart`) were both accepted and invoked; shell pipes worked; zero mismatches were found in any field read by `topdown/shell/antigravity.py`. Both `SessionStart`'s digest and `PreInvocation`'s drained `PostToolUse` findings were live-injected via `injectSteps`. Redacted fixtures live in `tests/unit/test_antigravity_hooks.py`.
> - **Verified from Topdown emitter and adapter:** `tests/unit/test_antigravity_hooks.py` asserts that the JSON block below equals `merge_hooks("antigravity", {}, uninstall=False)`.
> - **Not triggered in the live capture (unit-tested only):** `Stop` with `FINAL_REASONS`, `continuationActive: true`, or `decision: "continue"`; `PostToolUse` with non-empty `error` or exit code `2` storage failure; `PreToolUse` `force_ask` UI prompt confirmation; and `read_file` bypass.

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

### Live-Observed Fields Ignored by Topdown

Live Antigravity CLI captures send these additional fields beyond the columns above (all confirmed uniform across captured runs):

| Scope | Extra stdin keys and types | Notes |
| --- | --- | --- |
| All 5 events | `artifactDirectoryPath` (`str`), `hookEventName` (`str`), `lastUserInput` (`str`), `modelName` (`str`), `rootConversationId` (`str`), `transcriptPath` (`str`) | `lastUserInput` is `""` in subagents and the user prompt on parent turns. Subagents have their own `conversationId` and share the parent's `rootConversationId`; Topdown intentionally keys pending findings by `conversationId` so subagent queues stay isolated. |
| `PreInvocation` | `initialNumSteps` (`int`), `invocationNum` (`int`) | Present on every invocation. |
| `PreToolUse` | `stepIdx` (`int`) | `run_command` args also include `WaitMsBeforeAsync` (`int`) and `toolSummary` (`str`). `edit_file` sends `Path` with either `Target`/`Replacement` or an `Edits` list. |
| `PostToolUse` | `error` (`str`), `result` (`str`), `stepIdx` (`int`) | Only `error: ""` (success) was captured; Topdown checks the file on disk and does not read `error` or `result`. |
| `Stop` | `error` (`str`), `executionNum` (`int`), `fullyIdle` (`bool`) | Captured with `terminationReason: "NO_TOOL_CALL"`, `continuationActive: false`, `error: ""`, `executionNum: 0`, `fullyIdle: true`. |

### `Stop` Terminal Reasons

When `terminationReason` is one of the following values, `Stop` returns `{"decision": "stop"}` immediately without running checks:

- `ERROR`
- `MAX_FORCED_INVOCATIONS`
- `MAX_INVOCATIONS`
- `MAX_TOKEN_BUDGET_EXCEEDED`
- `USER_CANCELED`

When `continuationActive` is `true`, the shared stop check receives `stop_hook_active: true` so it lets the turn end instead of looping.

## Capturing Live Antigravity Stdin

To verify payload fields against a future Antigravity release, temporarily wrap the command in `.agents/hooks.json` to tee raw stdin before forwarding (using one `/tmp/ag-stdin-<event>.jsonl` file per event avoids mixing events that share keys):

```bash
tee -a /tmp/ag-stdin.jsonl | topdown hook --harness antigravity
```

Antigravity sends no trailing newline on stdin, so `tee -a` concatenates consecutive JSON objects back-to-back (`}{`); parse captured files with a streaming decoder such as `json.JSONDecoder().raw_decode`. Editing `.agents/hooks.json` mid-turn takes effect on newly started subagents and the next model invocation rather than remaining tool calls in the same turn. Compare each captured object against the tables above, update `topdown/shell/antigravity.py` and the fixtures in `tests/unit/test_antigravity_hooks.py` if Antigravity changed a field name, and remove the `tee` wrapper afterward.
