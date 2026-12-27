// `hv account` on a hypervisor that runs, in real tmux on a server of the check's own: pi has to let go of its memory before
// the next one opens it. It needs tmux, so it runs from `make test-full-path`, not the fast suite.

import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, realpathSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { after, test } from "node:test";

const HV = path.resolve(import.meta.dirname, "../../../hv");
const dir = realpathSync(mkdtempSync(path.join(tmpdir(), "hv-account-")));
const [bin, home, store] = ["bin", "home", "store"].map((d) => path.join(dir, d));
const creds = path.join(home, ".dotfiles/secrets/creds/env");
for (const d of [bin, creds, store]) mkdirSync(d, { recursive: true });
const realTmux = execFileSync("sh", ["-c", "command -v tmux"], { encoding: "utf8" }).trim();
writeFileSync(path.join(bin, "tmux"), `#!/bin/sh\nexec "${realTmux}" -L "${path.basename(dir)}" -f /dev/null "$@"\n`, { mode: 0o755 });
writeFileSync(path.join(bin, "sops"), `#!/bin/sh\ncase "$*" in *VALID*) echo 2099-01-01 ;; *) basename "$4" ;; esac\n`, { mode: 0o755 });
for (const name of ["personal", "other"]) writeFileSync(path.join(creds, `claude-${name}.env`), "");

const env: NodeJS.ProcessEnv = { ...process.env, PATH: `${bin}:${process.env.PATH}`, HOME: home, HV_HOME: home, HV_STORE: store, PI_OFFLINE: "1" };
delete env.TMUX;
const run = (command: string, ...args: string[]) => execFileSync(command, args, { env, encoding: "utf8", timeout: 60_000 }).trimEnd();
const pane = (format: string) => run("tmux", "display-message", "-p", "-t", "=hypervisor:=hv", format);
const screen = () => run("tmux", "capture-pane", "-p", "-J", "-t", "=hypervisor:=hv");
async function up() {
	for (const deadline = Date.now() + 60_000; !/memory: \d+ messages/.test(screen()) && Date.now() < deadline; ) await new Promise((r) => setTimeout(r, 200));
	assert.match(screen(), /memory: \d+ messages/);
	assert.doesNotMatch(screen(), /memory did not open/);
}

after(() => {
	try {
		run("tmux", "kill-server");
	} catch {}
	rmSync(dir, { recursive: true, force: true });
});

test("hv account starts the running hypervisor again on the other account, with its memory open", async () => {
	run(HV, "tell", "--ping", "hello");
	await up();
	const before = pane("#{pane_pid}");
	run(HV, "account", "other");
	await up();
	assert.notEqual(pane("#{pane_pid}"), before);
	assert.equal(JSON.parse(readFileSync(path.join(store, "optchat-pi/auth.json"), "utf8")).anthropic.access, "claude-other.env");
});
