// Full-path check: a second repo takes this one, at its last commit, as a git dependency.
import { expect, test } from "bun:test";
import { execFileSync, spawnSync } from "node:child_process";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { devDependencies } from "../../package.json";

const AGENTS = `${import.meta.dirname}/../..`;

test("a repo naming this one at a commit has the library after bun install, for a script with no extension to run and to be type-checked against", () => {
  const repo = mkdtempSync(`${tmpdir()}/dependent-`);
  const run = (command: string, ...args: string[]) => execFileSync(command, args, { cwd: repo, encoding: "utf8" });
  const manifest = (dependencies: Record<string, string>) => writeFileSync(`${repo}/package.json`, JSON.stringify({ dependencies, devDependencies }));
  try {
    manifest({});
    if (spawnSync(process.execPath, ["install", "--offline"], { cwd: repo }).status !== 0) run(process.execPath, "install");
    const commit = execFileSync("git", ["-C", AGENTS, "rev-parse", "HEAD"], { encoding: "utf8" }).trim();
    manifest({ "@maxwolf-01/agents": `git+file://${execFileSync("git", ["-C", AGENTS, "rev-parse", "--show-toplevel"], { encoding: "utf8" }).trim()}#${commit}` });
    writeFileSync(`${repo}/tsconfig.json`, JSON.stringify({ extends: "@maxwolf-01/agents/tsconfig.json", include: ["bin"] }));
    mkdirSync(`${repo}/bin`);
    writeFileSync(`${repo}/bin/greet`, `#!/usr/bin/env bun
import { cli, pos, str } from "@maxwolf-01/agents/cli";
await cli({ name: "greet", help: "Greet someone.", args: { who: pos(str("whom.")) }, run: ({ who }, io) => io.print(\`hello \${who}\`) });
`);
    // A cache of its own: bun keeps a clone of every repo and a checkout of every commit it installs.
    execFileSync(process.execPath, ["install"], { cwd: repo, env: { ...process.env, BUN_INSTALL_CACHE_DIR: `${repo}/.cache` } });
    expect(run(process.execPath, "bin/greet", "max")).toBe("hello max\n");
    run(process.execPath, "node_modules/@maxwolf-01/agents/tools/typecheck_scripts");
    writeFileSync(`${repo}/bin/greet`, '#!/usr/bin/env bun\nimport { int } from "@maxwolf-01/agents/cli";\nint(3);\n');
    const misused = spawnSync(process.execPath, ["node_modules/@maxwolf-01/agents/tools/typecheck_scripts"], { cwd: repo, encoding: "utf8" });
    expect(misused.stdout).toStartWith("bin/greet(3,5): error TS2345: ");
  } finally {
    rmSync(repo, { recursive: true });
  }
}, 60_000);
