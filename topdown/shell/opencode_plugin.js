// Topdown for OpenCode, written by `topdown setup`. Do not edit: setup overwrites this file.
// OpenCode 2 calls setup(); OpenCode 1 calls server(). Both run the same `topdown hook` commands.
import { spawn } from "node:child_process"
import { existsSync } from "node:fs"
import path from "node:path"

const DIGEST = true
const HOOK_TIMEOUT_MS = 30000
const EXIT_BLOCK = 2
const EDIT_TOOLS = new Set(["edit", "write", "patch", "apply_patch", "multiedit"])
const PATCH_FILE = /^\*\*\* (?:Add File|Update File|Delete File|Move to): (.+)$/gm
const NOT_SENT = "topdown: OpenCode did not take the end-of-turn findings"
const ASK_A_HUMAN = "A human must do this step: tell the user what to run and why."

export default { id: "topdown", setup, server }

// [L0] OpenCode 2: Register Hooks On The Plugin Context
async function setup(ctx) {
  const directory = ctx.location.directory
  const parentOf = async (sessionID) => (await ctx.session.get({ sessionID })).parentID
  const bridge = createBridge(directory, parentOf)
  const asked = new Map()
  await ctx.tool.hook("execute.before", async (event) => {
    const reason = await bridge.guardReason(event.tool, event.input)
    if (reason) {
      asked.set(event.id, reason)
    }
  })
  await ctx.permission.hook("evaluate", (event) => {
    const reason = asked.get(event.source?.id)
    if (!reason || event.effect !== "allow") {
      return
    }
    event.effect = "ask"
    event.message = reason
  })
  await ctx.tool.hook("execute.after", async (event) => {
    asked.delete(event.id)
    if (event.status !== "completed") {
      return
    }
    const report = await bridge.editReport(event.tool, event.input, event.sessionID)
    if (report) {
      event.result = { ...event.result, content: withText(event.result, report) }
    }
  })
  await ctx.session.hook("experimental.idle", async ({ sessionID }) => {
    const text = await bridge.stopReport(sessionID)
    if (!text) {
      return
    }
    const sent = await settled(() => ctx.session.synthetic({ sessionID, text }))
    if (sent.error) {
      console.error(`${NOT_SENT}: ${sent.error}`)
    }
  })
  await ctx.session.hook("prompt", ({ sessionID }) => bridge.userSpoke(sessionID))
  await ctx.session.hook("context", async (event) => {
    const digest = await bridge.digest()
    if (digest) {
      event.system.push({ type: "text", text: digest })
    }
  })
}

// [L0] OpenCode 1: Return The Hook Table
async function server({ client, directory }) {
  const parentOf = async (id) => (await client.session.get({ path: { id } })).data?.parentID
  const bridge = createBridge(directory, parentOf)
  const turns = { interrupted: new Set(), prompted: new Set() }
  return {
    "tool.execute.before": async ({ tool }, { args }) => {
      const reason = await bridge.guardReason(tool, args)
      if (reason) {
        throw new Error(`${reason} ${ASK_A_HUMAN}`)
      }
    },
    "tool.execute.after": async ({ tool, args, sessionID }, output) => {
      const report = await bridge.editReport(tool, args, sessionID)
      if (report) {
        output.output = `${output.output}\n\n${report}`
      }
    },
    "chat.message": async ({ sessionID }, { parts }) => {
      if (parts.some((part) => turns.prompted.has(part.text))) {
        return
      }
      turns.interrupted.delete(sessionID)
      bridge.userSpoke(sessionID)
    },
    "experimental.chat.system.transform": async (_input, output) => {
      const digest = await bridge.digest()
      if (digest) {
        output.system.push(digest)
      }
    },
    event: async ({ event }) => endOfTurnV1(event, { client, bridge, turns }),
  }
}

// [L1] OpenCode 1: Run The End-Of-Turn Check When A Session Goes Idle (Not After An Interrupt)
async function endOfTurnV1(event, { client, bridge, turns }) {
  const sessionID = event.properties?.sessionID
  const aborted = event.properties?.error?.name === "MessageAbortedError"
  if (event.type === "session.error" && aborted) {
    turns.interrupted.add(sessionID)
  }
  if (event.type !== "session.idle" || turns.interrupted.delete(sessionID)) {
    return
  }
  const text = await bridge.stopReport(sessionID)
  if (!text) {
    return
  }
  turns.prompted.add(text)
  const body = { parts: [{ type: "text", text }] }
  const sent = await settled(() => client.session.promptAsync({ path: { id: sessionID }, body }))
  if (sent.error) {
    console.error(`${NOT_SENT}: ${sent.error}`)
  }
}

// [L1] The Checks Both Versions Share, Bound To One Project Folder
function createBridge(directory, parentOf) {
  const roots = new Map()
  const blocked = new Set()
  let digestText
  const rootOf = async (sessionID) => {
    if (!roots.has(sessionID)) {
      roots.set(sessionID, await rootSession(sessionID, parentOf))
    }
    return roots.get(sessionID)
  }
  return {
    guardReason: (tool, input) => guardReason(directory, tool, input),
    userSpoke: (sessionID) => {
      blocked.delete(sessionID)
    },
    // Why: a subagent's edits belong to the main session, whose Stop check must see them.
    editReport: async (tool, input, sessionID) => {
      if (!EDIT_TOOLS.has(tool)) {
        return ""
      }
      return editReport(directory, editedFiles(directory, input), await rootOf(sessionID))
    },
    stopReport: async (sessionID) => {
      if ((await rootOf(sessionID)) !== sessionID) {
        return ""
      }
      const retry = blocked.delete(sessionID)
      const text = await stopReport(directory, sessionID, retry)
      if (retry || !text) {
        return ""
      }
      blocked.add(sessionID)
      return text
    },
    digest: async () => {
      if (DIGEST && digestText === undefined) {
        digestText = await readDigest(directory)
      }
      return digestText
    },
  }
}

// [L2] The Main Session Above A Subagent Session (Itself When It Has No Parent)
async function rootSession(sessionID, parentOf) {
  let current = sessionID
  let parent = await settled(() => parentOf(current))
  while (parent.value) {
    current = parent.value
    parent = await settled(() => parentOf(current))
  }
  return current
}

// [L2] Why A Human Must Approve This Tool Call ("" When They Need Not)
async function guardReason(directory, tool, input) {
  const command = input?.command
  const files = EDIT_TOOLS.has(tool) ? editedFiles(directory, input) : []
  const targets = files.map((file) => ({ file_path: file }))
  if (typeof command === "string") {
    targets.push({ command })
  }
  const cwd = path.resolve(directory, input?.workdir ?? "")
  for (const toolInput of targets) {
    const result = await runTopdown(["hook", "--pre-tool"], { cwd, tool_input: toolInput }, cwd)
    const reason = parsed(result.stdout)?.hookSpecificOutput?.permissionDecisionReason
    if (reason) {
      return reason
    }
  }
  return ""
}

// [L2] Edit-Check Findings For The Files One Tool Call Changed
async function editReport(directory, files, sessionID) {
  const reports = []
  for (const file of files) {
    const payload = {
      hook_event_name: "PostToolUse",
      session_id: sessionID,
      cwd: directory,
      tool_input: { file_path: file },
    }
    const result = await runTopdown(["hook"], payload, directory)
    const note = parsed(result.stdout)?.hookSpecificOutput?.additionalContext
    reports.push(result.code === 0 ? note : failureText(result, path.dirname(file)))
  }
  return reports.filter(Boolean).join("\n\n")
}

// [L2] What The End-Of-Turn Check Wants Fixed ("" Lets The Turn End)
async function stopReport(directory, sessionID, retry) {
  const payload = {
    hook_event_name: "Stop",
    session_id: sessionID,
    cwd: directory,
    stop_hook_active: retry,
  }
  const result = await runTopdown(["hook", "--event", "stop"], payload, directory)
  return result.code === 0 ? "" : failureText(result, directory)
}

// [L2] The Style Digest ("" Where No topdown.toml Governs)
async function readDigest(directory) {
  const args = ["hook", "--event", "session-start"]
  const result = await runTopdown(args, { cwd: directory }, directory)
  return result.code === 0 ? result.stdout.trim() : ""
}

// [L3] Absolute Paths An Edit Tool Call Names
function editedFiles(directory, input) {
  const named = [input?.filePath ?? input?.path]
  if (typeof input?.patchText === "string") {
    const patchText = input.patchText.replaceAll("\r\n", "\n")
    named.push(...[...patchText.matchAll(PATCH_FILE)].map((match) => match[1].trim()))
  }
  const files = named.filter((file) => typeof file === "string" && file !== "")
  return [...new Set(files.map((file) => path.resolve(directory, file)))]
}

// [L3] Tool Result Content With One More Text Part
function withText(result, text) {
  const { content, output } = result
  const fallback = typeof output === "string" ? output : JSON.stringify(output ?? "")
  const parts = Array.isArray(content) ? content : [{ type: "text", text: content ?? fallback }]
  return [...parts, { type: "text", text }]
}

// [L3] A Block's Report, Or A Named Failure Where Topdown Governs The Folder
function failureText(result, folder) {
  if (result.code === EXIT_BLOCK) {
    return result.stderr.trim()
  }
  let current = folder
  while (!existsSync(path.join(current, "topdown.toml"))) {
    if (current === path.dirname(current)) {
      return ""
    }
    current = path.dirname(current)
  }
  const why = result.stderr.trim().split("\n").at(-1)
  return `Topdown could not run (${why}); this change is unchecked. Run \`topdown doctor\`.`
}

// [L3] Parse JSON Output (Undefined When It Is Not JSON)
function parsed(text) {
  try {
    return JSON.parse(text)
  } catch (error) {
    if (error instanceof SyntaxError) {
      return undefined
    }
    throw error
  }
}

// [L3] A Host Call As A Value Or An Error, So Its Failure Cannot Crash The Session
async function settled(call) {
  try {
    return { value: await call() }
  } catch (error) {
    return { error }
  }
}

// [L3] Run `topdown` With A JSON Payload; Never Rejects (Code -1 Means It Could Not Run)
function runTopdown(args, payload, cwd) {
  return new Promise((resolve) => {
    const child = spawn("topdown", args, { cwd, timeout: HOOK_TIMEOUT_MS })
    const seen = { stdout: "", stderr: "" }
    child.stdout.on("data", (chunk) => (seen.stdout += chunk))
    child.stderr.on("data", (chunk) => (seen.stderr += chunk))
    child.stdin.on("error", (error) => (seen.stderr += error.message))
    child.on("error", (error) => resolve({ ...seen, code: -1, stderr: error.message }))
    child.on("close", (code, signal) => {
      const stderr = signal ? `${seen.stderr}\nstopped by ${signal}` : seen.stderr
      resolve({ stdout: seen.stdout, stderr, code: code ?? -1 })
    })
    child.stdin.end(JSON.stringify(payload))
  })
}
