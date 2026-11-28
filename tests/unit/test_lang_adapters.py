"""Pins the language adapter scaffold: one entry per spec, lifecycle names (Task 0.5)."""

from __future__ import annotations

import unittest

from topdown.core.bands import arity_limit, default_bands
from topdown.core.lang_adapters import ADAPTERS, adapter_for
from topdown.core.specs import LANGUAGE_SPECS


class LanguageAdapterTests(unittest.TestCase):
    def test_every_spec_has_adapter(self) -> None:
        for spec in LANGUAGE_SPECS:
            self.assertEqual(adapter_for(spec.name).name, spec.name)
        self.assertEqual(set(ADAPTERS), {spec.name for spec in LANGUAGE_SPECS})
        self.assertEqual(arity_limit(default_bands(), "cobol"), 4)

    def test_lifecycle_names_pinned(self) -> None:
        self.assertEqual(
            adapter_for("python").lifecycle_names,
            frozenset({"__init__", "__new__", "__del__", "__post_init__"}),
        )
        self.assertEqual(adapter_for("rust").lifecycle_names, frozenset({"new", "default", "drop"}))
        self.assertEqual(adapter_for("swift").lifecycle_names, frozenset({"init", "deinit"}))
        for name in ("typescript", "tsx", "javascript"):
            self.assertEqual(adapter_for(name).lifecycle_names, frozenset({"constructor"}))
        self.assertEqual(adapter_for("go").lifecycle_names, frozenset())
