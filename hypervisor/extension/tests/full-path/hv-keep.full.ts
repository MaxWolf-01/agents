// `hv keep` in real tmux on a server of the check's own: the hypervisor comes back after a crash and after a boot, and stays off
// after `hv stop`. It needs tmux, so it runs from `make test-full-path`, not the fast suite.

import assert from "node:assert/strict";
import { execFileSync, spawn, spawnSync } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, realpathSync, rmSync, writeFileSync } from "node:fs";
import { hostname, tmpdir } from "node:os";
import path from "node:path";
import { after, test } from "node:test";
import { until } from "../helpers.ts";

const ROOT = path.resolve(import.meta.dirname, "../../../..");
const HV = path.join(ROOT, "hypervisor/hv");
const dir = realpathSync(mkdtempSync(path.join(tmpdir(), "hv-keep-")));
const [bin, home, store, lead, sockets] = ["bin", "home", "store", "lead", "t"].map((d) => path.join(dir, d)) as [string, string, string, string, string];
const creds = path.join(home, ".dotfiles/secrets/creds/env");
for (const d of [bin, creds, path.join(store, "optchat-pi"), lead, sockets]) mkdirSync(d, { recursive: true });
const realTmux = execFileSync("sh", ["-c", "command -v tmux"], { encoding: "utf8" }).trim();
writeFileSync(path.join(bin, "tmux"), `#!/bin/sh\n[ "$1" != wait-for ] || echo "$*" >>"${dir}/waits"\nexec "${realTmux}" -f /dev/null "$@"\n`, { mode: 0o755 });
writeFileSync(path.join(dir, "waits"), "");
writeFileSync(path.join(bin, "ssh"), "#!/bin/sh\nexit 255\n", { mode: 0o755 });
// His secrets stay locked throughout, as after a boot of pc; the last start's sign-in is there.
writeFileSync(path.join(creds, "claude-personal.env"), "");
writeFileSync(path.join(bin, "sops"), "#!/bin/sh\necho 'no age key' >&2; exit 128\n", { mode: 0o755 });
writeFileSync(path.join(store, "optchat-pi/auth.json"), JSON.stringify({ anthropic: { type: "oauth", access: "a", refresh: "", expires: Date.now() + 1e9 } }));
const machines = path.join(dir, "machines.json");
writeFileSync(machines, JSON.stringify([hostname(), "elsewhere"].map((name) => ({ name, ssh: name, queue: "/mx/bin/queue" }))));
const env: NodeJS.ProcessEnv = { ...process.env, PATH: `${bin}:${process.env.PATH}`, HOME: home, HV_HOME: home, HV_STORE: store, LEAD_DIR: lead, MACHINES_FILE: machines, TMUX_TMPDIR: sockets, PI_OFFLINE: "1" };
delete env.TMUX;
const run = (command: string, ...args: string[]) => spawnSync(command, args, { env, encoding: "utf8", timeout: 60_000 });
const pid = () => Number(run("tmux", "list-panes", "-t", "=hypervisor:=hv", "-F", "#{pane_pid} #{pane_start_command}").stdout.match(/^(\d+) .*pi-coding-agent/m)?.[1] ?? 0);

let said = "";
const keeps = spawn(HV, ["keep", "--again", "1"], { env, stdio: ["ignore", "ignore", "pipe"] });
keeps.stderr.on("data", (chunk) => void (said += chunk));
const says = (what: RegExp) => until(() => what.test(said), 30_000);

after(() => {
	keeps.kill();
	run("tmux", "kill-server");
	rmSync(dir, { recursive: true, force: true, maxRetries: 20, retryDelay: 100 }); // pi writes until it has ended
});

test("it starts again after a crash, after a boot once the saved sessions are back and another machine has answered, and not after hv stop", { timeout: 180_000 }, async () => {
	assert.ok(await says(/waits: the hypervisor was not started here/), said);
	said = "";
	run("tmux", "new-session", "-d", "-s", "work");
	assert.equal(run(path.join(ROOT, "bin/leader"), hostname(), "--off").status, 0);
	assert.ok(await says(/waits: the hypervisor was not started here/), said);
	assert.equal(pid(), 0, "what never ran here is not started");

	writeFileSync(path.join(lead, "hypervisor-on"), ""); // as the start before the boot left it
	assert.ok(await until(() => pid() > 0, 30_000), said);
	const first = pid();
	process.kill(first, "SIGKILL");
	assert.ok(await until(() => pid() > 0 && pid() !== first, 30_000), said);

	said = "";
	run("tmux", "kill-server");
	assert.ok(await says(/waits: no tmux server/), said);
	const boot = readFileSync(path.join(lead, "said"), "utf8");
	writeFileSync(path.join(lead, "said"), "the boot before");
	run("tmux", "new-session", "-d", "-s", "0", ";", "wait-for", "-L", "tmux-restore");
	const restoring = /^wait-for -L tmux-restore/gm;
	assert.ok(await until(() => restoring.test(readFileSync(path.join(dir, "waits"), "utf8")), 30_000), "it waits for the saved sessions");
	assert.equal(run("tmux", "new-session", "-d", "-s", "hypervisor", "-n", "hv", "sh").status, 0); // the saved window, with a shell in it
	assert.doesNotMatch(said, /no other machine/);
	run("tmux", "kill-session", "-t", "=0", ";", "wait-for", "-U", "tmux-restore");
	assert.ok(await says(/no other machine has answered since/), said);
	assert.equal(pid(), 0);
	said = "";
	assert.equal(run(HV, "stop").status, 0); // while it is down
	assert.ok(await says(/hv stop ended it/), said);
	said = "";
	writeFileSync(path.join(lead, "hypervisor-on"), "");
	assert.ok(await says(/no other machine has answered since/), said);
	writeFileSync(path.join(lead, "said"), boot); // another machine asks who leads
	assert.ok(await until(() => pid() > 0, 30_000), said);

	said = "";
	assert.equal(run(HV, "stop").status, 0);
	assert.ok(await says(/waits: the hypervisor was not started here, or hv stop ended it/), said);
	said = "";
	writeFileSync(path.join(lead, "said"), boot);
	assert.ok(await says(/waits: the hypervisor was not started here, or hv stop ended it/), said);
	assert.deepEqual([pid(), keeps.exitCode], [0, null]);
});
