// The hypervisor's bash in a real pi TUI, on a tmux server of the check's own, with mx's real `job` and a stand-in for the
// Anthropic endpoint: a call left running takes job's 30 s window.

import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdirSync, mkdtempSync, readdirSync, readFileSync, realpathSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { after, test } from "node:test";
import { until } from "../helpers.ts";
import { isSummary, type Reply, type Request, standInAnthropic, textOf } from "../stand-in-anthropic.ts";

const HV = path.resolve(import.meta.dirname, "../../../hv");
const MX_BIN = path.resolve(import.meta.dirname, "../../../../mx/bin");
const dir = realpathSync(mkdtempSync(path.join(tmpdir(), "hv-shell-")));
const [bin, home, store] = ["bin", "home", "home/.local/share/hypervisor"].map((d) => path.join(dir, d));
const agent = path.join(store, "optchat-pi");
for (const d of [bin, home, agent]) mkdirSync(d, { recursive: true });
const realTmux = execFileSync("sh", ["-c", "command -v tmux"], { encoding: "utf8" }).trim();
writeFileSync(path.join(bin, "tmux"), `#!/bin/sh\nexec "${realTmux}" -L "${path.basename(dir)}" -f /dev/null "$@"\n`, { mode: 0o755 });

/** What the model answers the requests of its turns with, one after another; "ok" past them. */
const plan: Reply[] = [];
const turns: Request[] = [];
const anthropic = await standInAnthropic((request) => (isSummary(request) ? { text: "a line of memory" } : (turns.push(request), plan.shift() ?? { text: "ok" })));
writeFileSync(path.join(agent, "models.json"), JSON.stringify({ providers: { anthropic: { baseUrl: anthropic.url } } }));

for (const [own, command] of [["bin", "with-secrets"], [".local/bin", "memex"], [".dotfiles/secrets/scripts", "lifelog"]] as const) {
	mkdirSync(path.join(home, own), { recursive: true });
	writeFileSync(path.join(home, own, command), "#!/bin/sh\n", { mode: 0o755 });
}
const env: NodeJS.ProcessEnv = { ...process.env, PATH: `${bin}:${process.env.PATH}`, HOME: home, HV_HOME: home, HV_STORE: `${store}/`, PI_OFFLINE: "1", ANTHROPIC_OAUTH_TOKEN: "sk-ant-oat01-own-sign-in", TZ: "UTC" };
for (const name of ["TZDIR", "TMUX", "TMUX_PANE", "MX_SPAWNED", "JOB_TMUX_SOCKET", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_API_KEY"]) delete env[name];
const tmux = (...args: string[]) => execFileSync("tmux", args, { env, encoding: "utf8", stdio: "pipe" });
// As the service that restores the sessions after a boot starts it: with none of his commands on its PATH.
execFileSync(realTmux, ["-L", path.basename(dir), "-f", "/dev/null", "new-session", "-d", "-s", "work", "sleep", "600"], { env: { ...env, PATH: path.dirname(execFileSync("sh", ["-c", "command -v sleep"], { encoding: "utf8" }).trim()) } });
const ping = (text: string) => execFileSync(HV, ["tell", "--ping", text], { env, encoding: "utf8", timeout: 60_000 });
const sessions = (input: string, ...args: string[]) => execFileSync(path.join(MX_BIN, "sessions"), args, { env, encoding: "utf8", input, timeout: 60_000 });
const record = () => JSON.parse(sessions("", "records", "hypervisor")).sessions[0] as { id: string; names: string[]; contexts: object[] };
const bash = (command: string): Reply => ({ tool: "Bash", input: { command } });
const log = () => {
	const main = path.join(store, "optchat/profiles/hv/main");
	return readdirSync(main).sort().flatMap((day) => readFileSync(path.join(main, day), "utf8").trim().split("\n")).map((line) => JSON.parse(line) as { kind: string; text: string });
};
/** The last a request says, which is no system message. */
const said = (request: Request) => textOf(request.messages.findLast(({ role }) => role !== "system")!);
const last = () => said(turns.at(-1)!);
async function asked(what: string, count: number, within = 60_000) {
	assert.ok(await until(() => turns.length >= count, within), `${what}: ${turns.length} of ${count} requests; the pane reads:\n${tmux("capture-pane", "-p", "-t", "=hypervisor:=hv")}`);
}
const ENDED = /\[job (\S+)\] \(sent [^)]*\) Job \1 ended with exit 0 after/;

after(async () => {
	try {
		tmux("kill-server");
	} catch {}
	await anthropic.close();
	rmSync(dir, { recursive: true, force: true, maxRetries: 20, retryDelay: 100 }); // pi writes until it has ended
});

test("the hypervisor's bash runs in max's environment without its own sign-in, a long output fills neither its context nor its memory, and a job's end starts a turn, after a restart too, as does a message to it by its name", { timeout: 300_000 }, async () => {
	plan.push(bash('command -v job; pwd; env | grep -E "^(PI_CODING_AGENT_DIR|PI_CACHE_RETENTION|ANTHROPIC_)|own-sign-in"; echo looked; command -v with-secrets memex lifelog; date -d "2027-01-01 09:00" +%s; date -d @1782900000 +%H:%M'), bash("seq 200000"), { text: "looked" });
	ping("look around");
	await asked("the first turn", 3);
	const [quick, long] = [turns[1]!, turns[2]!].map((request) => said(request).replaceAll("\\n", "\n"));
	assert.ok(quick!.includes(`${MX_BIN}/job\n${home}\nlooked\n`), quick);
	assert.ok(quick!.includes(`looked\n${home}/bin/with-secrets\n${home}/.local/bin/memex\n${home}/.dotfiles/secrets/scripts/lifelog\n`), quick);
	assert.match(quick!, /\n1798790400\n12:00\n/, "a time it gives and one it is given are in max's zone, winter and summer");
	assert.ok(long!.length < 2000 && long!.includes(".outputs/"), long!.slice(0, 2000));
	const echoes = () => log().filter(({ kind, text }) => kind === "echo" && text.startsWith("bash: "));
	assert.match(echoes()[0]!.text, /\nlooked\n/);
	assert.ok(echoes()[1]!.text.length < 2000);

	plan.push(bash("until [ -e first ]; do sleep 0.2; done"), { text: "it runs" }, { text: "it ended" }, bash("job run second -- sh -c 'until [ -e second ]; do sleep 0.2; done'"));
	ping("build it");
	await asked("the call left running", 5);
	assert.match(last(), /is still running after 30s: .*a message will say when it ends/);
	writeFileSync(path.join(home, "first"), "");
	await asked("the turn its end starts", 6);
	assert.match(last(), /^\s*Now: [^\n]*\n/);
	assert.match(last(), ENDED);
	assert.ok(await until(() => log().some(({ kind, text }) => kind === "work" && ENDED.test(text))));

	ping("and the other");
	await asked("the second started", 8);
	assert.ok(await until(() => log().at(-1)?.text === "ok"));
	const pid = tmux("list-panes", "-t", "=hypervisor:=hv", "-F", "#{pane_pid}").trim();
	process.kill(Number(pid), "SIGTERM");
	assert.ok(await until(() => { try { process.kill(Number(pid), 0); return false; } catch { return true; } }, 30_000), "pi ended");
	writeFileSync(path.join(home, "second"), "");
	assert.ok(await until(() => readdirSync(path.join(home, ".local/state/mx/mail"), { recursive: true }).filter((name) => String(name).endsWith(".json")).length === 1, 30_000), "the end waits for the hypervisor");
	const before = record();
	assert.deepEqual([before.names, before.contexts.length], [["hypervisor"], 1]);
	assert.match(sessions("back again", "tell", "--to", "hypervisor", "--wake", "--sender", "a timer"), /hypervisor/);
	assert.ok(await until(() => log().some(({ kind, text }) => kind === "work" && /\[a timer\] \(sent [^)]*\) back again/.test(text)), 60_000), "what woke it is told to it");
	const { id, contexts } = record();
	assert.deepEqual([id, contexts.length], [before.id, 1], "the next start goes on with the session");
	assert.deepEqual(readdirSync(path.join(store, "inbox")), ["read"], "nothing is left where nobody looks");
	assert.ok(await until(() => turns.slice(8).some((request) => ENDED.test(request.messages.map((m) => textOf(m)).join("\n").replace(/<chat>[^]*?<\/chat>/, ""))), 60_000), "the next start hears of it");
});
