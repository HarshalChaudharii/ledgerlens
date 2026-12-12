// Reports whether the local toolchain needed for LedgerLens is installed.
// Read-only: it never downloads Python, creates a venv, or installs dependencies.
import { execSync } from "node:child_process";

const tools = [
  ["node", "node --version", true],
  ["pnpm", "pnpm --version", true],
  ["uv", "uv --version", true],
  // `uv python find` only looks up an installed interpreter matching backend/.python-version.
  // If it fails while uv is present, run `uv python install` (or `pnpm run setup`).
  ["python 3.13", "uv python find --directory backend", true],
  ["git", "git --version", true],
  ["docker", "docker --version", false],
  ["docker compose", "docker compose version", false],
  ["claude", "claude --version", false],
  ["codex", "codex --version", false],
];

let missingRequired = false;
for (const [name, cmd, required] of tools) {
  try {
    const out = execSync(cmd, { stdio: ["ignore", "pipe", "ignore"] })
      .toString()
      .trim()
      .split("\n")[0];
    console.log(`ok       ${name.padEnd(16)} ${out}`);
  } catch {
    const tag = required ? "MISSING " : "absent  ";
    console.log(`${tag} ${name.padEnd(16)} ${required ? "(required)" : "(optional)"}`);
    if (required) missingRequired = true;
  }
}
process.exit(missingRequired ? 1 : 0);
