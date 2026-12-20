// Fails if the committed API contract is stale: regenerates the OpenAPI schema and the
// TypeScript types into a temporary directory and compares them with the committed files.
// Run with `pnpm run api:check` (part of `pnpm run check`); fix with `pnpm run api:types`.
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";

const root = resolve(import.meta.dirname, "..");
const committed = join(root, "frontend", "src", "lib", "api");
const scratch = mkdtempSync(join(tmpdir(), "ledgerlens-api-"));
const shell = process.platform === "win32";
const run = (command, args, cwd) => execFileSync(command, args, { cwd, stdio: "inherit", shell });
const normalise = (path) => readFileSync(path, "utf8").replace(/\r\n/g, "\n");

try {
  run("uv", ["run", "python", "-I", "-m", "ledgerlens.api.export_openapi", join(scratch, "openapi.json")], join(root, "backend"));
  run("pnpm", ["exec", "openapi-typescript", join(scratch, "openapi.json"), "-o", join(scratch, "schema.d.ts")], join(root, "frontend"));
  const stale = ["openapi.json", "schema.d.ts"].filter(
    (name) => normalise(join(scratch, name)) !== normalise(join(committed, name)),
  );
  if (stale.length > 0) {
    console.error(`API contract is stale: ${stale.join(", ")}. Run \`pnpm run api:types\` and commit the result.`);
    process.exit(1);
  }
  console.log("API contract is up to date (openapi.json, schema.d.ts).");
} finally {
  rmSync(scratch, { recursive: true, force: true });
}
