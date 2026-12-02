"""`topdown audit` judges git-ignored and untracked files by modification time (Wave 10 lane a1).

A loose file changed after the since commit's committer time is new and can block. An older one is
pre-existing: its block findings are counted, never listed, and never fail the audit. Topdown's own
`.topdown/` state is internal and stays out of the "Not covered" list.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from unittest import mock

from tests.unit._gitrepo import GitRepoCase
from tests.unit._oracle import ROOT_DIR
from topdown.core.audit.render import BLOCKS_HEADING_TEMPLATE, SHORT_SHA_LENGTH
from topdown.shell.audit_cmd import run_audit
from topdown.shell.audit_git import AuditReadError
from topdown.shell.trust import run_trust

DAY_SECONDS = 86_400
IGNORE = "Pods/\nDerivedData/\nscratch/\ngen/\n.topdown/\n"
CONFIG = '[rules]\n"CANON-03/arity" = "block"\n'
CLEAN = (
    "# [L0] Add Two Numbers\ndef add(first: int, second: int) -> int:\n    return first + second\n"
)
BAD = (
    "# [L0] Many Arguments\n"
    "def many(first: int, second: int, third: int, fourth: int, fifth: int) -> int:\n"
    "    return first + second + third + fourth + fifth\n"
)


LAYER_LINE = "CANON-02/layer-import is checked by `topdown check .` / `--changed` only"


def not_covered_section(out: str) -> str:
    start = out.index("Not covered (")
    return out[start : out.index("Result:", start)]


class LooseFileCase(GitRepoCase):
    def base(self) -> str:
        self.write("topdown.toml", CONFIG)
        self.write("clean.py", CLEAN)
        self.write(".gitignore", IGNORE)
        return self.commit_all()

    def age(self, rel: str, when: float) -> None:
        os.utime(self.root / rel, (when, when))

    def since_time(self, since: str) -> int:
        return int(self.git("show", "-s", "--format=%ct", since))

    def audit(self, since: str, as_json: bool = False) -> tuple[int, str, str]:
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = run_audit(since, self.root, as_json)
        return code, out.getvalue(), err.getvalue()

    def audit_report(self, since: str) -> tuple[int, dict[str, object]]:
        code, out, err = self.audit(since, as_json=True)
        self.assertEqual(err, "")
        return code, json.loads(out)


class PreExistingLooseFiles(LooseFileCase):
    def test_old_pods_derived_data_and_scratch_files_exit_clean(self) -> None:
        for rel in ("Pods/Lib/bad.py", "DerivedData/Build/bad.py", "scratch/bad.py"):
            self.write(rel, BAD)
            self.age(rel, time.time() - 2 * DAY_SECONDS)
        since = self.base()
        code, out, err = self.audit(since)
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn("Result: clean", out)
        self.assertIn(
            BLOCKS_HEADING_TEMPLATE.format(new=0, old=3, short=since[:SHORT_SHA_LENGTH]), out
        )

    def test_an_old_ignored_block_is_counted_and_a_new_one_is_listed(self) -> None:
        self.write("gen/old.py", BAD)
        self.age("gen/old.py", time.time() - 2 * DAY_SECONDS)
        since = self.base()
        self.write("gen/new.py", BAD)
        self.age("gen/new.py", self.since_time(since) + 60)
        code, report = self.audit_report(since)
        self.assertEqual(code, 2)
        self.assertEqual([block["path"] for block in report["blocks"]], ["gen/new.py"])
        self.assertEqual(report["preexisting_block_count"], 1)

    def test_a_file_stamped_exactly_at_the_commit_time_is_pre_existing(self) -> None:
        since = self.base()
        self.write("gen/edge.py", BAD)
        self.age("gen/edge.py", self.since_time(since))
        code, report = self.audit_report(since)
        self.assertEqual(code, 0)
        self.assertEqual(report["preexisting_block_count"], 1)

    def test_a_new_ignored_bad_file_still_blocks(self) -> None:
        since = self.base()
        self.write("gen/bad.py", BAD)
        self.age("gen/bad.py", self.since_time(since) + 60)
        code, out, _err = self.audit(since)
        self.assertEqual(code, 2, out)
        self.assertIn("gen/bad.py", out)
        self.assertIn(
            BLOCKS_HEADING_TEMPLATE.format(new=1, old=0, short=since[:SHORT_SHA_LENGTH]), out
        )

    def test_a_backdated_untracked_bad_file_is_still_new(self) -> None:
        since = self.base()
        self.write("old.py", BAD)
        self.age("old.py", self.since_time(since) - DAY_SECONDS)
        code, report = self.audit_report(since)
        self.assertEqual(code, 2)
        self.assertEqual([block["path"] for block in report["blocks"]], ["old.py"])

    def test_an_old_ignored_file_with_a_block_is_named_with_its_count(self) -> None:
        since = self.base()
        self.write("gen/old.py", BAD)
        self.age("gen/old.py", self.since_time(since) - DAY_SECONDS)
        code, out, _err = self.audit(since)
        self.assertEqual(code, 0, out)
        self.assertIn(
            "gen/old.py: judged as pre-existing by modification time (1 block)",
            not_covered_section(out),
        )

    def test_an_old_ignored_file_without_a_block_is_not_named(self) -> None:
        self.write("gen/old.py", CLEAN)
        self.age("gen/old.py", time.time() - 2 * DAY_SECONDS)
        since = self.base()
        _code, out, _err = self.audit(since)
        self.assertNotIn("gen/old.py", out)

    def test_a_source_file_inside_the_state_folder_is_judged(self) -> None:
        since = self.base()
        self.write(".topdown/impl.py", BAD)
        self.age(".topdown/impl.py", self.since_time(since) + 60)
        code, report = self.audit_report(since)
        self.assertEqual(code, 2)
        self.assertEqual([block["path"] for block in report["blocks"]], [".topdown/impl.py"])

    def test_an_old_generated_ignored_file_is_not_a_new_marker(self) -> None:
        self.write("Pods/gen_pb2.py", BAD)
        self.age("Pods/gen_pb2.py", time.time() - 2 * DAY_SECONDS)
        since = self.base()
        code, out, err = self.audit(since)
        self.assertEqual((code, err), (0, ""), out)
        self.assertNotIn("generated-file marker", out)


class LooseFileNotCovered(LooseFileCase):
    def test_topdown_state_is_not_listed_as_not_covered(self) -> None:
        since = self.base()
        with redirect_stdout(StringIO()):
            self.assertEqual(run_trust(self.root), 0)
        _code, out, _err = self.audit(since)
        self.assertNotIn(".topdown", not_covered_section(out))

    def test_audit_json_from_the_cli_lists_no_topdown_state(self) -> None:
        since = self.base()
        with redirect_stdout(StringIO()):
            self.assertEqual(run_trust(self.root), 0)
        args = [sys.executable, "-m", "topdown", "audit", "--since", since, "--json", "."]
        proc = subprocess.run(
            args,
            cwd=str(self.root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            env={**os.environ, "PYTHONPATH": str(ROOT_DIR)},
            check=False,
        )
        report = json.loads(proc.stdout)
        self.assertEqual(report["since"], since)
        listed = [item["path"] for item in report["not_covered"]]
        self.assertEqual([path for path in listed if path.startswith(".topdown")], [])

    def test_the_modification_time_limit_is_stated_when_loose_files_exist(self) -> None:
        self.write("gen/old.py", CLEAN)
        self.age("gen/old.py", time.time() - 2 * DAY_SECONDS)
        since = self.base()
        _code, out, _err = self.audit(since)
        self.assertIn("modification time", not_covered_section(out))
        self.assertNotIn("touch", not_covered_section(out))
        self.assertNotIn("forge", not_covered_section(out))

    def test_a_configured_layer_rule_is_stated_as_not_checked_by_the_audit(self) -> None:
        self.write("topdown.toml", CONFIG + '[boundaries]\nlayers = ["app", "lib"]\n')
        self.write("clean.py", CLEAN)
        self.write(".gitignore", IGNORE)
        since = self.commit_all()
        _code, out, _err = self.audit(since)
        self.assertIn(LAYER_LINE, not_covered_section(out))

    def test_no_layer_line_without_layers_or_forbid(self) -> None:
        since = self.base()
        _code, out, _err = self.audit(since)
        self.assertNotIn("layer-import", out)


class UnreadableCommitTime(LooseFileCase):
    def test_an_unreadable_commit_time_fails_closed(self) -> None:
        since = self.base()
        self.write("gen/bad.py", BAD)
        self.age("gen/bad.py", time.time() - 2 * DAY_SECONDS)
        failure = AuditReadError("boom")
        with mock.patch("topdown.shell.audit_scope._committer_time", side_effect=failure):
            code, out, _err = self.audit(since)
        self.assertEqual(code, 2, out)
        self.assertIn("gen/bad.py", out)
        self.assertIn("could not read", not_covered_section(out))


class LooseFileJudgedFromTheCli(LooseFileCase):
    """The same loose-file judgments as above, through `python -m topdown audit` in a subprocess."""

    def cli(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-m", "topdown", "audit", *args, "."],
            cwd=str(self.root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            env={**os.environ, "PYTHONPATH": str(ROOT_DIR)},
            check=False,
        )

    def test_a_backdated_untracked_bad_file_still_blocks(self) -> None:
        since = self.base()
        self.write("old.py", BAD)
        self.age("old.py", self.since_time(since) - DAY_SECONDS)
        proc = self.cli("--since", since, "--json")
        self.assertEqual(proc.returncode, 2, proc.stderr)
        report = json.loads(proc.stdout)
        self.assertEqual([block["path"] for block in report["blocks"]], ["old.py"])

    def test_a_source_file_inside_the_state_folder_still_blocks(self) -> None:
        since = self.base()
        self.write(".topdown/impl.py", BAD)
        self.age(".topdown/impl.py", self.since_time(since) + 60)
        proc = self.cli("--since", since, "--json")
        self.assertEqual(proc.returncode, 2, proc.stderr)
        report = json.loads(proc.stdout)
        self.assertEqual([block["path"] for block in report["blocks"]], [".topdown/impl.py"])

    def test_a_configured_layer_rule_is_stated_as_not_checked(self) -> None:
        self.write("topdown.toml", CONFIG + '[boundaries]\nlayers = ["app", "lib"]\n')
        self.write("clean.py", CLEAN)
        self.write(".gitignore", IGNORE)
        since = self.commit_all()
        proc = self.cli("--since", since)
        self.assertIn(LAYER_LINE, proc.stdout)
