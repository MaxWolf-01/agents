import { expect, test } from "bun:test";
import { spawnSync } from "node:child_process";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname } from "node:path";

const TSCONFIG = JSON.stringify({ compilerOptions: { strict: true, noEmit: true, module: "preserve", allowImportingTsExtensions: true, types: [] }, include: ["bin"] });
const PROJECT = { "tsconfig.json": TSCONFIG, "lib/half.ts": "export const half = (n: number) => n / 2;\n" };

function check(files: Record<string, string>) {
  const root = mkdtempSync(`${tmpdir()}/typecheck-scripts-`);
  try {
    for (const [name, text] of Object.entries(files)) {
      mkdirSync(dirname(`${root}/${name}`), { recursive: true });
      writeFileSync(`${root}/${name}`, text);
    }
    const { status, stdout, stderr } = spawnSync(process.execPath, [`${import.meta.dirname}/typecheck_scripts`], { cwd: root, encoding: "utf8" });
    return { status, stdout, stderr };
  } finally {
    rmSync(root, { recursive: true });
  }
}

test("a type error in a bun script with no extension is reported at the script's own path and line", () => {
  const { status, stdout } = check({
    ...PROJECT,
    "bin/broken": '#!/usr/bin/env bun\nimport { half } from "../lib/half.ts";\nconst é = "é"; half("four");\n',
    "bin/sound": '#!/usr/bin/env bun\nimport { half } from "../lib/half.ts";\nhalf(4);\n',
  });
  expect(stdout).toBe("bin/broken(3,21): error TS2345: Argument of type 'string' is not assignable to parameter of type 'number'.\n");
  expect(status).toBe(1);
});

test("a project without an error passes, and names the scripts and .ts files it read and no other file", () => {
  const { status, stdout, stderr } = check({
    ...PROJECT,
    "bin/greet": '#!/usr/bin/env -S bun --silent\nimport { half } from "../lib/half.ts";\nhalf(4);\n',
    "bin/plain.ts": "export const n: number = 1;\n",
    "bin/other": "#!/usr/bin/env bash\necho bundle\n",
  });
  expect(stderr).toBe("0 errors in 2 files: bin/plain.ts, bin/greet\n");
  expect(stdout).toBe("");
  expect(status).toBe(0);
});

test("a directory with no tsconfig.json is refused by name", () => {
  const { status, stderr } = check({ "bin/greet": "#!/usr/bin/env bun\n" });
  expect(stderr).toMatch(/no \/.*\/tsconfig\.json; DIR is the directory that holds one/);
  expect(status).toBe(2);
});
