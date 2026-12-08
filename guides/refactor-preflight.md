# Topdown Refactor Preflight & Matching-Surface Guide

Use this preflight before modifying stateful, async, or cross-boundary code (see [`core/base.md`](../core/base.md) and [`zones/`](../zones/)).

## 1. Pre-Edit Boundary Inventory

Map these five items before touching code:

1. **Readers:** All callers, subscribers, selectors, and exports that read the target state or function output.
2. **State Writers & Resource Owners:** Every site that mutates state, refs, stores, files, sockets, or handles, and which `[entry]` shell owns their lifecycle.
3. **Teardown Paths:** All `finally`, `defer`, `onDestroy`, `$effect` cleanups, `AbortController` hooks, and lock/stream releases.
4. **Async Suspension & Cancellation (`topdown --xray`):** Run `topdown --xray <path>` (or `--xray --json`) to inspect `is_async`, `await_lines`, `error_sites`, and `unknown_edges` / `module_unknown_edges` (timers, dynamic imports, framework lifecycle hooks, spawned tasks).
5. **Failure & Partial-Teardown Paths:** Behavior when step 1 succeeds and step 2 throws, times out, or rejects during cleanup.

## 2. Adversarial Lifecycle Triggers

Stress-test your design against these five failure modes:

1. **Stale async response:** An older request resolves after a newer request started or after component unmount.
2. **Double-trigger / re-entry while in flight:** A second call, submit, or event arrives before the first async run settles.
3. **Partial teardown failure:** Resource 1 rejects during cleanup before resource 2 closes, leaving handles or state half-torn.
4. **Cancel / unmount mid-flight:** The caller aborts or unmounts between `await` suspension points (`await_lines` in `--xray`).
5. **Retry / reconnect racing manual reset:** A scheduled retry or reconnect fires concurrently with an explicit user or operator reset.

## 3. Layer-Isolated Atomic Edits

1. **Pure core first:** Stabilize explicit domain types, state transitions, and business rules in pure functions; add zero-mock unit tests.
2. **Thin shell second (`[entry]`):** Wire I/O adapters, cancellation tokens, and teardown around the tested core.
3. **Commit per cohesive chain:** Land one cohesive module or call chain at a time. In legacy repositories, scope checks to your active work with `topdown --changed` (vs. `HEAD`) or `topdown --changed=<ref>` (e.g. `origin/main`).

## 4. Anti-Premature-Abstraction (`LLM-01`)

Never split a clear 15–30 line workflow into single-use 1-method wrapper classes, trampoline helpers, or factory indirection just to chase line counts. Prefer flat local code unless a deeper call transforms types, fans out across helpers, or crosses an I/O boundary.

## 5. Matching-Surface Verification

Match your verification proof to the execution surface you changed (surfaced in `topdown --receipt`'s **`Verification Surface`** row; use `topdown init` to discover repo verify commands):

- **Pure changes:** Verify with pure unit or property tests (no mocks needed).
- **`[entry]` orchestrators, I/O imports, `shell_dirs`, or UI files (`zones/frontend-ui.md`, `.svelte` / `.tsx` / `.jsx`):** Verify with an unmocked executable check (CLI run, HTTP/filesystem round-trip, or rendered UI interaction).
- **`INCONCLUSIVE` proof:** Compile-only checks (`"it compiles"`), static analysis alone, or tests that mock out the `[entry]` boundary you just changed do **not** prove `[entry]` or UI behavior.
