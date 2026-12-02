# Topdown style digest
- Before adding a helper, run `topdown check --outline` and reuse what exists.
- Newspaper order: the entry point first, helpers below it (`order` in topdown.toml sets the direction).
- Tier tags `# [L0]..[L3]` are depth claims about the call graph, not proof of purity.
- Functions: target 60 code lines, 80 is the cap. Nesting: warn at 3, block at 4. Files: 400 target, 800 cap.
- Early returns and guard clauses; give every helper a name that says what it does.
- Pure core, I/O in the shell: keep logic that does no file, network or process work apart from the code that does.
- A `topdown-ignore(RULE, reason="...")` override needs a human-approved reason.
- After edits, run `topdown check <paths>` and fix what it reports.
- Full rules: `topdown rules <pack>` (`topdown rules --list` names the packs), or the topdown skill.
