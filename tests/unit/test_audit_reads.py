"""The audit judges fresh: it never opens the Stop verdict cache, whatever it holds."""

from __future__ import annotations

from pathlib import Path
from unittest import mock

from tests.unit.test_audit_cmd import BAD, AuditCase
from topdown.shell.duplicate_cache import DUPLICATES_PATH
from topdown.shell.stop_cache import VERDICT_PATH

_READ_TEXT = Path.read_text


class AuditReadsTests(AuditCase):
    def _reads_during_audit(self, since: str) -> list[Path]:
        opened: list[Path] = []

        def recording(path: Path, *args: object, **kwargs: object) -> str:
            opened.append(path)
            return _READ_TEXT(path, *args, **kwargs)

        with mock.patch.object(Path, "read_text", recording):
            self.audit(since)
        return opened

    def test_the_verdict_cache_file_is_never_read(self) -> None:
        since = self.base()
        self.write("bad.py", BAD)
        reads = self._reads_during_audit(since)
        self.assertTrue(reads)  # the spy sees the audit's own reads
        names = [path.name for path in reads]
        self.assertNotIn(VERDICT_PATH[-1], names)
        self.assertNotIn(DUPLICATES_PATH[-1], names)
