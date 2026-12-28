// Full-path check: a real zsh on a pty is asked what it offers after Tab.
import { expect, test } from "bun:test";
import { execFile } from "node:child_process";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { promisify } from "node:util";
import { choice, command, flag, list, optional, pos, short, str, zshCompletion, type App } from "./cli.ts";

const hosts: App<any> = {
  name: "hosts",
  help: "Every machine.",
  args: { target: pos(optional(str("a host."))), watch: short("w", flag("redraw it.")), json: flag("as JSON.") },
  run: () => {},
  commands: {
    place: command({ help: "Where a spawn may start: best first.", args: { account: pos(choice(["personal", "work"], "the account.")), needs: list(str("a capability [gpu].")), size: choice(["S", "M"], "its size.", "S") }, run: () => {} }),
    unlock: command({ help: "Unlock a host's disks.", args: { host: pos(str("the machine.")) }, run: () => {} }),
  },
};

const fpath = mkdtempSync(`${tmpdir()}/zsh-full-path-`);
// Saved under the name of the function it defines, as zsh's autoload has it.
const script = zshCompletion(hosts);
writeFileSync(`${fpath}/${/^(\S+)\(\)/m.exec(script)![1]}`, script);
const offers = async (line: string) =>
  (await promisify(execFile)(`${import.meta.dirname}/zsh-offers.zsh`, [fpath, line], { timeout: 110_000 })).stdout.trim().split("\n").sort();

const offered: Record<string, string[]> = {
  "hosts ": ["place", "unlock"],
  "hosts u": ["unlock"],
  "hosts -": ["--help", "--json", "--plain", "--watch", "-h", "-w"],
  "hosts place ": ["personal", "work"],
  "hosts place personal --": ["--help", "--needs", "--plain", "--size"],
  "hosts place personal --size ": ["M", "S"],
  // A flag that is not a list is offered once; a list again.
  "hosts place --size S --needs gpu --": ["--help", "--needs", "--plain"],
};

test("zsh offers the commands, then each command's flags, choices and positionals", async () => {
  try {
    const lines = Object.keys(offered);
    // zsh's own _hosts, which completes host names for ssh, is still the one ssh gets.
    const [ssh, ...ours] = await Promise.all(["ssh localh", ...lines].map(offers));
    expect(Object.fromEntries(lines.map((line, i) => [line, ours[i]!]))).toEqual(offered);
    expect(ssh).toContain("localhost");
  } finally {
    rmSync(fpath, { recursive: true });
  }
}, 120_000);
