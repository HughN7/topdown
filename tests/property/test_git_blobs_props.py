"""Property 1: the batched base-blob read agrees with one `git show` per path (real temp repo)."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.conformance.test_conformance import GIT_IDENTITY
from tests.support.hypothesis_profiles import require_hypothesis, slow_examples

require_hypothesis()

from hypothesis import example, given, settings  # noqa: E402
from hypothesis import strategies as st  # noqa: E402

from topdown.shell.git_blobs import cached_blob, prefetched_blobs  # noqa: E402

NAME_ALPHABET = st.sampled_from(list("ab -_.'\"\\*\u00e9\u4e2d\n\t#$&;"))
NAMES = st.text(NAME_ALPHABET, min_size=1, max_size=6).filter(
    # `..` in `HEAD:<name>` reads as a revision range to the `git show` reference, not as a path
    lambda name: ".." not in name and name != "." and not name.lower().startswith(".git")
)
SMALL_RUN = settings(max_examples=slow_examples(20, 200))  # each example runs real git
CONTENTS = st.binary(max_size=40)
STORED = st.dictionaries(NAMES, CONTENTS, max_size=4)
MISSING = st.lists(NAMES, max_size=2)


# [L0] A C-Style Quoted Path For `git fast-import` (Newlines, Quotes And Backslashes Escaped)
def quote_path(name: str) -> bytes:
    out = bytearray(b'"')
    for byte in name.encode("utf-8"):
        escaped = {10: b"\\n", 9: b"\\t", 34: b'\\"', 92: b"\\\\"}.get(byte)
        out += escaped if escaped else bytes([byte]) if 32 <= byte < 127 else b"\\%03o" % byte
    return bytes(out + b'"')


# [L0] The `fast-import` Stream Of One Root Commit On `main` Holding The Given Blobs
def commit_stream(files: dict[str, bytes]) -> bytes:
    lines = [b"commit refs/heads/main", b"committer t <t@example.com> 0 +0000"]
    lines += [b"data 1", b"x"]
    stream = b"\n".join(lines) + b"\n"
    for name, content in files.items():
        stream += b"M 100644 inline " + quote_path(name) + b"\ndata %d\n" % len(content) + content
        stream += b"\n"
    return stream + b"\n"


class BatchedBlobReadProperties(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        ceiling = mock.patch.dict(os.environ, {"GIT_CEILING_DIRECTORIES": tempfile.gettempdir()})
        ceiling.start()
        cls.addClassCleanup(ceiling.stop)
        cls.root = Path(temp.name).resolve()
        subprocess.run(["git", "init", "-q", "-b", "main", str(cls.root)], check=True)

    def _git(self, *args: str, data: bytes | None = None) -> subprocess.CompletedProcess[bytes]:
        return subprocess.run(
            ["git", *GIT_IDENTITY, *args],
            cwd=str(self.root),
            input=data,
            capture_output=True,
            check=False,
        )

    def _show(self, name: str) -> str | None:
        proc = self._git("show", f"HEAD:{name}")
        return proc.stdout.decode("utf-8", errors="replace") if proc.returncode == 0 else None

    def _prefetch(self, stored: dict[str, bytes], names: list[str]) -> dict[str, str | None]:
        proc = self._git("fast-import", "--force", "--quiet", data=commit_stream(stored))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        with prefetched_blobs(self.root, "HEAD", names):
            return {name: cached_blob(self.root, "HEAD", name) for name in names}

    @SMALL_RUN
    @given(STORED, MISSING)
    def test_batched_read_equals_git_show_per_path(
        self, stored: dict[str, bytes], missing: list[str]
    ) -> None:
        names = [*stored, *missing]
        for name, cached in self._prefetch(stored, names).items():
            if cached is not None:  # None means "not prefetched": callers fall back to git
                self.assertEqual(cached, self._show(name), name)
            if name not in stored:
                self.assertIsNone(cached, name)

    # Found by this property (report: Wave 9 L4, finding 1): a missing path that contains
    # whitespace makes `_parse_batch` see a 4-field "missing" reply and abort the whole batch,
    # so present paths are silently not prefetched (a speed loss only; reads fall back to git).
    # Minimal example: stored={"a": b""}, missing=["b c"].
    @unittest.expectedFailure
    @SMALL_RUN
    @example({"a": b""}, ["b c"])
    @given(STORED, MISSING)
    def test_every_present_path_is_prefetched(
        self, stored: dict[str, bytes], missing: list[str]
    ) -> None:
        names = [*stored, *missing]
        for name, cached in self._prefetch(stored, names).items():
            if name in stored and "\n" not in name and "\r" not in name:
                self.assertIsNotNone(cached, f"prefetch dropped {name!r}")


if __name__ == "__main__":
    unittest.main()
