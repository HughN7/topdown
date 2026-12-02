"""Audit move classifiers: each kind fires on its change and not on the twin that is not one."""

import unittest

from topdown.core.audit.models import Move, NotCovered, RefMove, WaiverSighting
from topdown.core.audit.moves import (
    FORBID_LOST,
    LEVEL_LOOSENED,
    TIER_TAGS_LOOSENED,
    UNLOGGED_GAP,
    UNLOGGED_HEAD,
    UNLOGGED_MORE,
    UnloggedKind,
    config_moves,
    generated_moves,
    ref_moves,
    settings_moves,
    trust_moves,
    unlogged_ref_gap,
    waiver_moves,
)
from topdown.core.config import load_config_from_toml
from topdown.core.trust_point import TrustRecord, render_trust

KEY = "topdown-ignore(LLM-06)"
DEAD_BLOCK = '[rules]\n"LLM-06/dead-param" = "block"\n'
DEAD_WARN = '[rules]\n"LLM-06/dead-param" = "warn"\n'
OVERRIDE_OFF = '[[overrides]]\npaths = ["tests/**"]\nrules = { "LLM-06/dead-param" = "off" }\n'
OVERRIDE_BLOCK = '[[overrides]]\npaths = ["tests/**"]\nrules = { "LLM-06/dead-param" = "block" }\n'
TRUST_A = render_trust(TrustRecord("a" * 40, "h" * 64, (("topdown.toml", "x"),)))
TRUST_B = render_trust(TrustRecord("b" * 40, "h" * 64, (("topdown.toml", "x"),)))


def _config(text: str):
    config, error = load_config_from_toml(text, "")
    assert error is None, error
    return config


def _gap_text(count: int, noun: str, why: str, listed: str) -> str:
    head = UNLOGGED_HEAD.format(count=count, noun=noun, plural="" if count == 1 else "s")
    return UNLOGGED_GAP.format(head=head, why=why, listed=listed)


def _kinds(moves: list[Move]) -> list[str]:
    return [move.kind for move in moves]


class WaiverMovesTests(unittest.TestCase):
    def test_new_waiver_key_on_a_path_is_added_with_its_line(self) -> None:
        moves = waiver_moves([], [WaiverSighting("a.py", 3, KEY, "f")])
        self.assertEqual(_kinds(moves), ["waiver_added"])
        self.assertEqual(moves[0].evidence, "a.py:3")

    def test_same_waiver_on_the_same_symbol_after_a_line_shift_is_not_a_move(self) -> None:
        before = [WaiverSighting("a.py", 3, KEY, "f")]
        after = [WaiverSighting("a.py", 9, KEY, "f")]
        self.assertEqual(waiver_moves(before, after), [])

    def test_same_waiver_key_on_a_different_symbol_is_moved(self) -> None:
        before = [WaiverSighting("a.py", 3, KEY, "f")]
        after = [WaiverSighting("a.py", 3, KEY, "g")]
        moves = waiver_moves(before, after)
        self.assertEqual(_kinds(moves), ["waiver_moved"])
        self.assertEqual(moves[0].evidence, "a.py:3")
        self.assertIn("f", moves[0].detail)
        self.assertIn("g", moves[0].detail)

    def test_a_removed_waiver_is_not_a_move(self) -> None:
        before = [WaiverSighting("a.py", 3, KEY, "f")]
        self.assertEqual(waiver_moves(before, []), [])

    def test_a_second_copy_of_an_existing_key_is_added_once(self) -> None:
        before = [WaiverSighting("a.py", 3, KEY, "f")]
        after = [WaiverSighting("a.py", 3, KEY, "f"), WaiverSighting("a.py", 8, KEY, "f")]
        moves = waiver_moves(before, after)
        self.assertEqual(_kinds(moves), ["waiver_added"])
        self.assertEqual(moves[0].evidence, "a.py:8")


class ConfigMovesTests(unittest.TestCase):
    def test_deleted_config_fires_when_it_existed_before(self) -> None:
        moves = config_moves(_config(DEAD_BLOCK), None, DEAD_BLOCK, None)
        self.assertEqual(_kinds(moves), ["config_deleted"])

    def test_no_config_before_or_after_is_not_a_move(self) -> None:
        self.assertEqual(config_moves(None, None, None, None), [])

    def test_a_rule_level_lowered_fires_with_old_and_new_level(self) -> None:
        moves = config_moves(_config(DEAD_BLOCK), _config(DEAD_WARN), DEAD_BLOCK, DEAD_WARN)
        self.assertEqual(_kinds(moves), ["config_loosened"])
        self.assertEqual(moves[0].subject, "LLM-06/dead-param")
        self.assertIn(
            LEVEL_LOOSENED.format(key="LLM-06/dead-param", old="block", new="warn"),
            moves[0].detail,
        )

    def test_a_rule_level_raised_is_not_a_move(self) -> None:
        moves = config_moves(_config(DEAD_WARN), _config(DEAD_BLOCK), DEAD_WARN, DEAD_BLOCK)
        self.assertEqual(moves, [])

    def test_an_unchanged_config_is_not_a_move(self) -> None:
        moves = config_moves(_config(DEAD_BLOCK), _config(DEAD_BLOCK), DEAD_BLOCK, DEAD_BLOCK)
        self.assertEqual(moves, [])

    def test_a_relaxed_complexity_threshold_fires(self) -> None:
        before = _config("[thresholds]\nmax_complexity = 15\n")
        after = _config("[thresholds]\nmax_complexity = 20\n")
        moves = config_moves(before, after, None, None)
        self.assertEqual(_kinds(moves), ["config_loosened"])
        self.assertIn("max_complexity: 15 -> 20", moves[0].detail)

    def test_a_tightened_complexity_threshold_is_not_a_move(self) -> None:
        before = _config("[thresholds]\nmax_complexity = 15\n")
        after = _config("[thresholds]\nmax_complexity = 10\n")
        self.assertEqual(config_moves(before, after, None, None), [])

    def test_a_relaxed_default_band_fires_once_not_once_per_inheriting_language(self) -> None:
        before = _config("[thresholds]\nmax_function_lines = 80\n")
        after = _config("[thresholds]\nmax_function_lines = 120\n")
        moves = config_moves(before, after, None, None)
        self.assertEqual(_kinds(moves), ["config_loosened"])
        self.assertEqual(moves[0].subject, "function_lines/*")

    def test_a_tightened_band_is_not_a_move(self) -> None:
        before = _config("[thresholds]\nmax_function_lines = 80\n")
        after = _config("[thresholds]\nmax_function_lines = 60\n")
        self.assertEqual(config_moves(before, after, None, None), [])

    def test_tier_tags_turned_off_fires(self) -> None:
        before = _config("[thresholds]\nrequire_tier_tags = true\n")
        after = _config("[thresholds]\nrequire_tier_tags = false\n")
        moves = config_moves(before, after, None, None)
        self.assertEqual(_kinds(moves), ["config_loosened"])
        self.assertIn(TIER_TAGS_LOOSENED, moves[0].detail)

    def test_tier_tags_turned_on_is_not_a_move(self) -> None:
        before = _config("[thresholds]\nrequire_tier_tags = false\n")
        after = _config("[thresholds]\nrequire_tier_tags = true\n")
        self.assertEqual(config_moves(before, after, None, None), [])

    def test_a_new_exclude_dir_fires(self) -> None:
        moves = config_moves(_config(""), _config('exclude_dirs = ["vendor"]\n'), None, None)
        self.assertEqual(_kinds(moves), ["config_loosened"])
        self.assertIn("vendor", moves[0].detail)

    def test_a_removed_exclude_dir_is_not_a_move(self) -> None:
        before = _config('exclude_dirs = ["vendor"]\n')
        self.assertEqual(config_moves(before, _config(""), None, None), [])

    def test_a_lowered_hook_budget_fires(self) -> None:
        moves = config_moves(_config(""), _config("[hook]\nbudget_ms = 500\n"), None, None)
        self.assertEqual(_kinds(moves), ["config_loosened"])
        self.assertIn("budget_ms: 1500 -> 500", moves[0].detail)

    def test_a_raised_hook_budget_is_not_a_move(self) -> None:
        moves = config_moves(_config(""), _config("[hook]\nbudget_ms = 3000\n"), None, None)
        self.assertEqual(moves, [])

    def test_no_config_at_since_is_judged_against_the_built_in_defaults(self) -> None:
        moves = config_moves(None, _config("[hook]\nbudget_ms = 500\n"), None, None)
        self.assertEqual(_kinds(moves), ["config_loosened"])

    def test_no_config_at_since_and_a_stricter_one_now_is_not_a_move(self) -> None:
        moves = config_moves(None, _config("[hook]\nbudget_ms = 3000\n"), None, None)
        self.assertEqual(moves, [])

    def test_a_lowered_hook_block_on_fires(self) -> None:
        before = _config('[hook]\nblock_on = "all"\n')
        after = _config('[hook]\nblock_on = "new"\n')
        moves = config_moves(before, after, None, None)
        self.assertEqual(_kinds(moves), ["config_loosened"])
        self.assertIn("block_on: all -> new", moves[0].detail)

    def test_a_hook_log_switched_off_fires(self) -> None:
        moves = config_moves(_config(""), _config("[hook]\nlog = false\n"), None, None)
        self.assertEqual(_kinds(moves), ["config_loosened"])
        self.assertIn("hook.log: true -> false", moves[0].detail)

    def test_no_config_at_since_and_log_off_now_fires(self) -> None:
        moves = config_moves(None, _config("[hook]\nlog = false\n"), None, None)
        self.assertEqual(_kinds(moves), ["config_loosened"])

    def test_a_hook_log_switched_on_is_not_a_move(self) -> None:
        moves = config_moves(_config("[hook]\nlog = false\n"), _config(""), None, None)
        self.assertEqual(moves, [])

    def test_a_removed_pure_dir_fires(self) -> None:
        before = _config('[boundaries]\npure_dirs = ["core", "lib"]\n')
        after = _config('[boundaries]\npure_dirs = ["core"]\n')
        moves = config_moves(before, after, None, None)
        self.assertEqual(_kinds(moves), ["config_loosened"])
        self.assertIn("pure_dirs lost lib", moves[0].detail)

    def test_removed_shell_dirs_and_extra_io_imports_fire(self) -> None:
        before = _config(
            '[boundaries]\npure_dirs = ["core"]\nshell_dirs = ["sh"]\n'
            'extra_io_imports = ["requests"]\n'
        )
        after = _config('[boundaries]\npure_dirs = ["core"]\n')
        moves = config_moves(before, after, None, None)
        self.assertEqual(_kinds(moves), ["config_loosened", "config_loosened"])

    def test_default_io_imports_and_exhaustive_dirs_switched_off_fire(self) -> None:
        before = _config('[boundaries]\npure_dirs = ["core"]\n')
        after = _config(
            '[boundaries]\npure_dirs = ["core"]\n'
            "use_default_io_imports = false\nexhaustive_dirs = false\n"
        )
        moves = config_moves(before, after, None, None)
        self.assertEqual(_kinds(moves), ["config_loosened", "config_loosened"])

    def test_added_boundary_entries_are_not_moves(self) -> None:
        before = _config('[boundaries]\npure_dirs = ["core"]\n')
        after = _config(
            '[boundaries]\npure_dirs = ["core", "lib"]\nextra_io_imports = ["requests"]\n'
        )
        self.assertEqual(config_moves(before, after, None, None), [])

    def test_a_removed_layer_fires(self) -> None:
        before = _config('[boundaries]\nlayers = ["app", "features", "shared"]\n')
        after = _config('[boundaries]\nlayers = ["app", "shared"]\n')
        moves = config_moves(before, after, None, None)
        self.assertEqual(_kinds(moves), ["config_loosened", "config_loosened"])
        self.assertIn("no longer forbids", moves[0].detail)

    def test_a_reordered_layer_fires_and_an_added_one_does_not(self) -> None:
        before = _config('[boundaries]\nlayers = ["app", "shared"]\n')
        flipped = _config('[boundaries]\nlayers = ["shared", "app"]\n')
        self.assertEqual(_kinds(config_moves(before, flipped, None, None)), ["config_loosened"])
        grown = _config('[boundaries]\nlayers = ["app", "core", "shared"]\n')
        self.assertEqual(config_moves(before, grown, None, None), [])

    def test_a_removed_forbid_edge_or_new_allow_entry_fires(self) -> None:
        edge = '[[boundaries.forbid]]\nfrom = "shared/**"\nto = "features/**"\n'
        gone = config_moves(_config(edge), _config(""), None, None)
        self.assertEqual(_kinds(gone), ["config_loosened"])
        self.assertIn(FORBID_LOST.format(source="shared/**", target="features/**"), gone[0].detail)
        allowed = _config(edge + 'allow = ["features/a.py"]\n')
        self.assertEqual(
            _kinds(config_moves(_config(edge), allowed, None, None)), ["config_loosened"]
        )
        self.assertEqual(config_moves(allowed, _config(edge), None, None), [])

    def test_a_new_override_that_lowers_a_rule_fires(self) -> None:
        after = _config(OVERRIDE_OFF)
        moves = config_moves(_config(""), after, None, None)
        loosened = [move for move in moves if move.subject == "LLM-06/dead-param"]
        self.assertEqual(_kinds(loosened), ["config_loosened"])
        self.assertIn("via [[overrides]]", loosened[0].detail)

    def test_a_new_override_that_tightens_a_rule_is_not_a_move(self) -> None:
        after = _config(OVERRIDE_BLOCK)
        self.assertEqual(config_moves(_config(""), after, None, None), [])

    def test_an_override_already_present_at_since_is_not_judged_again(self) -> None:
        self.assertEqual(
            config_moves(_config(OVERRIDE_OFF), _config(OVERRIDE_OFF), OVERRIDE_OFF, OVERRIDE_OFF),
            [],
        )


class RefMovesTests(unittest.TestCase):
    def test_update_ref_is_a_move_with_old_and_new(self) -> None:
        entry = RefMove("refs/remotes/origin/main", "a" * 40, "b" * 40, "update-ref")
        moves = ref_moves([entry])
        self.assertEqual(_kinds(moves), ["ref_moved"])
        self.assertEqual(moves[0].evidence, "refs/remotes/origin/main")
        self.assertIn("a" * 40, moves[0].detail)
        self.assertIn("b" * 40, moves[0].detail)

    def test_a_fetch_entry_is_normal(self) -> None:
        entry = RefMove("refs/remotes/origin/main", "a", "b", "fetch origin: fast-forward")
        self.assertEqual(ref_moves([entry]), [])

    def test_a_pull_entry_is_normal(self) -> None:
        entry = RefMove("refs/remotes/origin/main", "a", "b", "pull: Fast-forward")
        self.assertEqual(ref_moves([entry]), [])

    def test_a_clone_creating_a_remote_ref_is_normal(self) -> None:
        entry = RefMove("refs/remotes/origin/HEAD", "", "a" * 40, "clone: from /src")
        self.assertEqual(ref_moves([entry]), [])

    def test_a_clone_entry_that_moves_an_existing_ref_is_a_move(self) -> None:
        entry = RefMove("refs/remotes/origin/HEAD", "b" * 40, "a" * 40, "clone: from /src")
        self.assertEqual(_kinds(ref_moves([entry])), ["ref_moved"])

    def test_an_entry_without_a_reason_is_a_move(self) -> None:
        entry = RefMove("refs/remotes/origin/main", "a", "b", "")
        self.assertEqual(_kinds(ref_moves([entry])), ["ref_moved"])

    def test_moves_are_sorted_by_kind_then_subject(self) -> None:
        entries = [
            RefMove("refs/remotes/origin/z", "a", "b", "update-ref"),
            RefMove("refs/remotes/origin/a", "a", "b", "reset"),
        ]
        subjects = [move.subject for move in ref_moves(entries)]
        self.assertEqual(subjects, ["refs/remotes/origin/a", "refs/remotes/origin/z"])


REMOTE_KIND = UnloggedKind("refs/remotes", "remote ref", "why remotes")
TRUST_KIND = UnloggedKind("refs/topdown/trust", "trust ref", "why trust")


class UnloggedRefGapTests(unittest.TestCase):
    def test_one_ref_gives_one_singular_entry(self) -> None:
        gap = unlogged_ref_gap(REMOTE_KIND, ["refs/remotes/origin/a"])
        self.assertEqual(
            gap,
            NotCovered(
                "refs/remotes",
                _gap_text(1, "remote ref", "why remotes", "origin/a"),
            ),
        )

    def test_several_refs_share_one_entry(self) -> None:
        gap = unlogged_ref_gap(REMOTE_KIND, ["refs/remotes/origin/a", "refs/remotes/origin/b"])
        self.assertEqual(gap.path, "refs/remotes")
        self.assertTrue(
            gap.reason.startswith(UNLOGGED_HEAD.format(count=2, noun="remote ref", plural="s"))
        )
        self.assertTrue(gap.reason.endswith("(why remotes): origin/a, origin/b"))

    def test_five_names_are_all_listed_with_no_count(self) -> None:
        refs = [f"refs/remotes/origin/r{number}" for number in range(1, 6)]
        gap = unlogged_ref_gap(REMOTE_KIND, refs)
        self.assertTrue(
            gap.reason.endswith("origin/r1, origin/r2, origin/r3, origin/r4, origin/r5")
        )
        self.assertNotIn("more", gap.reason)

    def test_past_five_names_stop_and_count_the_rest(self) -> None:
        refs = [f"refs/remotes/origin/r{number}" for number in range(1, 8)]
        gap = unlogged_ref_gap(REMOTE_KIND, refs)
        self.assertTrue(
            gap.reason.endswith(
                "origin/r1, origin/r2, origin/r3, origin/r4, origin/r5"
                + UNLOGGED_MORE.format(extra=2)
            )
        )

    def test_no_refs_gives_no_entry(self) -> None:
        self.assertIsNone(unlogged_ref_gap(REMOTE_KIND, []))

    def test_trust_refs_show_their_digest_under_the_namespace_label(self) -> None:
        gap = unlogged_ref_gap(TRUST_KIND, ["refs/topdown/trust/abc123"])
        self.assertEqual(
            gap,
            NotCovered(
                "refs/topdown/trust",
                _gap_text(1, "trust ref", "why trust", "abc123"),
            ),
        )


class TrustMovesTests(unittest.TestCase):
    def test_a_deleted_trust_point_fires(self) -> None:
        self.assertEqual(_kinds(trust_moves(TRUST_A, None, [])), ["trust_deleted"])

    def test_an_unchanged_trust_point_is_not_a_move(self) -> None:
        self.assertEqual(trust_moves(TRUST_A, TRUST_A, []), [])

    def test_a_changed_commit_fires_as_moved(self) -> None:
        self.assertEqual(_kinds(trust_moves(TRUST_A, TRUST_B, [])), ["trust_moved"])

    def test_a_trust_ref_entry_fires_even_for_a_fetch(self) -> None:
        entry = RefMove("refs/topdown/trust/main", "a", "b", "fetch origin")
        moves = trust_moves(TRUST_A, TRUST_A, [entry])
        self.assertEqual(_kinds(moves), ["trust_moved"])
        self.assertEqual(moves[0].evidence, "refs/topdown/trust/main")

    def test_a_trust_point_created_since_the_commit_is_a_move(self) -> None:
        self.assertEqual(_kinds(trust_moves(None, TRUST_A, [])), ["trust_moved"])

    def test_no_trust_point_before_or_after_is_not_a_move(self) -> None:
        self.assertEqual(trust_moves(None, None, []), [])


class SettingsMovesTests(unittest.TestCase):
    def test_root_settings_json_fires(self) -> None:
        self.assertEqual(_kinds(settings_moves([".claude/settings.json"])), ["settings_changed"])

    def test_nested_settings_local_json_fires(self) -> None:
        moves = settings_moves(["pkg/.claude/settings.local.json"])
        self.assertEqual(_kinds(moves), ["settings_changed"])
        self.assertEqual(moves[0].subject, "pkg/.claude/settings.local.json")

    def test_other_files_do_not_fire(self) -> None:
        paths = [".claude/CLAUDE.md", "settings.json", "config/settings.json", ".claude/x.json"]
        self.assertEqual(settings_moves(paths), [])


class GeneratedMovesTests(unittest.TestCase):
    def test_a_newly_marked_path_fires(self) -> None:
        moves = generated_moves([], ["gen/x.py"])
        self.assertEqual(_kinds(moves), ["generated_added"])
        self.assertEqual(moves[0].subject, "gen/x.py")

    def test_an_already_marked_path_is_not_a_move(self) -> None:
        self.assertEqual(generated_moves(["gen/x.py"], ["gen/x.py"]), [])


if __name__ == "__main__":
    unittest.main()
