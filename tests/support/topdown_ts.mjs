// Runs TS/JS sources through the unified `python -m topdown --json` CLI and returns violations in
// the legacy `{ path, line, rule, message, category, confidence }` shape used by these cases.
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
export const rootDir = path.resolve(here, "..", "..");
const python = process.env.TOPDOWN_PYTHON || process.env.PYTHON || "python";

// The retired Tier-1 TS script did not require tier tags and did not run the dead-private,
// single-char, line-packing, or duplicate-leaf rules; `checkSourceAll` re-enables all but LLM-06.
const NARROW_RULES = ["LLM-03", "LLM-05", "LLM-06", "LLM-08"];
const ALL_RULES = ["LLM-06"];

function configFor(disabled) {
  const rows = disabled.map((rule) => `"${rule}" = false`).join("\n");
  return `[thresholds]\nrequire_tier_tags = false\n\n[rules]\n${rows}\n`;
}

export function runTopdown(args, cwd = rootDir) {
  return spawnSync(python, ["-m", "topdown", ...args], {
    cwd,
    encoding: "utf8",
    env: { ...process.env, PYTHONPATH: rootDir },
  });
}

function check(source, filePath, disabled) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "topdown-ts-case-"));
  try {
    fs.writeFileSync(path.join(dir, "topdown.toml"), configFor(disabled), "utf8");
    const relPath = path.isAbsolute(filePath) ? path.basename(filePath) : filePath;
    const target = path.join(dir, relPath);
    fs.mkdirSync(path.dirname(target), { recursive: true });
    fs.writeFileSync(target, source, "utf8");
    const proc = runTopdown(["--json", relPath], dir);
    // exit 2 with only syntax-error diagnostics still yields a report (partial tree was scanned)
    const syntaxOnly = proc.status === 2 && /syntax error in/.test(proc.stderr);
    if (proc.status !== 0 && proc.status !== 1 && !syntaxOnly) {
      throw new Error(`topdown exited ${proc.status}: ${proc.stderr}`);
    }
    return JSON.parse(proc.stdout).violations;
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
}

export function checkSource(source, filePath) {
  return check(source, filePath, NARROW_RULES);
}

export function checkSourceAll(source, filePath) {
  return check(source, filePath, ALL_RULES);
}

export const checkSourceWithAst = (source, filePath) => checkSource(source, filePath);
export async function loadTypeScript() {
  return {};
}
