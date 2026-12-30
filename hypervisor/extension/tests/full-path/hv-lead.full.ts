// The hypervisor and the lead, in real tmux on a server of the check's own: it ends once this machine hears that another
// leads, and is not started again until this one does. It needs tmux, so it runs from `make test-full-path`, not the fast suite.

import assert from "node:assert/strict";
import { execFileSync, spawnSync } from "node:child_process";
import { mkdirSync, mkdtempSync, realpathSync, rmSync, writeFileSync } from "node:fs";
import { hostname, tmpdir } from "node:os";
import path from "node:path";
import { after, test } from "node:test";
import { until } from "../helpers.ts";

const ROOT = path.resolve(import.meta.dirname, "../../../..");
const HV = path.join(ROOT, "hypervisor/hv");
const dir = realpathSync(mkdtempSync(path.join(tmpdir(), "hv-lead-")));
const [bin, home, store, lead] = ["bin", "home", "store", "lead"].map((d) => path.join(dir, d)) as [string, string, string, string];
for (const d of [bin, home, store, lead]) mkdirSync(d, { recursive: true });
const realTmux = execFileSync("sh", ["-c", "command -v tmux"], { encoding: "utf8" }).trim();
writeFileSync(path.join(bin, "tmux"), `#!/bin/sh\nexec "${realTmux}" -L "${path.basename(dir)}" -f /dev/null "$@"\n`, { mode: 0o755 });
writeFileSync(path.join(bin, "ssh"), "#!/bin/sh\nexit 255\n", { mode: 0o755 });
const machines = path.join(dir, "machines.json");
writeFileSync(machines, JSON.stringify([hostname(), "laptop"].map((name) => ({ name, ssh: name, queue: "/mx/bin/queue" }))));
const env: NodeJS.ProcessEnv = { ...process.env, PATH: `${bin}:${process.env.PATH}`, HOME: home, HV_HOME: home, HV_STORE: store, LEAD_DIR: lead, MACHINES_FILE: machines, PI_OFFLINE: "1" };
delete env.TMUX;
const run = (command: string, ...args: string[]) => spawnSync(command, args, { env, encoding: "utf8", timeout: 60_000 });
const runs = () => /pi-coding-agent/.test(run("tmux", "list-panes", "-t", "=hypervisor:=hv", "-F", "#{pane_start_command}").stdout);
const screen = () => run("tmux", "capture-pane", "-p", "-J", "-t", "=hypervisor:=hv").stdout;
const hears = (number: number, name: string) => assert.equal(run(path.join(ROOT, "mx/skills/dispatch/lead-number"), String(number), name, "-").status, 0);

after(() => {
	run("tmux", "kill-server");
	rmSync(dir, { recursive: true, force: true, maxRetries: 20, retryDelay: 100 }); // pi writes until it has ended
});

test("the hypervisor starts only where the lead is, and ends once it goes", { timeout: 180_000 }, async () => {
	const alone = run(HV, "start");
	assert.equal(alone.status, 1);
	assert.match(alone.stderr, /no other machine has answered since/);
	assert.equal(run(path.join(ROOT, "bin/lead"), hostname()).status, 0); // he says so
	run(HV, "start");
	assert.ok(await until(() => /memory: \d+ messages/.test(screen())), screen());
	assert.deepEqual([run(HV, "stop").status, runs()], [0, false]);
	run(HV, "start");
	assert.ok(await until(() => /memory: \d+ messages/.test(screen())), screen());
	hears(1, "laptop");
	assert.ok(await until(() => !runs()), "it ends");
	const refused = run(HV, "start");
	assert.deepEqual([refused.status, runs()], [1, false]);
	assert.match(refused.stderr, /laptop leads, so this runs there/);
});

test("code that changed starts in the place of the hypervisor that runs only where this machine leads, and is not tried elsewhere", { timeout: 120_000 }, () => {
	// A pane that counts as the running hypervisor, as its own does while the new code starts in it.
	assert.equal(run("tmux", "new-session", "-d", "-s", "hypervisor", "-n", "hv", "sleep 600 # pi-coding-agent").status, 0);
	hears(2, "laptop");
	assert.equal(runs(), true);
	for (const given of [["start", "--here"], ["start", "--here", "--help"]]) {
		const refused = run(HV, ...given);
		assert.deepEqual([refused.status, refused.stdout], [1, ""], given.join(" "));
		assert.match(refused.stderr, /laptop leads, so this runs there/);
	}
	assert.equal(run(path.join(ROOT, "mx/skills/dispatch/lead-number"), "3", hostname(), "laptop").status, 0);
	writeFileSync(path.join(lead, "began"), "3");
	const tried = run(HV, "start", "--here", "--help");
	assert.equal(tried.status, 0, tried.stderr);
	assert.doesNotMatch(tried.stderr, /Failed to load extension/);
});
