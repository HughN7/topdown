# Topdown Full-Repo Refactor Guide

Use this phased workflow to bring an existing repository to full Topdown compliance without big-bang rewrites or broken call chains (see [`core/base.md`](../core/base.md) and [`guides/refactor-preflight.md`](refactor-preflight.md)).

## Phase 0: Baseline Ratchet & Dependency Plan

1. **Snapshot preexisting debt:** Run `topdown --write-baseline .topdown-baseline.json <src>` to capture current violations in a line-shift-resilient multiset baseline, and gate all incremental edits with `topdown --baseline .topdown-baseline.json <src>` (or `--changed`).
2. **Generate the bottom-up queue:** Run `topdown --refactor-plan <src>` (or `--refactor-plan --json`, optionally with `--baseline .topdown-baseline.json`) to compute the intra-repo local-import DAG, Tarjan SCC `Cycles:`, leaf-first `[Phase N]` queue, `cc_hotspots`, `xray_summary`, `verification_surface`, and `Phase 3 Dead-Code Verify` commands.
3. **Discover repo checks:** Run `topdown init --dry-run --json` (or `topdown init`) to inspect `suggested_verify_commands` and seed `topdown.toml` (`exclude_dirs`, `[boundaries]`).

## Phase 1: Break Tarjan SCC Cycles & Refactor Pure Leaves

**The interface is the test surface:** lock tests on each module's public boundary before restructuring its pure internals, so refactors prove behavior without coupling to private helpers.

1. **Break `Cycles:` first:** Resolve every Tarjan SCC listed under `Cycles:` before climbing callers. Extract shared pure domain types or helpers into a lower-phase module, or lift orchestration into an `[entry]` caller, so local imports form an acyclic DAG.
2. **Work `[Phase 0]` leaves before callers:** Start at `[Phase 0]` files with zero local dependencies (`deps=[]`), prioritizing `pure` surface leaves and high `violations_count` / `cc_hotspots`.
3. **Run preflight on stateful or async boundaries:** Before editing modules with I/O imports, `await_lines`, or teardown paths, run `topdown --xray <path>` and walk through [`guides/refactor-preflight.md`](refactor-preflight.md) (5-item boundary inventory, 5 adversarial triggers, and `LLM-01` anti-trampoline check).
4. **Stabilize pure core:** Order functions in the project's `order` direction (callers above callees by default), replace untyped maps and `CANON-03/type-laundering` casts with explicit domain types, flatten nesting (`CANON-05`), remove `CANON-08/stale-waiver` overrides, and add zero-mock unit tests.

## Phase 2: Climb Bottom-Up (pure leaves to `[entry]`) & Tighten Boundaries

1. **Climb one phase at a time:** Advance from `[Phase 1]` upward to `[Phase N]` `[entry]` orchestrators and UI files. Keep `[entry]` shells thin by delegating business rules to tested pure leaves while keeping I/O adapters, cancellation, and teardown at `[entry]`.
2. **Commit per cohesive chain:** Verify each cleaned phase with `topdown --baseline .topdown-baseline.json --changed` and the repo's unit/build checks before starting the next phase.
3. **Enable opt-in `[boundaries]` incrementally:** As pure subtrees stabilize, add them to `pure_dirs` and add I/O entrypoints to `shell_dirs` in `topdown.toml`. Once every top-level source directory is classified, optionally set `exhaustive_dirs = true` so new unmapped directories are flagged (`CANON-02/unmapped-dir`).

## Phase 3: Burn Down Baseline, Prune Dead Code & Prove Matching Surface

1. **Retire the baseline ratchet:** Re-run `topdown --write-baseline` as phases clear (or delete `.topdown-baseline.json` once empty) until `topdown <src>` exits `0` with zero unwaived violations—including `LLM-06/dead-private`, `LLM-06/unlinked-todo`, `CANON-08/stale-waiver`, and `CANON-03/type-laundering`.
2. **Run discovered dead-code tools:** Execute every tool listed under `Phase 3 Dead-Code Verify` in `--refactor-plan` (such as `vulture .`, `npx knip` / `npm run knip`, `cargo clippy --all-targets`, `periphery scan`, or `golangci-lint run`) and prune unused exports, helpers, and dead branches.
3. **Prove on the matching surface:** Run `topdown --receipt <src>` and verify every touched surface against its **`Verification Surface`** requirement—zero-mock unit tests for `pure` modules, and unmocked executable runs (CLI, HTTP/filesystem round-trip, or rendered UI checks) for `executable-required` (`[entry]`, I/O, `shell_dirs`, or UI) modules.
