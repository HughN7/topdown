---
name: topdown
description: Enforce Topdown's newspaper layout, pure-core/I/O-shell separation, explicit boundary types, and load-calibrated Pre-Code Gate when planning, writing, or refactoring multi-function code in a Topdown repository.
---

# Topdown Architecture & Coding Workflow

Use progressive disclosure: load only the rule packs matching the files you are touching (`./references/` is bundled beside this skill, or print packs via `topdown rules <pack>`).

1. **Pre-Code Gate ([core/base.md](./references/core/base.md)):**
   - Question whether new code or abstractions can be skipped or deleted.
   - Reuse existing `L1–L3` helpers and stdlib/existing deps first; when changing behavior, make the smallest complete change across all callers and entry points.
   - Keep code flat and load-calibrated — require concrete repo or prompt evidence of load/scale before adding caches, worker pools, or plugin layers.
2. **Load Applicable Packs:**
   - Core invariants: [`./references/core/base.md`](./references/core/base.md)
   - Language pack: `./references/languages/<lang>.md` (`python`, `typescript`, `rust`, `swift`)
   - Zone override (only if matching): `./references/zones/<zone>.md` (`frontend-ui`, `svelte-state`, `systems-hotpath`, `security-critical`, `prototype`)
   - Or inspect from CLI: `topdown rules --list` and `topdown rules <pack> ...`.
3. **Inspect Module Layout Before Adding Helpers:**
   - Run `topdown --outline <path>` to inspect existing `[L0]..[L3]` functions and avoid `LLM-08` duplicate leaves or out-of-order helpers.
4. **Async, Stateful, or Teardown-Sensitive Changes:**
   - Run `topdown --xray <path>` to inspect `[io]` imports, `await_lines`, `error_sites`, and `unknown_edges`.
   - Walk through [`./references/guides/refactor-preflight.md`](./references/guides/refactor-preflight.md) (5-item boundary inventory, 5 adversarial triggers, layer-isolated `L1–L3` then `L0` edits).
5. **Verify on the Matching Surface:**
   - Run `topdown --changed <path>` (legacy repos) or `topdown <path>` on touched scopes.
   - Run `topdown --receipt <path>` and match your proof to the **`Verification Surface`** row: pure unit tests for `L1–L3`; unmocked executable runs for `L0`/I/O or UI files (never claim compile-only checks or mocked `L0` tests prove `L0` or UI behavior).
