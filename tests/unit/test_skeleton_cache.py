"""Skeleton cache: blob or content keys, never stale, never failing."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from unittest import mock

from tests.unit._gitrepo import GitRepoCase
from tests.unit.test_skeleton_index import CLEAN, DUP_a
from topdown.core.hook_config import Deadline
from topdown.shell.event_log import GITIGNORE_BODY
from topdown.shell.skeleton_cache import CACHE_PATH, file_keys, skeleton_index

CHANGED = "def other(x):\n    return x + 1\n"


class SkeletonCacheTests(GitRepoCase):
    def setUp(self) -> None:
        super().setUp()
        self.a = self.write("a.py", DUP_a)
        self.b = self.write("b.py", CLEAN)
        self.commit_all()

    def cache_file(self) -> Path:
        return self.root.joinpath(*CACHE_PATH)

    def index(self, deadline: Deadline | None = None):
        return skeleton_index(self.root, self.root, [self.a, self.b], deadline=deadline)

    def test_cold_then_warm(self) -> None:
        cold = self.index()
        self.assertEqual((cold.misses, cold.hits, cold.complete), (2, 0, True))
        self.assertEqual(cold.rows["a.py"][0].name, "first_fn")
        warm = self.index()
        self.assertEqual((warm.hits, warm.misses), (2, 0))
        self.assertEqual(warm.rows, cold.rows)

    def test_changed_content_misses(self) -> None:
        self.index()
        self.write("b.py", CHANGED)
        self.commit_all("edit")
        again = self.index()
        self.assertEqual((again.hits, again.misses), (1, 1))

    def test_uncommitted_edit_is_rehashed(self) -> None:
        self.index()
        self.write("a.py", CHANGED)
        again = self.index()
        self.assertEqual((again.hits, again.misses), (1, 1))
        self.assertEqual(again.rows["a.py"], ())

    def test_untracked_uses_content_hash(self) -> None:
        untracked = self.write("u.py", CLEAN)
        self.assertTrue(file_keys(self.root, [untracked])[untracked].startswith("sha256:"))
        self.assertTrue(file_keys(self.root, [self.a])[self.a].startswith("blob:"))

    def test_corrupt_cache_recomputes(self) -> None:
        self.index()
        self.cache_file().write_text("{not json", encoding="utf-8")
        self.assertEqual(self.index().misses, 2)
        json.loads(self.cache_file().read_text(encoding="utf-8"))

    def test_version_mismatch_drops_entries(self) -> None:
        self.index()
        data = json.loads(self.cache_file().read_text(encoding="utf-8"))
        data["version"] = "0.0.0"
        self.cache_file().write_text(json.dumps(data), encoding="utf-8")
        self.assertEqual(self.index().misses, 2)

    def test_format_mismatch_drops_entries(self) -> None:
        self.index()
        data = json.loads(self.cache_file().read_text(encoding="utf-8"))
        data["format"] = 0
        self.cache_file().write_text(json.dumps(data), encoding="utf-8")
        self.assertEqual(self.index().misses, 2)

    def test_unwritable_cache_never_fails(self) -> None:
        with mock.patch("topdown.shell.skeleton_cache.os.replace", side_effect=OSError("denied")):
            result = self.index()
        self.assertEqual(result.rows["a.py"][0].name, "first_fn")

    def test_deadline_stops_early(self) -> None:
        with mock.patch("topdown.shell.skeleton_cache.monotonic", return_value=1.0):
            result = self.index(Deadline(0.0, 0.0))
        self.assertIs(result.complete, False)

    def test_gitignore_keeps_gitignore_unignored_and_ignores_cache(self) -> None:
        self.index()
        ignored = subprocess.run(
            ["git", "check-ignore", "-q", ".topdown/.gitignore"], cwd=self.root, check=False
        )
        self.assertEqual(ignored.returncode, 1)
        cache = subprocess.run(
            ["git", "check-ignore", "-q", ".topdown/cache/skeletons.json"],
            cwd=self.root,
            check=False,
        )
        self.assertEqual(cache.returncode, 0)

    def test_one_read_per_file(self) -> None:
        reads: list[Path] = []
        real = Path.read_bytes

        def flaky(path: Path) -> bytes:
            data = real(path)
            reads.append(path)
            return data if reads.count(path) == 1 else CHANGED.encode()

        with mock.patch.object(Path, "read_bytes", flaky):
            result = self.index()
        self.assertEqual(result.rows["a.py"][0].name, "first_fn")
        self.assertEqual(reads.count(self.a), 1)
        data = json.loads(self.cache_file().read_text(encoding="utf-8"))
        self.assertTrue(data["files"]["a.py"]["key"].startswith("blob:"))

    def test_unreadable_file_marks_incomplete(self) -> None:
        real = Path.read_bytes

        def deny(path: Path) -> bytes:
            if path.name == "b.py":
                raise OSError("denied")
            return real(path)

        with mock.patch.object(Path, "read_bytes", deny):
            result = self.index()
        self.assertIs(result.complete, False)
        self.assertNotIn("b.py", result.rows)

    def test_grammar_change_drops_entries(self) -> None:
        self.index()
        data = json.loads(self.cache_file().read_text(encoding="utf-8"))
        self.assertIn("grammars", data)
        data["grammars"] = {"python": [True, "0.0.1", False, "x"]}
        self.cache_file().write_text(json.dumps(data), encoding="utf-8")
        self.assertEqual(self.index().misses, 2)

    def test_all_hits_do_not_rewrite(self) -> None:
        self.index()
        with mock.patch("topdown.shell.skeleton_cache.os.replace") as replace:
            warm = self.index()
        self.assertEqual(warm.hits, 2)
        replace.assert_not_called()

    def test_old_gitignore_is_upgraded(self) -> None:
        for old in ("*\n", "*\n!.gitignore\n"):
            ignore = self.root / ".topdown" / ".gitignore"
            ignore.parent.mkdir(exist_ok=True)
            ignore.write_text(old, encoding="utf-8")
            self.index()
            self.assertEqual(ignore.read_text(encoding="utf-8"), GITIGNORE_BODY)
            self.cache_file().unlink()

    def test_user_edited_gitignore_is_kept(self) -> None:
        ignore = self.root / ".topdown" / ".gitignore"
        ignore.parent.mkdir(exist_ok=True)
        ignore.write_text("*\n!mine\n", encoding="utf-8")
        self.index()
        self.assertEqual(ignore.read_text(encoding="utf-8"), "*\n!mine\n")
