"""The OpenCode plugin, run under Node against fake V1 and V2 hosts and the real `topdown` CLI."""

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
# Fake hosts. V1 calls server() and its hooks; V2 calls setup(ctx), which registers hooks.
HOST = """
import plugin from "./topdown.mjs"
const dir = process.argv[2]
const parents = { child: "main" }
const sent = []
const v1Client = { session: {
  get: async ({ path }) => ({ data: { id: path.id, parentID: parents[path.id] } }),
  promptAsync: async (call) => { sent.push({ id: call.path.id, text: call.body.parts[0].text }) },
} }
const v1 = async () => plugin.server({ client: v1Client, directory: dir, worktree: dir })
const v2 = async () => {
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
const after = (tool, args, sessionID = "main") => ({ tool, sessionID, callID: "1", args })
const appArgs = { filePath: "app.py" }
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

    def write_bad(self) -> None:
        (self.repo / "app.py").write_text(BAD, "utf-8")

    def test_v1_edit_findings_reach_the_model(self) -> None:
        self.write_bad()
        (out,) = self.run_host("""
const hooks = await v1()
const output = { title: "", output: "Edit applied", metadata: {} }
await hooks["tool.execute.after"](after("edit", { filePath: dir + "/app.py" }), output)
show(output.output)
""")
        self.assertTrue(str(out).startswith("Edit applied"))
        self.assertIn("CANON-05", str(out))

    def test_v1_clean_edit_and_other_tools_stay_untouched(self) -> None:
        out = self.run_host("""
const hooks = await v1()
for (const tool of ["edit", "read"]) {
  const output = { title: "", output: "ok", metadata: {} }
  await hooks["tool.execute.after"](after(tool, appArgs), output)
  show(output.output)
}
""")
        self.assertEqual(out, ["ok", "ok"])

    def test_v1_patch_checks_every_file_it_names(self) -> None:
        self.write_bad()
        (out,) = self.run_host("""
const hooks = await v1()
const output = { title: "", output: "patched", metadata: {} }
const patchText = "*** Add File: none.txt\\n+x\\n*** Update File: app.py\\n@@"
await hooks["tool.execute.after"](after("apply_patch", { patchText }), output)
show(output.output)
""")
        self.assertIn("CANON-05", str(out))

    def test_v1_stop_reprompts_once_then_lets_the_turn_end(self) -> None:
        self.write_bad()
        (out,) = self.run_host("""
const hooks = await v1()
const idle = { event: { type: "session.idle", properties: { sessionID: "main" } } }
await hooks.event(idle)
await hooks.event(idle)
show(sent)
""")
        assert isinstance(out, list)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["id"], "main")
        self.assertIn("CANON-05", out[0]["text"])

    def test_v1_a_new_user_message_arms_the_stop_check_again(self) -> None:
        self.write_bad()
        (out,) = self.run_host("""
const hooks = await v1()
const idle = { event: { type: "session.idle", properties: { sessionID: "main" } } }
await hooks.event(idle)
const parts = [{ type: "text", text: "now do more" }]
await hooks["chat.message"]({ sessionID: "main" }, { parts })
await hooks.event(idle)
show(sent.length)
""")
        self.assertEqual(out, 2)

    def test_v1_our_own_prompt_does_not_arm_it_again(self) -> None:
        self.write_bad()
        (out,) = self.run_host("""
const hooks = await v1()
const idle = { event: { type: "session.idle", properties: { sessionID: "main" } } }
await hooks.event(idle)
const parts = [{ type: "text", text: sent[0].text }]
await hooks["chat.message"]({ sessionID: "main" }, { parts })
await hooks.event(idle)
show(sent.length)
""")
        self.assertEqual(out, 1)

    def test_v1_subagents_and_interrupted_turns_are_not_reprompted(self) -> None:
        self.write_bad()
        (out,) = self.run_host("""
const hooks = await v1()
const say = (type, properties) => hooks.event({ event: { type, properties } })
await say("session.idle", { sessionID: "child" })
await say("session.error", { sessionID: "main", error: { name: "MessageAbortedError" } })
await say("session.idle", { sessionID: "main" })
show(sent)
""")
        self.assertEqual(out, [])

    def test_v1_guarded_commands_and_hook_edits_are_refused(self) -> None:
        out = self.run_host("""
const hooks = await v1()
const attempt = async (tool, args) => {
  try {
    await hooks["tool.execute.before"](after(tool), { args })
    show("ran")
  }
  catch (error) { show(error.message) }
}
await attempt("bash", { command: "topdown trust" })
await attempt("edit", { filePath: ".opencode/plugins/topdown.js" })
await attempt("apply_patch", { patchText: "*** Delete File: .opencode/plugins/topdown.js" })
await attempt("bash", { command: "ls" })
await attempt("read", { filePath: ".opencode/plugins/topdown.js" })
""")
        self.assertIn("topdown trust", str(out[0]))
        self.assertIn("human", str(out[0]))
        self.assertIn("hooks", str(out[1]))
        self.assertIn("hooks", str(out[2]))
        self.assertEqual(out[3:], ["ran", "ran"])

    def test_v1_digest_joins_the_system_prompt_only_where_topdown_governs(self) -> None:
        script = """
const hooks = await v1()
const output = { system: ["base"] }
await hooks["experimental.chat.system.transform"]({ sessionID: "main" }, output)
show(output.system)
"""
        (governed,) = self.run_host(script)
        assert isinstance(governed, list)
        self.assertEqual(len(governed), 2)
        self.assertIn("topdown check --outline", governed[1])
        (self.repo / "topdown.toml").unlink()
        self.assertEqual(self.run_host(script), [["base"]])

    def test_v2_edit_findings_reach_the_model(self) -> None:
        self.write_bad()
        out = self.run_host("""
const hooks = await v2()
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

    def test_v2_idle_reprompts_once_and_a_user_prompt_arms_it_again(self) -> None:
        self.write_bad()
        out = self.run_host("""
const hooks = await v2()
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

    def test_v2_guarded_calls_ask_and_a_deny_stays_a_deny(self) -> None:
        out = self.run_host("""
const hooks = await v2()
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
""")
        self.assertEqual(out, ["ask", "deny", "allow", "ask"])

    def test_v2_digest_joins_the_context(self) -> None:
        (out,) = self.run_host("""
const hooks = await v2()
const event = { sessionID: "main", system: [] }
await hooks["session.context"](event)
show(event.system)
""")
        assert isinstance(out, list)
        self.assertEqual(out[0]["type"], "text")
        self.assertIn("topdown check --outline", out[0]["text"])

    def test_a_subagents_edit_counts_for_the_main_session(self) -> None:
        self.write_bad()
        self.run_host("""
const hooks = await v1()
const output = { title: "", output: "", metadata: {} }
await hooks["tool.execute.after"](after("write", appArgs, "child"), output)
""")
        log = (self.repo / ".topdown/events.jsonl").read_text("utf-8")
        self.assertIn('"main"', log)
        self.assertNotIn('"child"', log)

    def test_a_missing_cli_is_named_in_a_governed_repo_and_silent_elsewhere(self) -> None:
        self.env["PATH"] = str(self.base / "nothing")
        script = """
const hooks = await v1()
const output = { title: "", output: "ok", metadata: {} }
await hooks["tool.execute.after"](after("edit", appArgs), output)
await hooks.event({ event: { type: "session.idle", properties: { sessionID: "main" } } })
show([output.output, sent.length])
"""
        ((text, prompts),) = self.run_host(script)  # type: ignore[misc]
        self.assertIn("could not run", text)
        self.assertEqual(prompts, 1)
        (self.repo / "topdown.toml").unlink()
        self.assertEqual(self.run_host(script), [["ok", 0]])


if __name__ == "__main__":
    unittest.main()
