---
name: topdown-review
description: Use when reviewing PRs, auditing legacy codebases for Topdown compliance, checking load-calibrated complexity and dead code, or auditing implicit state machines and async/error boundaries.
---

# Topdown Architecture & Complexity Review

Execute this 5-step audit deterministically and cite concrete file/line evidence for every finding:

1. **Automated Structural & Boundary Check:**
   - Run `topdown --changed=<base> --json .` on PRs/branches (or `topdown <src> --json` for full audits) to collect `CANON-*`, `LLM-*`, and opt-in `CANON-02` boundary violations.
2. **Cross-Boundary X-Ray:**
   - Run `topdown --xray <target>` on touched modules to inspect `[io]` imports, `await_lines`, `error_sites`, and `unknown_edges` / `module_unknown_edges`.
3. **Load-Calibrated Complexity, Dead Code & Review-Loop Circuit Breaker:**
   - **Load calibration:** Check the repo `README`, deploy/package manifests, and callers for expected scale/concurrency; flag unmotivated caches, worker pools, generic plugin registries, or single-use `LLM-01` wrappers lacking evidence.
   - **Deletion Test (`LLM-01`):** For each new helper, wrapper, or class, ask whether deleting it and inlining its body at the call site changes nothing; if so, delete it. Exempt UI/DOM/ARIA components, semantic markup, and accessibility wrappers, which carry meaning beyond their body.
   - **LLM-06 dead-code prune:** Prune unused helpers, dead branches, commented-out code, and unlinked `TODO`/`FIXME` comments, and run `knip`/`vulture`/`clippy` if configured in the repo.
   - **Review-Loop Circuit Breaker:** Require every review finding to cite a concrete production failure trigger, and **escalate to a human** instead of piling on edits whenever a proposed fix exceeds the size of the reviewed diff or targets code introduced during a prior review-fix loop.
   - **Reversibility (no one-way doors):** Verify create/enable/install paths have clean teardown/undo paths.
4. **Implicit State Machine Audit:**
   - Scan for parallel lifecycle booleans (`isLoading` + `isError`), phase-dependent nullables, and scattered state mutations across `L0`/UI handlers; propose explicit discriminated unions / sum-type enums with pure `L1–L2` transitions.
5. **Matching-Surface Proof Audit:**
   - Run `topdown --receipt <target>` and inspect the **`Verification Surface`** row alongside repo verify commands (`topdown init --dry-run --json` -> `suggested_verify_commands`).
   - Mark missing unmocked `L0`/UI execution as **INCONCLUSIVE / FAIL** — compile-only checks or mocked `L0` boundaries do not prove `L0` or UI behavior.
