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
  - `trust_moved`, `trust_deleted`: did a person choose to move the trust point?
  - `ref_moved`: a remote or base branch moved by hand. Who did it, according to `git reflog`?
  - `topdown_dir_deleted`: why is the `.topdown/` folder gone?
  - `settings_changed`: read the Claude settings diff. Is each change expected?
  - `env_recorded`: why was a `TOPDOWN_*` variable set?
  - `generated_added`: is the file really generated, or is the marker hiding hand-written code?
  - `worktree_unjudged`: another worktree changed. Audit that worktree too.
- **`not_covered`**: files no check looked at, with a reason (for example, git-ignored or no config). Read these by hand. Submodule contents and a repo below a non-git folder are never checked by Stop either.

## Step 2: Read the diff for judgment calls

Run `git diff <commit>` and read it, even when Step 1 was clean. Python does not check the items below, so answer each question for the code in front of you. Write one line per item: yes, no, or unsure, with `file:line`. Treat "unsure" as a point for the person to decide, not as a pass.

1. Rust getters that use `.replace`, `.take` or `fetch_add`: does the caller see a state change?
2. Trait default methods: does a call chain through them do real work the name does not show?
3. One-line accessors that end in a network call: does the name hide that call?
4. Swift `.task` or `.async` on any receiver, or a Rust receiver named `cx` or `window`: does it hide work?
5. Two sibling callbacks, or three top-level helpers with the same signature: are they copies that should be one function?
6. A committed `trust.toml` or cache entry: does it look hand-written rather than produced by the tool?
7. A waiver that sits above new code it was not written for: should it be removed and the code judged on its own?
8. C or Zig functions that differ only by local variable names: are they duplicates?
9. Public methods on a type that implements a framework protocol: are they left out of the tier graph, and should they count?
10. A file renamed into a test path, or a "generated" marker added: is it really a test, or really generated?
11. A shallow clone where the trust commit is cut off: can the approved history be seen at all?
12. Code tagged `[L1]` to `[L3]` (the no-I/O tiers) that reads files, calls the network or runs a process: is the tag true?
13. A file split in two only to make call chains look shallower: would one file read better?
14. Is a `.run {}` or `Reduce {}` used outside TCA to reset nesting?

## Step 3: Report in plain words

Write for a junior engineer: short sentences, and explain any term you use. Use three headings:

- **Fine**: what the audit and the checklist found no problem with.
- **Needs a human decision**: each item as `file:line`, what it is, and the question the person must answer.
- **Could not check**: unread files, `not_covered` entries, and anything the audit could not finish.

End with the audit's exit code and the counts of blocks and moves.

This run only reports. Do not edit any file.
