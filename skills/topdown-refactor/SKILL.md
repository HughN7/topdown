---
name: topdown-refactor
description: Use when refactoring an existing repository to full Topdown compliance, resolving import cycles, burning down a preexisting baseline ratchet, or running a bottom-up leaf-first cleanup.
---

# Topdown Full-Repo Refactor Workflow

Load the authoritative guide packs on demand via CLI before starting (this skill does not bundle `./references/`):
- `topdown rules full-refactor`
- `topdown rules refactor-preflight`
- `topdown rules <language> [<zone>]` (only for the languages and zones you are touching)

Execute this 4-phase leaf-first refactor workflow deterministically:

1. **Phase 0 — Baseline Ratchet & Dependency Plan:**
   - Capture preexisting violations with `topdown --write-baseline .topdown-baseline.json <src>` and gate edits with `topdown --baseline .topdown-baseline.json <src>` (or `--changed`).
   - Run `topdown --refactor-plan <src>` (or `--refactor-plan --json`) to inspect `Cycles:`, `[Phase N]` leaf-first ordering, `cc_hotspots`, `xray_summary`, `verification_surface`, and `Phase 3 Dead-Code Verify` commands.
   - Run `topdown init --dry-run --json` to discover `suggested_verify_commands` and configure `topdown.toml` (`exclude_dirs`, `[boundaries]`).
2. **Phase 1 — Break Tarjan SCC Cycles & Clean `[Phase 0]` Leaves:**
   - Break every `Cycles:` SCC first by extracting shared pure types/helpers downward or lifting coordination into an `[entry]` caller.
   - Refactor `[Phase 0]` leaf modules before callers. Run `topdown --outline <path>` before adding helpers, and run `topdown --xray <path>` + `topdown rules refactor-preflight` before editing stateful, async, or teardown-sensitive code.
   - **Deletion Test (`LLM-01`):** For each new helper, wrapper, or class, ask whether deleting it and inlining its body at the call site changes nothing; if so, delete it. Exempt UI/DOM/ARIA components, semantic markup, and accessibility wrappers, which carry meaning beyond their body.
   - Establish a consistent call order (`order` in `topdown.toml`), explicit boundary types (`CANON-03`), flat control flow (`CANON-05`), and zero-mock unit tests.
3. **Phase 2 — Climb Bottom-Up (pure leaves to `[entry]`) & Tighten Boundaries:**
   - Advance phase-by-phase up to `[entry]` shells and UI modules, keeping I/O orchestration, cancellation, and teardown thin at `[entry]`.
   - Incrementally add stabilized directories to `pure_dirs` and `shell_dirs` in `topdown.toml`, optionally enabling `exhaustive_dirs = true` once all source roots are mapped.
4. **Phase 3 — Burn Down Baseline, Prune Dead Code & Prove Matching Surface:**
   - Burn `.topdown-baseline.json` down to zero until `topdown <src>` exits `0` with no unwaived `CANON-*`, `LLM-06/dead-private`, `LLM-06/unlinked-todo`, `CANON-08/stale-waiver`, or `CANON-03/type-laundering` findings.
   - Run every tool listed under `Phase 3 Dead-Code Verify` (`vulture`, `knip`, `cargo clippy --all-targets`, `periphery scan`, `golangci-lint run`) and remove confirmed dead code.
   - Run `topdown --receipt <src>` and match proof to each **`Verification Surface`** row: pure unit tests for pure code; unmocked executable runs for `[entry]`, I/O, `shell_dirs` or UI files.
