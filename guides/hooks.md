# Topdown Hooks Guide

Use this when you want Topdown to check every edit and every finished turn of your coding agent.

## Wire a harness

`topdown setup` wires `topdown hook` and the bundled skills into Antigravity, Claude Code, Cursor or OpenCode, locally or globally. Or add `"command": "topdown hook"` directly to your harness hook config:

```json
{
  "hooks": {
    "PostToolUse": [
      {
        "matcher": "Edit|Write|MultiEdit",
        "hooks": [{ "type": "command", "command": "topdown hook" }]
      }
    ]
  }
}
```

- **Antigravity:** `topdown setup --agent antigravity` wires five hooks in `.agents/hooks.json` (`~/.gemini/config/hooks.json` with `--scope global`) through `topdown hook --harness antigravity`. Edit findings reach the agent before its next model call. The end-of-turn check sends findings back once and never restarts a cancelled turn. Guarded commands always ask the human.
- **OpenCode (version 2):** `topdown setup --agent opencode` writes one plugin (`.opencode/plugins/topdown.js`, or `~/.config/opencode/plugins/` with `--scope global`; use one scope, not both) plus the skills. Edit findings are added to the tool result. The end-of-turn check sends findings back once, then lets the turn end. Guarded commands (`topdown trust`, pushes, hook edits) ask the human. Restart OpenCode after setup. OpenCode 1 is not supported.
- **Claude Code:** `topdown setup --agent claude` also adds a `SessionStart` hook that runs `topdown hook --event session-start`. Each session in a repository with a `topdown.toml` opens with the short style digest, and other repositories stay silent. Skip it with `--no-digest`. `topdown doctor` warns when a hook entry is missing or doubled.

## The edit hook

- The hook is differential: it compares each edited file with its `HEAD` version and judges only what the edit introduced.
- Pre-existing findings are counted and never block.
- `[hook] block_on` in `topdown.toml`: `"new"` (default) blocks only findings new since `HEAD`, `"touched"` blocks any block-level finding in a function you touched, `"all"` blocks every finding in the file.
- `[hook] budget_ms` (default 1500) bounds the check.
- The hook prints a "partial check" / "could not fully check" notice, never a false clean pass, when the budget runs out, the `HEAD` version cannot be read, or a parse error leaves the file partly checked.
- A parse error never blocks the edit hook or the stop hook, because it may be a grammar gap. Rules still run on the partial tree, block findings from the parsed part still block, and the event log records `partial`. `topdown check` keeps exit 2.
- In a `.svelte` file, a markup-only syntax error keeps the `<script>` rules running and is reported as `syntax error in svelte markup` (a partial scope). An error inside `<script>` fails that file's parse.
- By default, `topdown hook` checks ancestor directories for `topdown.toml`, so global hooks stay silent in repositories without Topdown. `topdown hook --always` enforces everywhere.
- It exits `2` with refactor guidance on blocks (`warn` is advisory, exit `0`) and adds a capped `--outline` on `CANON-01` or `LLM-08` failures.

## The end-of-turn (Stop) hook

`topdown setup --agent claude` registers a Claude Code `Stop` hook running `topdown hook --event stop`. It checks files changed since its base for new findings, including cross-file `duplicate-function`.

- The base is the merge-base with the remote default branch, else the trust point.
- If there is neither and Topdown was set up here before, Stop reports the setup as unhealthy and counts every file as new. A repo that never used Topdown is compared with `HEAD`.
- It never uses the turn start.
- Findings identical to the session's last blocked Stop print as `path:line [RULE]` lines without hints, plus `same N findings as the last blocked Stop`. The exit code is unchanged.
- Git-ignored source files are not checked. Stop prints `N git-ignored source files were not checked` and never blocks. `topdown check .` and `topdown audit` do check them.
- If the stop hook crashes it fails closed once (exit 2, "Topdown itself failed"), then lets the session end on the retry (`stop_hook_active`). The crash is logged as `stop_crash` and `topdown doctor` shows it.

## Lock the config files (a speed bump)

`TOPDOWN_LOCK_CONFIGS=1` (off by default) guards `topdown.toml`, `AGENTS.md`, `core/`, `languages/`, `zones/`, `CLAUDE.md` and `.cursor/rules/topdown.mdc`. It also makes `topdown config enable|disable|set|reset` exit `2`.

- It covers the edit tools and `topdown config` only.
- Harness hook files (`.claude/settings.json`, `.cursor/hooks.json`, `.agents/hooks.json`) and direct shell edits are not protected.
- `.github/workflows/topdown-escape-hatch.yml` is the real gate for rule overrides in PRs, via `topdown-override-approved`.

## Event log and field reports

- The hook appends to a git-ignored `.topdown/events.jsonl`.
- `topdown triage --sample 20` samples findings for `tp`/`fp`/`meh` verdicts.
- `topdown report` summarizes block rate, hook timing and false-positive rates.
