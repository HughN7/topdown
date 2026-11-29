# Topdown evals

Status: placeholder. No runner and no spend in Wave 7 (spec §10.2).

## Purpose

Phase 4 is the proof step. The agent-outcome eval asks whether Topdown changes what
a coding agent delivers: fewer duplicates, smaller diffs, and tests that go green in
fewer turns, judged by metrics that do not depend on Topdown's own findings.

## Arms

- **A: no Topdown.** The agent works without Topdown instructions or hook.
- **B: instructions only.** The agent gets Topdown instructions and no hook.
- **C: instructions + hook.** The agent gets Topdown instructions and the hook.

## Seeds

- Bun + TypeScript CLI
- Svelte app
- Frozen monorepo snapshot
- Swift/SwiftUI and Rust/GPUI are added after Phase 5.

See `evals/seeds/README.md`.

## Metrics

Topdown-independent:

- tests pass
- duplicates
- diff size
- turns to green
- waiver/disable attempts

Blind pairwise taste: reviewers compare two runs without knowing the arm.

## Tiers

- **Smoke:** 12 runs.
- **Full:** 72 runs.

## Tasks

Task specs follow `evals/tasks/TEMPLATE.md`.
