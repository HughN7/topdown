"""CANON-02/layer-import: opt-in import direction from `layers` and `[[boundaries.forbid]]`."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from typing import NamedTuple

from topdown.core.config import load_config_from_toml
from topdown.shell.cli import main_entry

LAYERS = 'require_tier_tags = false\n[boundaries]\nlayers = ["app", "shared"]\n'
PY_APP = "from shared.util import helper\n\n\ndef run():\n    return helper()\n"
PY_SHARED_CLEAN = "def helper():\n    return 1\n"
PY_SHARED_UP = "from app.main import run\n\n\ndef helper():\n    return run()\n"
# The one change to a SameLayerTests project: shared (a lower layer) imports app (a higher one)
PY_SHARED_IMPORTS_APP = "from app.ui.view import show\n\n\ndef helper():\n    return 1\n"


class Finding(NamedTuple):
    """One CANON-02 finding from `topdown --json`: where it is, its category and its level."""

    path: str
    line: int
    category: str | None
    level: str


def _check(files: dict[str, str]) -> list[Finding]:
    """Every CANON-02 finding `topdown --json` reports for the project."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        for rel, text in files.items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(text, "utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            main_entry(["--json", str(root)])
    found = json.loads(out.getvalue())["violations"]
    return [
        Finding(v["path"], v["line"], v["category"], v["level"])
        for v in found
        if v["rule"] == "CANON-02"
    ]


def _layer(found: list[Finding]) -> list[Finding]:
    return [entry for entry in found if entry.category == "layer-import"]


class LayersOrderTests(unittest.TestCase):
    def test_import_against_the_layer_order_fires_as_warn(self) -> None:
        files = {
            "topdown.toml": LAYERS,
            "app/__init__.py": "",
            "shared/__init__.py": "",
            "app/main.py": PY_APP,
            "shared/util.py": PY_SHARED_UP,
        }
        self.assertEqual(_check(files), [("shared/util.py", 1, "layer-import", "warn")])

    def test_import_down_the_layer_order_is_clean(self) -> None:
        files = {
            "topdown.toml": LAYERS,
            "app/__init__.py": "",
            "shared/__init__.py": "",
            "app/main.py": PY_APP,
            "shared/util.py": PY_SHARED_CLEAN,
        }
        self.assertEqual(_check(files), [])

    def test_message_names_both_folders_and_the_rule(self) -> None:
        files = {
            "topdown.toml": LAYERS,
            "app/__init__.py": "",
            "shared/__init__.py": "",
            "shared/util.py": PY_SHARED_UP,
            "app/main.py": PY_APP,
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            for rel, text in files.items():
                (root / rel).parent.mkdir(parents=True, exist_ok=True)
                (root / rel).write_text(text, "utf-8")
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                main_entry(["--json", str(root)])
        message = json.loads(out.getvalue())["violations"][0]["message"]
        for text in ("'shared'", "layer 'app'", "'app'", "layers = ['app', 'shared']"):
            self.assertIn(text, message)

    def test_no_config_means_no_findings(self) -> None:
        files = {
            "topdown.toml": "require_tier_tags = false\n",
            "app/__init__.py": "",
            "shared/__init__.py": "",
            "shared/util.py": PY_SHARED_UP,
            "app/main.py": PY_APP,
        }
        self.assertEqual(_check(files), [])

    def test_a_user_can_raise_the_rule_to_block(self) -> None:
        files = {
            "topdown.toml": LAYERS + '[rules]\n"CANON-02/layer-import" = "block"\n',
            "app/__init__.py": "",
            "shared/__init__.py": "",
            "shared/util.py": PY_SHARED_UP,
            "app/main.py": PY_APP,
        }
        self.assertEqual(_check(files), [("shared/util.py", 1, "layer-import", "block")])


class SameLayerTests(unittest.TestCase):
    def test_two_folders_in_one_layer_may_import_each_other(self) -> None:
        files = {
            "topdown.toml": LAYERS,
            "app/__init__.py": "",
            "app/ui/__init__.py": "",
            "app/data/__init__.py": "",
            "app/ui/view.py": (
                "from app.data.store import load\n\n\ndef show():\n    return load()\n"
            ),
            "app/data/store.py": "def load():\n    return 1\n",
            "shared/__init__.py": "",
            "shared/util.py": PY_SHARED_CLEAN,
        }
        self.assertEqual(_check(files), [])

    def test_a_file_importing_its_own_folder_is_clean(self) -> None:
        files = {
            "topdown.toml": LAYERS,
            "app/__init__.py": "",
            "app/ui/__init__.py": "",
            "app/ui/widget.py": "def widget():\n    return 1\n",
            "app/ui/view.py": (
                "from app.ui.widget import widget\n\n\ndef show():\n    return widget()\n"
            ),
            "shared/__init__.py": "",
            "shared/util.py": PY_SHARED_CLEAN,
        }
        self.assertEqual(_check(files), [])

    # [L0] One change (shared/util.py imports app) fires on the same project as the clean case
    def test_two_folders_in_one_layer_twin_fires_when_shared_imports_app(self) -> None:
        files = {
            "topdown.toml": LAYERS,
            "app/__init__.py": "",
            "app/ui/__init__.py": "",
            "app/data/__init__.py": "",
            "app/ui/view.py": (
                "from app.data.store import load\n\n\ndef show():\n    return load()\n"
            ),
            "app/data/store.py": "def load():\n    return 1\n",
            "shared/__init__.py": "",
            "shared/util.py": PY_SHARED_IMPORTS_APP,
        }
        self.assertEqual(_check(files), [("shared/util.py", 1, "layer-import", "warn")])

    # [L0] One change (shared/util.py imports app) fires on the same project as the own-folder case
    def test_own_folder_import_twin_fires_when_shared_imports_app(self) -> None:
        files = {
            "topdown.toml": LAYERS,
            "app/__init__.py": "",
            "app/ui/__init__.py": "",
            "app/ui/widget.py": "def widget():\n    return 1\n",
            "app/ui/view.py": (
                "from app.ui.widget import widget\n\n\ndef show():\n    return widget()\n"
            ),
            "shared/__init__.py": "",
            "shared/util.py": PY_SHARED_IMPORTS_APP,
        }
        self.assertEqual(_check(files), [("shared/util.py", 1, "layer-import", "warn")])


class ForbidEdgeTests(unittest.TestCase):
    CONFIG = (
        'require_tier_tags = false\n[[boundaries.forbid]]\nfrom = "shared/**"\nto = "features/**"\n'
    )
    FILES = {
        "features/__init__.py": "",
        "features/a.py": "def a():\n    return 1\n",
        "shared/__init__.py": "",
        "shared/util.py": "from features.a import a\n\n\ndef helper():\n    return a()\n",
    }

    def test_forbidden_edge_fires(self) -> None:
        found = _check({"topdown.toml": self.CONFIG, **self.FILES})
        self.assertEqual(found, [("shared/util.py", 1, "layer-import", "warn")])

    def test_allow_list_exempts_the_imported_file(self) -> None:
        config = self.CONFIG + 'allow = ["features/a.py"]\n'
        self.assertEqual(_check({"topdown.toml": config, **self.FILES}), [])

    def test_other_direction_is_clean(self) -> None:
        files = {
            "topdown.toml": self.CONFIG,
            "features/__init__.py": "",
            "features/a.py": "from shared.util import helper\n\n\ndef a():\n    return helper()\n",
            "shared/__init__.py": "",
            "shared/util.py": "def helper():\n    return 1\n",
        }
        self.assertEqual(_check(files), [])

    def test_bad_forbid_entry_is_a_config_error(self) -> None:
        text = "[[boundaries.forbid]]\nfrom = 3\nto = 'x'\n"
        _config, error = load_config_from_toml(text, "/proj")
        self.assertIn("boundaries.forbid", error or "")
        _config, error = load_config_from_toml("[[boundaries.forbid]]\nfrm = 'a'\n", "/proj")
        self.assertIn("unknown key 'frm'", error or "")

    def test_repeated_layer_is_a_config_error(self) -> None:
        _config, error = load_config_from_toml('[boundaries]\nlayers = ["a", "b", "a"]\n', "/proj")
        self.assertIn("more than once", error or "")


class LayersPerLanguageTests(unittest.TestCase):
    def _fires(self, files: dict[str, str], line: int, path: str) -> None:
        found = _layer(
            _check({"topdown.toml": LAYERS.replace('"app", "shared"', self.layers), **files})
        )
        self.assertEqual(found, [(path, line, "layer-import", "warn")])

    layers = '"app", "shared"'

    def test_typescript(self) -> None:
        files = {
            "app/main.ts": "export const run = () => 1;\n",
            "shared/util.ts": (
                "import { run } from '../app/main';\n\nexport const helper = () => run();\n"
            ),
        }
        self._fires(files, 1, "shared/util.ts")

    def test_svelte_script_block(self) -> None:
        files = {
            "app/main.ts": "export const run = () => 1;\n",
            "shared/Widget.svelte": (
                '<script lang="ts">\n  import { run } from "../app/main";\n'
                "  const value = run();\n</script>\n<p>{value}</p>\n"
            ),
        }
        self._fires(files, 2, "shared/Widget.svelte")

    def test_go(self) -> None:
        files = {
            "go.mod": "module example.com/proj\n\ngo 1.21\n",
            "app/main.go": "package app\n\nfunc Run() int { return 1 }\n",
            "shared/util.go": (
                'package shared\n\nimport "example.com/proj/app"\n\n'
                "func Helper() int { return app.Run() }\n"
            ),
        }
        self._fires(files, 3, "shared/util.go")

    def test_rust(self) -> None:
        self.layers = '"src/app", "src/shared"'
        files = {
            "src/lib.rs": "pub mod app;\npub mod shared;\n",
            "src/app/mod.rs": "pub fn run() -> i32 {\n    1\n}\n",
            "src/shared/mod.rs": (
                "use crate::app::run;\n\npub fn helper() -> i32 {\n    run()\n}\n"
            ),
        }
        self._fires(files, 1, "src/shared/mod.rs")

    def test_swift_module_named_folders(self) -> None:
        self.layers = '"Sources/App", "Sources/Shared"'
        files = {
            "Sources/App/Main.swift": "public func run() -> Int {\n    return 1\n}\n",
            "Sources/Shared/Util.swift": (
                "import App\n\npublic func helper() -> Int {\n    return run()\n}\n"
            ),
        }
        self._fires(files, 1, "Sources/Shared/Util.swift")

    def test_unresolved_imports_are_skipped(self) -> None:
        files = {
            "app/main.py": "def run():\n    return 1\n",
            "shared/util.py": "import requests\nfrom nowhere.deep import thing\n",
        }
        self._fires_nothing(files)

    def _fires_nothing(self, files: dict[str, str]) -> None:
        self.assertEqual(_layer(_check({"topdown.toml": LAYERS, **files})), [])


class FolderPrefixTests(unittest.TestCase):
    """A layer folder `app` covers `app/...` only, never the sibling folder `application/...`."""

    def test_sibling_folder_starting_with_the_layer_name_is_in_no_layer(self) -> None:
        files = {
            "topdown.toml": LAYERS,
            "app/__init__.py": "",
            "application/__init__.py": "",
            "shared/__init__.py": "",
            "app/main.py": "def run():\n    return 1\n",
            "application/x.py": "from app.main import run\n\n\ndef thing():\n    return run()\n",
            "shared/util.py": PY_SHARED_CLEAN,
        }
        self.assertEqual(_check(files), [])

    def test_lower_layer_importing_a_sibling_folder_is_clean(self) -> None:
        files = {
            "topdown.toml": LAYERS,
            "app/__init__.py": "",
            "application/__init__.py": "",
            "shared/__init__.py": "",
            "app/main.py": "def run():\n    return 1\n",
            "application/x.py": "def thing():\n    return 1\n",
            "shared/util.py": (
                "from application.x import thing\n\n\ndef helper():\n    return thing()\n"
            ),
        }
        self.assertEqual(_check(files), [])


class ForbidFolderPrefixTests(unittest.TestCase):
    CONFIG = 'require_tier_tags = false\n[[boundaries.forbid]]\nfrom = "app"\nto = "shared"\n'
    FILES = {
        "app/__init__.py": "",
        "application/__init__.py": "",
        "shared/__init__.py": "",
        "shared/util.py": PY_SHARED_CLEAN,
    }
    IMPORTS_SHARED = "from shared.util import helper\n\n\ndef thing():\n    return helper()\n"

    def test_forbid_from_app_does_not_cover_the_sibling_application_folder(self) -> None:
        files = {
            "topdown.toml": self.CONFIG,
            **self.FILES,
            "application/x.py": self.IMPORTS_SHARED,
        }
        self.assertEqual(_check(files), [])

    def test_forbid_from_app_still_covers_files_under_app(self) -> None:
        files = {
            "topdown.toml": self.CONFIG,
            **self.FILES,
            "app/x.py": self.IMPORTS_SHARED,
        }
        self.assertEqual(_check(files), [("app/x.py", 1, "layer-import", "warn")])


if __name__ == "__main__":
    unittest.main()
