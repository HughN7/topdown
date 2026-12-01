"""Property 9: a trust record survives parse-render-parse, and no single-character edit passes."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.support.hypothesis_profiles import require_hypothesis

require_hypothesis()

from hypothesis import assume, given  # noqa: E402
from hypothesis import strategies as st  # noqa: E402

from topdown.core.trust_point import (  # noqa: E402
    TrustRecord,
    config_tree_hash,
    parse_trust,
    render_trust,
)
from topdown.shell.trust import TRUST_DIR, TRUST_NAME, root_trust  # noqa: E402

TEXT = st.text(alphabet=st.characters(blacklist_categories=("Cs",)), max_size=30)
LF_TEXT = st.text(alphabet=st.characters(blacklist_categories=("Cs",), blacklist_characters="\r"))
COMMITS = st.one_of(st.just(""), st.text(alphabet="0123456789abcdef", min_size=40, max_size=40))
CONFIG_MAPS = st.dictionaries(TEXT.filter(bool), LF_TEXT, max_size=3)


@st.composite
def records(draw: st.DrawFn, *, honest_hash: bool) -> TrustRecord:
    configs = tuple(sorted(draw(CONFIG_MAPS).items()))
    config_hash = config_tree_hash(configs) if honest_hash else draw(TEXT)
    return TrustRecord(draw(COMMITS), config_hash, configs)


class TrustRoundTripProperties(unittest.TestCase):
    @given(records(honest_hash=False))
    def test_parse_render_parse_is_identical(self, record: TrustRecord) -> None:
        parsed = parse_trust(render_trust(record))
        self.assertEqual(parsed, record)
        self.assertEqual(parse_trust(render_trust(parsed)), parsed)


class SingleCharacterEditProperties(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        ceiling = mock.patch.dict(os.environ, {"GIT_CEILING_DIRECTORIES": tempfile.gettempdir()})
        ceiling.start()
        cls.addClassCleanup(ceiling.stop)
        cls.root = Path(temp.name).resolve()
        subprocess.run(["git", "init", "-q", str(cls.root)], check=True, capture_output=True)
        (cls.root / TRUST_DIR).mkdir()

    def _stored(self, text: str) -> TrustRecord | None:
        (self.root / TRUST_DIR / TRUST_NAME).write_bytes(text.encode("utf-8"))
        return root_trust(self.root)

    @given(records(honest_hash=True))
    def test_honest_record_reads_back(self, record: TrustRecord) -> None:
        self.assertEqual(self._stored(render_trust(record)), record)

    @given(records(honest_hash=True), st.data())
    def test_one_changed_character_is_not_the_same_approval(
        self, record: TrustRecord, data: st.DataObject
    ) -> None:
        text = render_trust(record)
        index = data.draw(st.integers(min_value=0, max_value=len(text) - 1))
        replacement = data.draw(st.characters(blacklist_categories=("Cs",)))
        assume(replacement != text[index])
        edited = text[:index] + replacement + text[index + 1 :]
        assume(parse_trust(edited) != record)  # a whitespace-only edit is not a change of record
        found = self._stored(edited)
        self.assertTrue(found is None or found != record, f"edited record accepted: {edited!r}")
        if found is not None:
            self.assertEqual(config_tree_hash(found.configs), found.config_hash)


if __name__ == "__main__":
    unittest.main()
