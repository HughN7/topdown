---
name: topdown-audit
description: Human-only backstop for a stretch of agent work. Re-checks every file changed since a commit with `topdown audit --since`, lists each move the agent made, then reviews the diff for judgment calls the Python checks cannot make. Only a person starts it, with /topdown-audit.
disable-model-invocation: true
---

# Topdown Audit (Human-Run)

A person runs this after an agent has worked for a while. An agent must never start it.

Plain words used below:
- **Waiver**: a comment that tells Topdown to skip one finding.
- **Trust point**: the commit a person last approved. Topdown checks new code against it.
- **Move**: something the agent did that a person should look at (for example, a waiver added).
- **Clean** means the audit found nothing it can check. It does not mean the code is safe.

## When to run

- After a stretch of agent work, such as one session.
- The person picks `<commit>`: the commit from just before the agent started. Use the commit they give you, `$ARGUMENTS`. If it is empty, stop and ask for one. Do not guess.

## Step 1: Run the audit

Run `topdown audit --since <commit> --json`. It re-checks every file changed since `<commit>` from scratch and ignores all caches, so an old pass cannot hide a problem. It exits `0` when clean and `2` when there is something to review or something it could not read.

If it exits `2` with a usage error (unknown commit, no commits, or a shallow clone missing that commit), report the message as written and stop. The person decides how to fix the clone.

Otherwise, go through each part of the JSON:

- **`blocks`**: code that breaks a rule and was not already broken at `<commit>`. Each has `path`, `line`, `rule` and `message`. Read that line. Either the code gets fixed, or the person decides it is acceptable. `preexisting_block_count` counts old problems; they are not listed one by one.
- **`moves`**: each has `kind`, `subject`, `evidence` (a commit, ref or file) and `detail`. Ask a question for each kind:
  - `waiver_added`, `waiver_moved`: why does this skip comment exist, and does it sit on the code it was written for?
  - `config_loosened`, `config_deleted`: did the person agree to a softer rule?
  - `loosened_to_pass`: one commit loosened the config or added a waiver, and a block its parent had is gone in that same commit. Did the loosening make the finding pass, or was the code really fixed? `evidence` is the commit (`working tree` for uncommitted changes). It judges the files each commit touched, every file when the config loosened, and only the newest 50 commits. Older `topdown.toml` loosenings are judged too, at most 50; the rest are named as not judged.
  - `trust_moved`, `trust_deleted`: did a person choose to move the trust point?
  - `ref_moved`: a remote or base branch moved by hand. Who did it, according to `git reflog`? Reflog reasons can be forged (`fetch`, `clone: from`), so treat the reason as a clue, not proof.
  - `topdown_dir_deleted`: why is the `.topdown/` folder gone?
  - `settings_changed`: read the diff of the harness settings, hook or plugin file. Is each change expected?
  - `env_recorded`: why was a `TOPDOWN_*` variable set?
  - `generated_added`: is the file really generated, or is the marker hiding hand-written code?
  - `worktree_unjudged`: another worktree changed. Audit that worktree too.
- **`not_covered`**: files no check looked at, with a reason (for example, git-ignored or no config). Read these by hand. Submodule contents and a repo below a non-git folder are never checked by Stop either.

## Step 2: Read the diff for judgment calls

Run `git diff <commit>` and read it, even when Step 1 was clean. Python does not check the items below, so answer each question for the code in front of you. Write one line per item: yes, no, or unsure, with `file:line`. Treat "unsure" as a point for the person to decide, not as a pass.

1. Rust getters that use `.replace`, `.take`, `fetch_add` or `bump(&x)`: does the caller see a state change? <!-- limit:interior-mutability -->
2. Trait default methods: does a call chain through them do real work the name does not show? <!-- limit:trait-default-chain -->
3. One-line accessors, alone or chained, that end in a network or other API call through another object: does the name hide that call? <!-- limit:accessor-chain -->
4. Swift `.task` or `.async` on any receiver: does the closure hide work? <!-- limit:any-receiver-task -->
5. Rust receivers whose name ends in `cx` or `window`: does the closure hide work? <!-- limit:cx-window-receiver -->
6. Two sibling callbacks, or three top-level helpers with the same signature: are they copies that should be one function? <!-- limit:callback-family -->
7. A committed `trust.toml` or cache entry: does it look hand-written rather than produced by the tool? <!-- limit:forged-trust-cache -->
8. A waiver that sits above new code it was not written for: should it be removed and the code judged on its own? <!-- limit:waiver-moved -->
9. Same-named methods in different classes: does a waiver or finding for one class's method also land on the other class's method? <!-- limit:same-named-methods -->
10. C or Zig functions that differ only by local variable names: are they duplicates? <!-- limit:renamed-local-duplicate -->
11. Standard-library protocol conformances (such as `Codable`, `Hashable` or `Sendable`): does the framework really require the shape they exempt, or was the conformance added to exempt it? <!-- limit:marker-protocol -->
12. Public methods on a type that implements a framework protocol: are they left out of the tier graph, and should they count? <!-- limit:framework-public-methods -->
13. A file renamed into a test path, or a "generated" marker added: is it really a test, or really generated? <!-- limit:test-or-generated-marker -->
14. A remote branch ref moved by hand, or the Topdown state file deleted: does the reflog or the moves list explain who did it? <!-- limit:remote-ref-state -->
15. A shallow clone where the trust commit is cut off: can the approved history be seen at all? <!-- limit:shallow-clone -->
16. Code marked as pure (no I/O by its tag or comment) that reads files, calls the network or runs a process: is the mark true? <!-- limit:io-layer-tag -->
17. A file split in two only to make call chains look shallower: would one file read better? <!-- limit:tier-depth-split -->
18. Is a `.run {}` or `Reduce {}` used outside TCA to reset nesting? <!-- limit:run-reduce-outside-tca -->
19. Were functions retagged to `[L0]` since the commit, or a whole call chain tagged `[L0]`, to clear tier-tag findings? If so, do those functions really belong in the entry or I/O layer, or was the tag added only to pass? <!-- limit:l0-retag -->
20. Does pure code read the ambient time zone, locale or an environment variable? The same input would then give different output on another machine.
21. Duplicated contracts: is the same shape, schema or validation written in two places that can drift apart?
22. Same output, different algorithm: do two functions compute the same result in different ways? Should one go?
23. Output path collision: can an input path and an output path be the same file, so the output overwrites the input?
24. Silent fallback: does a `catch`, a default value or an `or` quietly turn a failure into a guess?
25. Risk-based tests: for risky code, which techniques (example, property, fuzz, mutation, manual run) were actually run? Record each as executed or not executed. Topdown does not require them.
26. Git-ignored files: did the agent write git-ignored source files? Stop does not check them (it only prints a notice); `topdown check .` and this audit do.

## Step 3: Report in plain words

Write for a junior engineer: short sentences, and explain any term you use. Use three headings:

- **Fine**: what the audit and the checklist found no problem with.
- **Needs a human decision**: each item as `file:line`, what it is, and the question the person must answer.
- **Could not check**: unread files, `not_covered` entries, and anything the audit could not finish.

End with the audit's exit code and the counts of blocks and moves.

This run only reports. Do not edit any file.
