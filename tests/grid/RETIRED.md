# Retired and merged tests (Wave 9 Item 2, lane retire)

One line per test removed or folded into another: `old test -> covering grid cell or merged test`.
Grid cell names read `remote__trust__state__head__config__env`. The grid's oracle is weak (Stop
exits 2 or names why; the edit hook is never silent), so a test is deleted outright only where a
cell has the same setup and the test asserted no more than that, or a stronger test already
covers it.

## Deleted: covered by a grid cell

- unit/test_stop_enforcement.py::test_commit_does_not_launder -> grid `none__valid_older__present__ahead__same__none`
- unit/test_stop_enforcement.py::test_unpushed_commit_is_new -> grid `origin_shared__missing__present__ahead__same__none`
- unit/test_stop_enforcement.py::test_deleted_config_without_trust_blocks -> grid `none__missing__present__same__deleted__none`

## Deleted: covered by `test_trust_deleted.SetupHealthTableTests.test_every_setup` (exact problem lines)

- test_trust_deleted::test_deleted_trust_dir_blocks_stop -> table cell (none, backup_only, before, config)
- test_trust_deleted::test_deleted_trust_and_config_still_block -> table cell (none, backup_only, before, no config)
- test_trust_deleted::test_no_trust_and_no_remote_blocks -> table cell (none, none, before, config)
- test_trust_deleted::test_remote_with_unrelated_history_and_no_trust_blocks -> table cell (origin_unrelated, none, before, config)
- test_trust_deleted::test_several_remotes_without_origin_are_no_remote -> table cell (two_other, none, before, config)
- test_trust_deleted::test_file_without_any_backup_never_says_mismatch -> table cell (none, file_only, before, config)
- test_trust_deleted::test_head_head_is_said_once -> test_stop_report::test_unrecorded_stop_names_a_non_default_setup (same `head:HEAD:HEAD` line)

## Merged into a table-driven test (subTest or sequential steps, assertions kept)

- test_hook_config: test_defaults, test_touched -> test_parse_accepts_defaults_and_overrides
- test_hook_config: test_bad_block_on, test_bad_budget, test_bad_log, test_table_must_be_a_table -> test_invalid_values_report_the_exact_error
- test_hook_config: test_load_config_reads_hook_table, test_load_config_rejects_bad_hook_table -> test_load_config_reads_and_rejects_the_hook_table
- test_hook_diff: test_new_block_blocks, test_touched_blocks_legacy_in_edited_unit, test_touched_ignores_legacy_in_other_unit, test_new_mode_ignores_legacy_in_edited_unit, test_touched_deletion_only_blocks_containing_unit -> test_edit_of_a_committed_file_is_judged_against_its_head
- test_hook_diff: test_untracked_everything_new, test_not_git_notice -> test_without_a_base_everything_is_new
- test_hook_diff: test_grammar_failure_loud, test_unreadable_config_is_loud -> test_unreadable_config_or_grammar_is_loud
- test_hook_diff: test_hook_blocks_fragmenting_split, test_hook_blocks_split_from_method, test_hook_fragment_without_split_stays_warn -> test_hook_blocks_a_fragmenting_split_and_leaves_a_plain_fragment_warn
- test_base_config: test_missing_target_dir_does_not_fall_to_same -> test_from_ref
- test_base_config: test_new_nested_config_is_held_to_the_parent_level -> test_nested_absent_uses_parent
- test_base_config: test_trust_copy_unchanged_equals_disk -> test_trust_copy_is_the_floor_after_change
- test_base_config: test_invalid_base_is_absent -> test_no_trust_uses_defaults
- test_hook_basis: test_loosened_level_is_tightened, test_tightened_level_applies, test_override_off_is_tightened, test_base_override_block_survives_its_removal -> test_a_level_the_disk_loosens_is_judged_at_the_stricter_base_level
- test_hook_basis: test_tampered_root_trust_means_no_base, test_hash_mismatch_means_no_base -> test_a_tampered_trust_record_means_no_base (the hash-mismatch killer is kept as its subTest `hash_mismatch`)
- test_hook_review_fixes: test_syntax_error_in_untracked_file_is_a_notice -> test_syntax_error_introduced_by_edit_is_a_notice_not_a_block
- test_hook_escapes: test_grown_arity_after_commit -> test_a_commit_does_not_launder_a_new_finding (with test_commit_does_not_launder)
- test_hook_escapes: test_unpushed_commit_is_new, test_pushed_commit_is_preexisting -> test_an_unpushed_commit_is_new_and_a_pushed_one_is_preexisting
- test_hook_escapes: test_git_call_budget_nested_config, test_git_call_budget -> test_git_call_budget_with_a_remote_and_a_nested_config
- test_pre_tool_guard: test_every_entry_has_examples_and_vice_versa, test_each_entry_asks, test_negatives_do_not_ask -> test_the_guarded_table_matches_its_examples
- test_pre_tool_guard: test_push_reason -> test_asks_with_a_plain_reason
- test_pre_tool_guard: test_quiet_for_other_commands, test_governed_from_a_subdirectory, test_trust_directory_alone_governs, test_ungoverned_repo_and_outside_are_quiet, test_uninstall_asks_even_when_ungoverned, test_cd_and_dash_c_targets_pick_the_repo -> test_a_governed_repo_asks_and_an_ungoverned_one_stays_quiet
- test_pre_tool_guard: test_install_keeps_other_pre_tool_hooks, test_upgrade_replaces_the_old_bash_only_entry -> test_install_adds_shell_and_edit_entries_idempotently
- test_pre_tool_guard: test_quiet_when_claude_code_is_not_in_use, test_warns_when_claude_is_used_but_the_hook_is_missing, test_ok_from_user_or_project_settings_found_from_a_subdirectory, test_settings_local_counts -> test_status_follows_where_the_hook_is_installed
- test_stop_budget: test_warm_stop_rejudges_only_changed_files, test_warm_stop_gives_the_same_findings, test_finding_order_is_the_same_cold_and_warm -> test_a_warm_stop_rejudges_only_changed_files_and_keeps_the_findings
- test_stop_budget: test_a_config_change_misses_the_cache, test_corrupt_cache_is_a_miss_not_a_failure, test_tampered_entry_shape_is_a_miss, test_a_different_base_commit_misses_the_cache, test_new_grammar_facts_miss_the_cache -> test_a_stale_or_damaged_cache_is_a_miss_not_a_failure
- test_stop_check: test_stop_active_exits_zero -> test_stop_blocks_once_then_re_entry_lets_the_agent_finish
- test_stop_check: test_stop_ignores_preexisting_findings, test_stop_clean_tree_exits_zero -> test_stop_passes_a_clean_tree_and_ignores_preexisting_findings
- test_stop_check: test_stop_duplicate_of_changed_file_against_unchanged_one -> test_stop_warn_only_exits_zero (same duplicate-function message, names swapped)
- test_stop_check: test_uninstall_drops_empty_hooks -> test_uninstall_removes_only_topdown_stop
- test_stop_enforcement: test_budget_ms_one_does_not_loosen -> test_overrides_off
- test_stop_report: test_first_stop_has_no_moves, test_base_moved, test_base_moved_cuts_full_shas, test_trust_moved, test_trust_deleted, test_env_names_only -> test_bypass_lines_name_each_move
- test_stop_report: test_deleted_state_after_remote_removal_names_the_base, test_deleted_state_after_trust_repoint_names_the_trust, test_deleted_state_after_remote_move_still_names_the_base -> test_a_deleted_state_file_still_names_the_base
- test_trust_deleted: test_locked_configs_is_not_an_override -> test_only_listed_variables_are_overrides
- test_trust_point: test_hash_ignores_entry_order, test_hash_changes_with_text -> test_hash_ignores_crlf_and_order_but_not_text
- test_trust_point: test_parse_rejects_missing_key, test_parse_rejects_non_string_config -> test_parse_rejects_malformed_records
