"""A pack grammar that is not cached yet downloads on its first load; one stderr line says so."""

from __future__ import annotations

import contextlib
import io
import unittest
from unittest import mock

from topdown.core.ir import parser_loader
from topdown.shell import grammar_probe


def _refuse_load(lang_name: str) -> object:
    raise RuntimeError(f"no load of {lang_name} in tests")


class PackDownloadNoticeTests(unittest.TestCase):
    def test_pack_load_announces_the_grammar_before_it_loads(self) -> None:
        seen: list[str] = []
        with mock.patch.object(parser_loader, "_PACK_LOAD_HOOKS", [seen.append]):
            parser_loader._load_source("zig", "pack", "1.25.0", _refuse_load)
        self.assertEqual(seen, ["zig"])

    def test_wheel_load_is_not_announced(self) -> None:
        seen: list[str] = []
        with mock.patch.object(parser_loader, "_PACK_LOAD_HOOKS", [seen.append]):
            parser_loader._load_source("python", "wheel", "0.23.0", _refuse_load)
        self.assertEqual(seen, [])

    def test_notice_names_the_grammar_only_when_it_is_not_cached(self) -> None:
        cases = ((frozenset(), True), (frozenset({"zig"}), False), (None, False))
        for cached, should_print in cases:
            buffer = io.StringIO()
            cache = mock.patch.object(grammar_probe, "pack_cached_languages", return_value=cached)
            with cache, contextlib.redirect_stderr(buffer):
                grammar_probe.announce_pack_download("zig")
            self.assertEqual(bool(buffer.getvalue()), should_print, msg=repr(cached))
            if should_print:
                self.assertIn("zig", buffer.getvalue())

    def test_install_registers_the_notice_once(self) -> None:
        hooks: list[object] = []
        with mock.patch.object(parser_loader, "_PACK_LOAD_HOOKS", hooks):
            grammar_probe.install_pack_notice()
            grammar_probe.install_pack_notice()
        self.assertEqual(hooks, [grammar_probe.announce_pack_download])


if __name__ == "__main__":
    unittest.main()
