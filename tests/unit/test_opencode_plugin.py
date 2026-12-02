"""The OpenCode plugin, run under Node against a fake OpenCode 2 host and the real `topdown` CLI."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from topdown.shell.opencode_plugin import build_opencode_plugin

REPO = Path(__file__).resolve().parents[2]
NODE = shutil.which("node")
GOOD = "def add_totals(first: int, second: int) -> int:\n    return first + second\n"
BAD = GOOD + (
    "\n\ndef pick(first: int) -> int:\n    for one in range(first):\n        if one:\n"
    "            while first:\n                if one > 2:\n"
    "                    for two in range(3):\n"
    "                        print(two)\n    return first\n"
)
# Fake host: OpenCode 2 calls setup(ctx), which registers hooks.
HOST = """
import plugin from "./topdown.mjs"
const dir = process.argv[2]
const parents = { child: "main" }
const sent = []
const host = async () => {
  const hooks = {}
  const on = (domain) => async (name, callback) => {
    hooks[`${domain}.${name}`] = callback
    return { dispose: async () => {} }
  }
  await plugin.setup({
    location: { directory: dir },
    tool: { hook: on("tool") },
    permission: { hook: on("permission") },
    session: {
      hook: on("session"),
      get: async ({ sessionID }) => ({ id: sessionID, parentID: parents[sessionID] }),
      synthetic: async (call) => { sent.push({ id: call.sessionID, text: call.text }) },
    },
  })
  return hooks
}
const editCall = (id, input, sessionID = "main") =>
  ({ tool: "edit", sessionID, id, input, status: "completed", result: { content: "ok" } })
const show = (value) => console.log(JSON.stringify(value))
"""


@unittest.skipIf(NODE is None, "node is not installed")
class OpencodePluginTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        self.repo = self.base / "repo"
        self.repo.mkdir()
        bin_dir = self.base / "bin"
        bin_dir.mkdir()
        launcher = bin_dir / "topdown"
        launcher.write_text(
            f'#!/bin/sh\nexec "{sys.executable}" -m topdown "$@"\n', encoding="utf-8"
        )
        launcher.chmod(0o755)
        self.env = {
            **os.environ,
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "PYTHONPATH": str(REPO),
        }
        (self.base / "topdown.mjs").write_text(build_opencode_plugin(digest=True), "utf-8")
        (self.repo / "topdown.toml").write_text("", "utf-8")
        (self.repo / "app.py").write_text(GOOD, "utf-8")
        for args in (["init", "-q", "-b", "main"], ["add", "-A"]):
            self.git(*args)
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "start")

    def git(self, *args: str) -> None:
        subprocess.run(["git", "-C", str(self.repo), *args], check=True, capture_output=True)

    def run_host(self, script: str) -> list[object]:
        (self.base / "host.mjs").write_text(HOST + script, "utf-8")
        done = subprocess.run(
            [str(NODE), str(self.base / "host.mjs"), str(self.repo)],
            capture_output=True,
            text=True,
            env=self.env,
            cwd=self.base,
            timeout=120,
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        return [json.loads(line) for line in done.stdout.splitlines()]

    def trust(self) -> None:
        subprocess.run(
            [sys.executable, "-m", "topdown", "trust"],
            check=True,
            capture_output=True,
            cwd=self.repo,
            env=self.env,
        )

    def test_a_clean_turn_ends_without_a_prompt(self) -> None:
        self.trust()
        (out,) = self.run_host("""
const hooks = await host()
await hooks["session.experimental.idle"]({ sessionID: "main", background: [] })
show(sent)
""")
        self.assertEqual(out, [])

    def write_bad(self) -> None:
        (self.repo / "app.py").write_text(BAD, "utf-8")

    def test_edit_findings_reach_the_model(self) -> None:
        self.write_bad()
        out = self.run_host("""
const hooks = await host()
const call = { tool: "edit", sessionID: "main", id: "1", input: { path: "app.py" } }
const parts = [{ type: "text", text: "done" }]
for (const result of [{ content: "done" }, { content: parts }, { output: "done" }]) {
  const event = { ...call, status: "completed", result }
  await hooks["tool.execute.after"](event)
  show(event.result.content)
}
const failed = { ...call, status: "error", error: { message: "no" } }
await hooks["tool.execute.after"](failed)
show(failed.error.message)
""")
        for content in out[:3]:
            assert isinstance(content, list)
            self.assertEqual(content[0], {"type": "text", "text": "done"})
            self.assertIn("CANON-05", content[1]["text"])
        self.assertEqual(out[3], "no")

    def test_idle_reprompts_once_and_a_user_prompt_arms_it_again(self) -> None:
        self.write_bad()
        out = self.run_host("""
const hooks = await host()
const idle = { sessionID: "main", background: [] }
await hooks["session.experimental.idle"](idle)
await hooks["session.experimental.idle"](idle)
show(sent.length)
await hooks["session.prompt"]({ sessionID: "main", prompt: { text: "more" } })
await hooks["session.experimental.idle"](idle)
await hooks["session.experimental.idle"]({ sessionID: "child", background: [] })
show(sent.map((one) => one.id))
""")
        self.assertEqual(out, [1, ["main", "main"]])

    def test_a_repeated_block_changes_only_the_text_of_the_prompt(self) -> None:
        self.write_bad()
        out = self.run_host("""
const hooks = await host()
const idle = { sessionID: "main", background: [] }
await hooks["session.experimental.idle"](idle)
await hooks["session.prompt"]({ sessionID: "main", prompt: { text: "more" } })
await hooks["session.experimental.idle"](idle)
show(sent.map((one) => Object.keys(one).sort()))
show(sent.map((one) => JSON.stringify(one)))
""")
        keys, bodies = out
        assert isinstance(keys, list) and isinstance(bodies, list)
        self.assertEqual(keys[0], keys[1])
        for body in bodies:
            self.assertIn("CANON-05", str(body))

    def test_guarded_calls_ask_and_a_deny_stays_a_deny(self) -> None:
        out = self.run_host("""
const hooks = await host()
const attempt = async (id, tool, input, effect) => {
  await hooks["tool.execute.before"]({ tool, sessionID: "main", id, input })
  const source = { type: "tool", id }
  const event = { sessionID: "main", action: tool, resources: [], source, effect }
  await hooks["permission.evaluate"](event)
  show(event.effect)
}
await attempt("1", "shell", { command: "git push" }, "allow")
await attempt("2", "shell", { command: "git push" }, "deny")
await attempt("3", "shell", { command: "ls" }, "allow")
await attempt("4", "write", { path: ".opencode/plugins/topdown.js" }, "allow")
await attempt("5", "patch", { patchText: "*** Delete File: .opencode/plugins/topdown.js" }, "allow")
await attempt("6", "read", { path: ".opencode/plugins/topdown.js" }, "allow")
""")
        self.assertEqual(out, ["ask", "deny", "allow", "ask", "ask", "allow"])

    def test_digest_joins_the_context_only_where_topdown_governs(self) -> None:
        script = """
const hooks = await host()
const event = { sessionID: "main", system: [] }
await hooks["session.context"](event)
show(event.system)
"""
        (out,) = self.run_host(script)
        assert isinstance(out, list)
        self.assertEqual(out[0]["type"], "text")
        self.assertIn("topdown check --outline", out[0]["text"])
        (self.repo / "topdown.toml").unlink()
        self.assertEqual(self.run_host(script), [[]])

    def test_patch_checks_every_file_it_names(self) -> None:
        self.write_bad()
        (out,) = self.run_host("""
const hooks = await host()
const patchText = "*** Add File: none.txt\\n+x\\n*** Update File: app.py\\n@@"
const event = { ...editCall("1", { patchText }), tool: "patch" }
await hooks["tool.execute.after"](event)
show(event.result.content)
""")
        self.assertIn("CANON-05", str(out))

    def test_clean_edit_and_other_tools_stay_untouched(self) -> None:
        out = self.run_host("""
const hooks = await host()
for (const tool of ["edit", "read"]) {
  const event = { ...editCall("1", { path: "app.py" }), tool }
  await hooks["tool.execute.after"](event)
  show(event.result.content)
}
""")
        self.assertEqual(out, ["ok", "ok"])

    def test_a_read_of_a_bad_file_is_not_checked(self) -> None:
        self.write_bad()
        (out,) = self.run_host("""
const hooks = await host()
const event = { ...editCall("1", { path: "app.py" }), tool: "read" }
await hooks["tool.execute.after"](event)
show(event.result.content)
""")
        self.assertEqual(out, "ok")

    def test_a_subagents_edit_counts_for_the_main_session(self) -> None:
        self.write_bad()
        self.run_host("""
const hooks = await host()
await hooks["tool.execute.after"](editCall("1", { path: "app.py" }, "child"))
""")
        log = (self.repo / ".topdown/events.jsonl").read_text("utf-8")
        self.assertIn('"main"', log)
        self.assertNotIn('"child"', log)

    def test_a_missing_cli_is_named_in_a_governed_repo_and_silent_elsewhere(self) -> None:
        self.env["PATH"] = str(self.base / "nothing")
        script = """
const hooks = await host()
const event = editCall("1", { path: "app.py" })
await hooks["tool.execute.after"](event)
await hooks["session.experimental.idle"]({ sessionID: "main", background: [] })
show([event.result.content, sent.length])
"""
        ((content, prompts),) = self.run_host(script)  # type: ignore[misc]
        self.assertIn("could not run", content[1]["text"])
        self.assertEqual(prompts, 1)
        (self.repo / "topdown.toml").unlink()
        self.assertEqual(self.run_host(script), [["ok", 0]])


if __name__ == "__main__":
    unittest.main()
