"""Tests for Mechanical Cross-Boundary X-Ray (`topdown.core.report.xray` and `topdown --xray`)."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from topdown.core.ir.builder import build_parsed_file  # noqa: E402
from topdown.core.report.xray import PURE_LINE, format_xray_text, xray_payload  # noqa: E402


def xray_source(
    source: str, file_path: str, *, extra_io_imports: tuple[str, ...] = ()
) -> dict[str, object]:
    parsed = build_parsed_file(source, file_path, f"/abs/{file_path}")
    assert not parsed.parse_errors, parsed.parse_errors
    return xray_payload(parsed, extra_io_imports=extra_io_imports)


XRAY_TS_REPRO = (
    "// [L0] Entry\n"
    "export async function entry(): Promise<void> {\n"
    "  await new Loader().load();\n"
    "}\n"
    "export class Loader {\n"
    "  // [L0] Load\n"
    "  async load(): Promise<string> {\n"
    '    const r = await fetch("x");\n'
    "    return this.clean(await r.text());\n"
    "  }\n"
    "  // [L1] Clean\n"
    "  clean(s: string): string { return s.trim(); }\n"
    "}\n"
)
XRAY_PY_ASYNC_CLASS = (
    "import asyncio\n\n\nclass Fetcher:\n"
    "    async def load(self) -> int:\n"
    "        await asyncio.sleep(1)\n"
    "        return 1\n"
)
XRAY_SVELTE_TS_CLASS = (
    "export class Counter {\n"
    "  count = 0;\n"
    "  // [L0] Bump\n"
    "  async bump(): Promise<void> {\n"
    "    await this.save();\n"
    "  }\n"
    "  // [L1] Save\n"
    '  async save(): Promise<void> { await fetch("x"); }\n'
    "}\n"
)


HAS_TREE_SITTER = (
    importlib.util.find_spec("tree_sitter") is not None
    and importlib.util.find_spec("tree_sitter_language_pack") is not None
)


@unittest.skipUnless(HAS_TREE_SITTER, "Optional tree-sitter engine dependencies not installed")
class TestEngineXray(unittest.TestCase):
    def test_python_xray_signals_scope_and_extra_io_imports(self) -> None:
        py_source = (
            "import httpx\n"
            "import custom_sdk\n"
            "from pathlib import Path\n\n"
            "# [entry] Orchestrator\n"
            "async def fetch_data(endpoint: str) -> str:\n"
            "    try:\n"
            "        response = await client.get(endpoint)\n"
            '        mod = importlib.import_module("plugin")\n'
            '        dyn = __import__("legacy")\n'
            '        method = getattr(mod, "run")()\n'
            "    except ValueError:\n"
            "        return endpoint\n"
            "    finally:\n"
            "        cleanup()\n"
            "    def nested_inner() -> None:\n"
            '        getattr(mod, "ignored")\n'
            "    class NestedBox:\n"
            "        async def nested_method(self) -> None:\n"
            "            await never_counted()\n"
            "    return str(Path(response))\n\n"
            "# Pure leaf\n"
            "def pure_helper(amount_cents: int) -> int:\n"
            "    return amount_cents + 50\n\n"
            'boot_hook = getattr(custom_sdk, "init")\n'
        )
        default_xray = xray_source(py_source, "service.py")
        self.assertEqual(default_xray["path"], "service.py")
        self.assertEqual(
            default_xray["imports"],
            [
                {"line": 1, "target": "httpx", "is_io_default": True},
                {"line": 2, "target": "custom_sdk", "is_io_default": False},
                {"line": 3, "target": "pathlib", "is_io_default": True},
            ],
        )
        extra_xray = xray_source(py_source, "service.py", extra_io_imports=("custom_sdk",))
        self.assertTrue(extra_xray["imports"][1]["is_io_default"])

        functions = default_xray["functions"]
        self.assertEqual(
            [fn_entry["name"] for fn_entry in functions], ["fetch_data", "pure_helper"]
        )
        fetch_fn, pure_fn = functions[0], functions[1]
        self.assertEqual(fetch_fn["declared_tier"], "L0")
        self.assertTrue(fetch_fn["is_async"])
        self.assertEqual(fetch_fn["await_lines"], [8])
        self.assertEqual(
            fetch_fn["error_sites"],
            [
                {"line": 7, "kind": "try"},
                {"line": 12, "kind": "except"},
                {"line": 14, "kind": "finally"},
            ],
        )
        self.assertEqual(
            fetch_fn["unknown_edges"],
            [
                {"line": 9, "kind": "dynamic-edge", "detail": "importlib.import_module"},
                {"line": 10, "kind": "dynamic-edge", "detail": "__import__"},
                {"line": 11, "kind": "dynamic-edge", "detail": "getattr"},
            ],
        )
        self.assertIsNone(pure_fn["declared_tier"])
        self.assertFalse(pure_fn["is_async"])
        self.assertEqual(pure_fn["await_lines"], [])
        self.assertEqual(pure_fn["error_sites"], [])
        self.assertEqual(pure_fn["unknown_edges"], [])
        self.assertEqual(
            default_xray["module_unknown_edges"],
            [{"line": 27, "kind": "dynamic-edge", "detail": "getattr"}],
        )

    def test_typescript_and_js_xray_signals(self) -> None:
        ts_source = (
            'import fs from "node:fs";\n'
            'import { helper } from "./local";\n\n'
            "// [L0] Async runner\n"
            "export async function runFlow(lookupKey: string): Promise<void> {\n"
            "  try {\n"
            '    await fetch("/api");\n'
            '    const mod = await import("./dyn");\n'
            "    mod[lookupKey]();\n"
            "    setTimeout(() => {}, 10);\n"
            "    setInterval(() => {}, 20);\n"
            "    requestAnimationFrame(() => {});\n"
            '    el.addEventListener("click", () => {});\n'
            '    bus.on("ready", () => {});\n'
            "  } catch (err) {\n"
            "    logError(err);\n"
            "  } finally {\n"
            "    closeHandle();\n"
            "  }\n"
            "  async function innerHidden(): Promise<void> {\n"
            "    await ignoredAwait();\n"
            "  }\n"
            "}\n\n"
            "// [L1] Arrow async\n"
            "export const runArrow = async (): Promise<void> => {\n"
            "  await ping();\n"
            "};\n\n"
            "setTimeout(() => {}, 0);\n"
        )
        ts_xray = xray_source(ts_source, "flow.ts")
        self.assertEqual(
            ts_xray["imports"],
            [
                {"line": 1, "target": "node:fs", "is_io_default": True},
                {"line": 2, "target": "./local", "is_io_default": False},
            ],
        )
        ts_funcs = ts_xray["functions"]
        self.assertEqual([fn_entry["name"] for fn_entry in ts_funcs], ["runFlow", "runArrow"])
        flow_fn = ts_funcs[0]
        self.assertTrue(flow_fn["is_async"])
        self.assertEqual(flow_fn["await_lines"], [7, 8])
        self.assertEqual(
            flow_fn["error_sites"],
            [
                {"line": 6, "kind": "try"},
                {"line": 15, "kind": "catch"},
                {"line": 17, "kind": "finally"},
            ],
        )
        self.assertEqual(
            flow_fn["unknown_edges"],
            [
                {"line": 8, "kind": "dynamic-edge", "detail": "import"},
                {"line": 9, "kind": "dynamic-edge", "detail": "mod[lookupKey]"},
                {"line": 10, "kind": "framework-or-timer-edge", "detail": "setTimeout"},
                {"line": 11, "kind": "framework-or-timer-edge", "detail": "setInterval"},
                {"line": 12, "kind": "framework-or-timer-edge", "detail": "requestAnimationFrame"},
                {"line": 13, "kind": "framework-or-timer-edge", "detail": "el.addEventListener"},
                {"line": 14, "kind": "framework-or-timer-edge", "detail": "bus.on"},
            ],
        )
        self.assertTrue(ts_funcs[1]["is_async"])
        self.assertEqual(ts_funcs[1]["await_lines"], [27])
        self.assertEqual(
            ts_xray["module_unknown_edges"],
            [{"line": 30, "kind": "framework-or-timer-edge", "detail": "setTimeout"}],
        )
        js_xray = xray_source("async function ping() { await fetch('/ok'); }\n", "ping.js")
        self.assertTrue(js_xray["functions"][0]["is_async"])
        self.assertEqual(js_xray["functions"][0]["await_lines"], [1])

    def test_svelte_xray_module_and_instance_scripts(self) -> None:
        svelte_source = (
            '<script module lang="ts">\n'
            '  import axios from "axios";\n'
            "  // [L0] Module loader\n"
            "  export async function loadMeta(): Promise<void> {\n"
            '    await axios.get("/meta");\n'
            "  }\n"
            "</script>\n"
            '<script lang="ts">\n'
            '  import { onMount, onDestroy } from "svelte";\n'
            "  $effect(() => {\n"
            "    trackState();\n"
            "  });\n"
            "  $effect.pre(() => {\n"
            "    measureLayout();\n"
            "  });\n"
            "  onMount(() => {\n"
            '    window.addEventListener("resize", handleResize);\n'
            "  });\n"
            "  onDestroy(() => {});\n"
            "  // [L0] Handler\n"
            "  function handleResize(): void {\n"
            '    el.addEventListener("click", notifyClick);\n'
            "  }\n"
            "</script>\n"
            "<button>Save</button>\n"
        )
        svelte_xray = xray_source(svelte_source, "Widget.svelte")
        self.assertEqual(
            svelte_xray["imports"],
            [
                {"line": 2, "target": "axios", "is_io_default": True},
                {"line": 9, "target": "svelte", "is_io_default": False},
            ],
        )
        sv_funcs = svelte_xray["functions"]
        self.assertEqual([fn_entry["name"] for fn_entry in sv_funcs], ["loadMeta", "handleResize"])
        self.assertEqual([fn_entry["script_kind"] for fn_entry in sv_funcs], ["module", "instance"])
        self.assertTrue(sv_funcs[0]["is_async"])
        self.assertEqual(sv_funcs[0]["await_lines"], [5])
        self.assertFalse(sv_funcs[1]["is_async"])
        self.assertEqual(
            sv_funcs[1]["unknown_edges"],
            [{"line": 22, "kind": "framework-or-timer-edge", "detail": "el.addEventListener"}],
        )
        self.assertEqual(
            svelte_xray["module_unknown_edges"],
            [
                {"line": 10, "kind": "framework-or-timer-edge", "detail": "$effect"},
                {"line": 13, "kind": "framework-or-timer-edge", "detail": "$effect.pre"},
                {"line": 16, "kind": "framework-or-timer-edge", "detail": "onMount"},
                {
                    "line": 17,
                    "kind": "framework-or-timer-edge",
                    "detail": "window.addEventListener",
                },
                {"line": 19, "kind": "framework-or-timer-edge", "detail": "onDestroy"},
            ],
        )
        markup_only = xray_source("<div>static</div>\n", "Static.svelte")
        self.assertEqual(
            markup_only,
            {
                "path": "Static.svelte",
                "imports": [],
                "functions": [],
                "members": [],
                "module_unknown_edges": [],
            },
        )

    def test_rust_and_go_xray_signals(self) -> None:
        rust_source = (
            "use tokio::fs;\n"
            "use std::collections::HashMap;\n\n"
            "// [L0] Job runner\n"
            "pub async fn sync_state() -> Result<(), ()> {\n"
            "    read_disk().await?;\n"
            "    tokio::spawn(async move {});\n"
            "    Ok(())\n"
            "}\n\n"
            "// [L3] Pure calc\n"
            "fn compute_total(amount_cents: i64) -> i64 {\n"
            "    amount_cents + 1\n"
            "}\n"
        )
        rust_xray = xray_source(rust_source, "sync.rs")
        self.assertEqual(
            rust_xray["imports"],
            [
                {"line": 1, "target": "tokio::fs", "is_io_default": True},
                {"line": 2, "target": "std::collections::HashMap", "is_io_default": False},
            ],
        )
        rust_sync = rust_xray["functions"][0]
        self.assertTrue(rust_sync["is_async"])
        self.assertEqual(rust_sync["await_lines"], [6])
        self.assertEqual(rust_sync["error_sites"], [{"line": 6, "kind": "?"}])
        self.assertEqual(
            rust_sync["unknown_edges"],
            [{"line": 7, "kind": "framework-or-timer-edge", "detail": "tokio::spawn"}],
        )
        self.assertFalse(rust_xray["functions"][1]["is_async"])

        go_source = (
            "package worker\n\n"
            'import (\n    "net/http"\n    "strings"\n)\n\n'
            "// [L0] Worker\n"
            "func RunWorker() {\n"
            "    defer func() { _ = recover() }()\n"
            "    go backgroundLoop()\n"
            "}\n"
        )
        go_xray = xray_source(go_source, "worker.go")
        self.assertEqual(
            go_xray["imports"],
            [
                {"line": 4, "target": "net/http", "is_io_default": True},
                {"line": 5, "target": "strings", "is_io_default": False},
            ],
        )
        go_fn = go_xray["functions"][0]
        self.assertFalse(go_fn["is_async"])
        self.assertEqual(go_fn["await_lines"], [])
        self.assertEqual(
            go_fn["error_sites"], [{"line": 10, "kind": "defer"}, {"line": 10, "kind": "recover"}]
        )
        self.assertEqual(
            go_fn["unknown_edges"],
            [{"line": 11, "kind": "concurrent-spawn", "detail": "go routine"}],
        )

    def test_swift_xray_signals(self) -> None:
        swift_source = (
            "import Network\n"
            "import Foundation\n\n"
            "// [L0] Loader\n"
            "func loadRecord() async throws {\n"
            "    defer { releaseLock() }\n"
            "    do {\n"
            "        let cached = try? readCache()\n"
            "        try await fetchRemote(cached)\n"
            "        Task { await bgWork() }\n"
            "        Task.detached { await bgWork() }\n"
            "    } catch {\n"
            "        logFailure(error)\n"
            "    }\n"
            "}\n"
        )
        swift_xray = xray_source(swift_source, "Loader.swift")
        self.assertEqual(
            swift_xray["imports"],
            [
                {"line": 1, "target": "Network", "is_io_default": True},
                {"line": 2, "target": "Foundation", "is_io_default": False},
            ],
        )
        swift_fn = swift_xray["functions"][0]
        self.assertTrue(swift_fn["is_async"])
        self.assertEqual(swift_fn["await_lines"], [9, 10, 11])
        self.assertEqual(
            swift_fn["error_sites"],
            [
                {"line": 6, "kind": "defer"},
                {"line": 7, "kind": "do"},
                {"line": 8, "kind": "try"},
                {"line": 9, "kind": "try"},
                {"line": 12, "kind": "catch"},
            ],
        )
        self.assertEqual(
            swift_fn["unknown_edges"],
            [
                {"line": 10, "kind": "framework-or-timer-edge", "detail": "Task"},
                {"line": 11, "kind": "framework-or-timer-edge", "detail": "Task.detached"},
            ],
        )

    def test_typescript_class_members_in_xray_payload(self) -> None:
        payload = xray_source(XRAY_TS_REPRO, "cls.ts")
        self.assertEqual([row["name"] for row in payload["functions"]], ["entry"])
        load, clean = payload["members"]
        self.assertEqual(
            (load["name"], load["owner"], load["declared_tier"], load["is_async"]),
            ("Loader.load", "Loader", "L0", True),
        )
        self.assertEqual((load["start_line"], load["end_line"]), (7, 10))
        self.assertEqual(load["await_lines"], [8, 9])
        self.assertEqual((clean["name"], clean["owner"]), ("Loader.clean", "Loader"))
        self.assertFalse(clean["is_async"])
        self.assertEqual(clean["await_lines"], [])

    def test_typescript_class_members_in_xray_text(self) -> None:
        text = format_xray_text([xray_source(XRAY_TS_REPRO, "cls.ts")])
        self.assertIn("    [entry] entry (L2-L4) async awaits=[3]", text)
        self.assertIn("    [entry] Loader.load (L7-L10) async awaits=[8, 9]", text)
        self.assertIn("    [-] Loader.clean (L12-L12)", text)
        self.assertLess(text.index("entry (L2-L4)"), text.index("Loader.load (L7-L10)"))

    def test_python_class_async_method_in_xray(self) -> None:
        payload = xray_source(XRAY_PY_ASYNC_CLASS, "fetcher.py")
        self.assertEqual(payload["functions"], [])
        (load,) = payload["members"]
        self.assertEqual((load["name"], load["owner"]), ("Fetcher.load", "Fetcher"))
        self.assertTrue(load["is_async"])
        self.assertEqual(load["await_lines"], [6])

    def test_svelte_ts_class_members_in_xray(self) -> None:
        payload = xray_source(XRAY_SVELTE_TS_CLASS, "counter.svelte.ts")
        bump, save = payload["members"]
        self.assertEqual((bump["name"], bump["await_lines"]), ("Counter.bump", [5]))
        self.assertEqual((save["name"], save["await_lines"]), ("Counter.save", [8]))


@unittest.skipUnless(HAS_TREE_SITTER, "Optional tree-sitter engine dependencies not installed")
class TestCliXray(unittest.TestCase):
    def test_cli_xray_and_outline_list_class_methods(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            source_path = Path(tmp_dir) / "cls.ts"
            source_path.write_text(XRAY_TS_REPRO, encoding="utf-8")
            xray_proc = subprocess.run(
                [sys.executable, "-m", "topdown", "--xray", "--json", str(source_path)],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
            )
            self.assertEqual(xray_proc.returncode, 0, msg=xray_proc.stderr + xray_proc.stdout)
            (file_row,) = json.loads(xray_proc.stdout)["files"]
            self.assertEqual([row["name"] for row in file_row["functions"]], ["entry"])
            self.assertEqual(
                [row["name"] for row in file_row["members"]], ["Loader.load", "Loader.clean"]
            )
            outline_proc = subprocess.run(
                [sys.executable, "-m", "topdown", "--outline", str(source_path)],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
            )
            self.assertEqual(outline_proc.returncode, 0, msg=outline_proc.stderr)
            self.assertIn(
                "  [member] [entry] Loader.load (L7-L10, 4L) -> clean", outline_proc.stdout
            )

    def test_cli_xray_json_and_text_outputs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            (root / "topdown.toml").write_text(
                'exclude_dirs = ["ignored"]\n[boundaries]\nextra_io_imports = ["stripe"]\n',
                encoding="utf-8",
            )
            (root / "ignored").mkdir()
            (root / "ignored" / "skip.py").write_text(
                "def skip() -> int:\n    return 1\n", encoding="utf-8"
            )
            (root / "README.md").write_text("# Docs\n", encoding="utf-8")
            (root / "app.py").write_text(
                "import stripe\n\n# [L0] Entry\nasync def run_job() -> None:\n"
                "    try:\n        await send_ping()\n    except RuntimeError:\n        pass\n",
                encoding="utf-8",
            )
            (root / "pure.py").write_text(
                "# [L3] Clean helper\ndef add_cents(left_val: int, right_val: int) -> int:\n"
                "    return left_val + right_val\n",
                encoding="utf-8",
            )
            (root / "App.svelte").write_text(
                '<script lang="ts">\n  $effect(() => { ping(); });\n'
                "  export function clickSave(): void { setTimeout(() => {}, 10); }\n</script>\n",
                encoding="utf-8",
            )

            json_proc = subprocess.run(
                [sys.executable, "-m", "topdown", "--xray", "--json", str(root)],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
            )
            self.assertEqual(json_proc.returncode, 0, msg=json_proc.stderr + json_proc.stdout)
            payload = json.loads(json_proc.stdout)
            self.assertEqual(payload["backend"], "tree-sitter")
            self.assertNotIn("changed_filter", payload)
            self.assertEqual(payload["coverage"]["files_checked"], 3)
            self.assertEqual(payload["coverage"]["files_partial"], 1)
            self.assertEqual(payload["coverage"]["files_excluded"], 1)
            self.assertEqual(payload["coverage"]["files_unsupported"], 2)
            self.assertIn("async freshness", payload["coverage"]["not_proven"])
            self.assertEqual(len(payload["files"]), 3)
            py_entry = next(entry for entry in payload["files"] if entry["path"].endswith("app.py"))
            self.assertTrue(py_entry["imports"][0]["is_io_default"])

            text_proc = subprocess.run(
                [sys.executable, "-m", "topdown", "--xray", str(root)],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
            )
            self.assertEqual(text_proc.returncode, 0, msg=text_proc.stderr + text_proc.stdout)
            self.assertIn("[io]", text_proc.stdout)
            self.assertIn("async", text_proc.stdout)
            self.assertIn("awaits=", text_proc.stdout)
            self.assertIn("errors=", text_proc.stdout)
            self.assertIn("unknown=", text_proc.stdout)
            self.assertIn("Module unknown:", text_proc.stdout)
            self.assertIn(PURE_LINE.strip(), text_proc.stdout)
            self.assertIn("topdown [tree-sitter]:", text_proc.stderr)
            self.assertNotIn("topdown [tree-sitter]:", text_proc.stdout)

    def test_cli_xray_invalid_combos_and_lazy_import(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            py_file = root / "sample.py"
            py_file.write_text("def ok() -> int:\n    return 1\n", encoding="utf-8")
            bad_svelte = root / "Broken.svelte"
            bad_svelte.write_text('<script lang="ts">\nconst broken = 1;\n', encoding="utf-8")

            for invalid_flags in (["--xray", "--outline"], ["--xray", "--receipt"]):
                bad_proc = subprocess.run(
                    [sys.executable, "-m", "topdown", *invalid_flags, str(py_file)],
                    cwd=str(ROOT_DIR),
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(bad_proc.returncode, 2, msg=invalid_flags)
                self.assertIn("Choose one mode per run", bad_proc.stderr)

            svelte_err_proc = subprocess.run(
                [sys.executable, "-m", "topdown", "--xray", str(bad_svelte)],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
            )
            self.assertEqual(svelte_err_proc.returncode, 2)
            self.assertIn("Broken.svelte", svelte_err_proc.stderr)

        probe = (
            "import sys; sys.modules['tree_sitter_language_pack'] = None; "
            "import topdown.shell.cli as cli; import topdown.core.report.xray as xray; "
            "assert callable(cli.main_entry) and callable(xray.xray_payload)"
        )
        lazy_proc = subprocess.run(
            [sys.executable, "-c", probe],
            cwd=str(ROOT_DIR),
            capture_output=True,
            text=True,
        )
        self.assertEqual(lazy_proc.returncode, 0, msg=lazy_proc.stderr)

    def test_xray_honors_standalone_extra_io_imports_toml(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            (root / "topdown.toml").write_text(
                '[boundaries]\nextra_io_imports = ["stripe"]\n',
                encoding="utf-8",
            )
            (root / "billing.py").write_text(
                "import stripe\n\n"
                "# [L1] Helper importing custom I/O\n"
                "def charge_label(amount_cents: int) -> str:\n"
                '    return f"{amount_cents}"\n',
                encoding="utf-8",
            )

            proc = subprocess.run(
                [sys.executable, "-m", "topdown", "--xray", "--json", str(root)],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr + proc.stdout)
            payload = json.loads(proc.stdout)
            self.assertEqual(len(payload["files"]), 1)
            self.assertEqual(
                payload["files"][0]["imports"],
                [{"line": 1, "target": "stripe", "is_io_default": True}],
            )


if __name__ == "__main__":
    unittest.main()
