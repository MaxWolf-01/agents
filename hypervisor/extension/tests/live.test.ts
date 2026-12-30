// The live hypervisor's extension, loaded into a stand-in for pi: which tools end up active, and how what an orchestrator
// reports reaches the hypervisor. `remembering.test.ts` runs it in pi itself.

import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, realpathSync, rmSync, statSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { after, test } from "node:test";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { lock } from "memtree";
import { by, inbox } from "../src/inbox.ts";
import { live } from "../src/live.ts";
import { STOPPED } from "../src/pace.ts";
import type { HubConfig } from "../src/queue.ts";
import { sessionOf } from "../src/shell.ts";
import { formatLocalFromISO } from "../src/time.ts";
import { pinged, resultText, until, waitingPings } from "./helpers.ts";
import { load } from "./properties/stand-in.ts";
import { standInHub } from "./stand-in-hub.ts";

const home = realpathSync(mkdtempSync(path.join(tmpdir(), "hv-home-")));
const stores: string[] = [];
/** A store of the test's own, so no test reads what another left in its inbox. */
function newStore() {
	stores.push(realpathSync(mkdtempSync(path.join(tmpdir(), "hv-store-"))));
	return stores.at(-1)!;
}
after(() => {
	for (const dir of [home, ...stores]) rmSync(dir, { recursive: true, force: true });
});

/**
 * The extension loaded into the stand-in for pi, on the clock `clock`, beside the hub `hub`. `held` holds its memory first, as
 * another process would, so it takes no report.
 */
async function loaded({ store = newStore(), clock, hub, held = false }: { store?: string; clock?: () => number; hub?: HubConfig; held?: boolean } = {}) {
	const reports: string[] = [];
	const release = held ? await lock(path.join(store, "optchat", "profiles", "hv"), "the test") : undefined;
	const extension = await load(
		(pi) => live({ store, home, clock, hub })(new Proxy(pi, { get: (target, key) => (key === "sendMessage" ? ({ content }: { content: string }) => reports.push(content) : target[key as keyof ExtensionAPI]) })),
		home,
	);
	const stop = async () => {
		for (const handler of extension.handlers.get("session_shutdown") ?? []) await handler({ type: "session_shutdown" }, extension.context);
		await release?.();
		// The stand-in for pi gives no message to a turn, and the next start would send each again.
		for (const kind of ["inputs", "reports"]) rmSync(path.join(store, "optchat", "profiles", "hv", `pending-${kind}.json`), { force: true });
	};
	return { ...extension, reports, stop };
}

test("lifelong-hypervisor#P4: the live set is memory's zoom and date, the session tools, hosts, the inbox, plan_drain, tell_jarvis, waiting, judge, act and tell_talk, wait, bash and the explorer's read tools", async () => {
	const { active, stop } = await loaded();
	await stop();
	const SESSIONS = ["start_session", "tell_session", "look", "delegate"];
	const READ = ["read", "ls", "find", "grep", "memex"];
	assert.deepEqual([...active].sort(), ["zoom", "date", ...SESSIONS, "hosts", "inbox", "plan_drain", "tell_jarvis", "waiting", "judge", "act", "tell_talk", "wait", "bash", ...READ].sort());
});

test("a ping stays in the inbox while the hypervisor's memory is not open", async () => {
	const store = newStore();
	await inbox(store).post({ at: new Date().toISOString(), from: "agents:board-fix", text: "the migration needs max", ping: true, via: "hv tell" });
	const { reports, handlers, context, stop } = await loaded({ store, held: true });
	try {
		assert.deepEqual(await pinged(store), ["[agents:board-fix] hv tell: the migration needs max"]);
		assert.deepEqual(reports, []);
		const [typed] = (await Promise.all(handlers.get("input")!.map((handler) => handler({ type: "input", text: "what runs?", source: "interactive" }, context)))) as object[];
		assert.deepEqual(typed, { action: "handled" }, "nor does a message max types reach a hypervisor that would forget it");
		assert.ok(existsSync(path.join(store, "downtime-notice.txt")), "and the next turn still says how long the hypervisor was down");
	} finally {
		await stop();
	}
});

test("a ping starts a turn as a report and leaves the inbox for read/", async () => {
	const store = newStore();
	await inbox(store).post({ at: new Date().toISOString(), from: "agents:board-fix", text: "the migration needs max", ping: true, via: "hv tell" });
	const { reports, stop } = await loaded({ store });
	try {
		assert.ok(await until(() => existsSync(path.join(store, "inbox", "read")) && readdirSync(path.join(store, "inbox", "read")).length > 0), "the taken ping moves to read/");
		assert.equal(reports.length, 1);
		assert.deepEqual(await waitingPings(store), []);
		assert.equal(readdirSync(path.join(store, "inbox", "read")).length, 1);
	} finally {
		await stop();
	}
});

test("what mx sends the hypervisor's pi, as the end of a job its bash left running, starts a turn once and is kept as other pings are", async () => {
	const store = newStore();
	const mail = path.join(process.env.HOME!, ".local/state/mx/mail");
	const sent = path.join(mail, sessionOf(path.join(store, "optchat", "profiles", "hv")));
	mkdirSync(sent, { recursive: true });
	const at = Date.now() / 1000 - 3 * 3600;
	writeFileSync(path.join(sent, "about-job.json"), JSON.stringify({ id: "ab12", from: "job build", body: "Job build ended with exit 0 after 41 s.", at }));
	const { reports, stop } = await loaded({ store });
	try {
		assert.ok(await until(() => reports.length > 0));
		assert.ok(reports[0]!.includes(`
[job build] (sent ${formatLocalFromISO(new Date(at * 1000).toISOString())}) Job build ended with exit 0 after 41 s.`), reports[0]);
		assert.deepEqual(readdirSync(mail), []);
		assert.ok(await until(() => readdirSync(path.join(store, "inbox", "read")).length === 1));
		assert.equal(reports.length, 1);
	} finally {
		await stop();
	}
});

test("what starts to wait in max's hub reaches the hypervisor as a report, whose turn is a ranking until it ends, made up for where it broke off", async (t) => {
	const hub = await standInHub(t, { "/api/hub": { units: [], life: { items: [{ id: "tax", source: "life", title: "File the tax", due: 1_798_300_000 }] } } });
	await hub.start();
	const { reports, handlers, context, stop } = await loaded({ store: hub.store, hub: hub.config });
	const ranking = () => JSON.parse(readFileSync(path.join(hub.store, "ranking.json"), "utf8"));
	try {
		assert.ok(await until(() => reports.length > 0));
		assert.match(reports[0], /\[what waits on max\].* 1 of 1 to judge, by your skill ranking\./);
		assert.equal(ranking().running, true);
		const end = (stopReason: string) => ({ type: "agent_end", messages: [{ role: "assistant", content: [], stopReason }] });
		const ends = async (...reasons: string[]) => {
			for (const event of [...reasons.map(end), { type: "agent_settled" }]) for (const handler of handlers.get(event.type) ?? []) await handler(event, context);
		};
		await ends("error");
		assert.equal(ranking().running, false);
		assert.ok(await until(() => ranking().next === ranking().last + 3000));
		await inbox(hub.store).post({ at: "", from: "what waits on max", text: "now", ping: true });
		assert.ok(await until(() => ranking().running, 10_000));
		await ends("aborted");
		assert.ok(await until(() => ranking().next === ranking().last + 3000), "one Escape broke off");
		// One max asks for, whose turn pi tried again after an error, is not made up for.
		await inbox(hub.store).post({ at: "", from: "what waits on max", text: "now", ping: true });
		assert.ok(await until(() => ranking().running, 10_000));
		await ends("error", "stop");
		const before = hub.reads("/api/hub");
		for (const n of [1, 2]) {
			hub.tell("disk");
			assert.ok(await until(() => hub.reads("/api/hub") >= before + n));
		}
		assert.deepEqual([ranking().running, ranking().next], [false, null]);
	} finally {
		await stop();
	}
});

test("every turn opens with the time now and when the last turn was, the first after a start with when the hypervisor last ran; every tool result says when it finished and how long it took", async () => {
	const store = newStore();
	let now = Date.parse("2026-11-17T09:30:00Z");
	const fire = async (extension: Awaited<ReturnType<typeof loaded>>, type: string, event: object = {}) => {
		const results = [];
		for (const handler of extension.handlers.get(type) ?? []) results.push(await handler({ type, messages: [], ...event }, extension.context));
		return results;
	};
	const resultOf = async (extension: Awaited<ReturnType<typeof loaded>>, toolCallId: string, text: string) => {
		const [result] = (await fire(extension, "tool_result", { toolCallId, content: [{ type: "text", text }] })) as { content: { text: string }[] }[];
		return result.content.map((c) => c.text).join("");
	};

	// The first start on record, a ping waiting for it, and no memory open to take the report.
	await inbox(store).post({ at: "2026-11-16T22:05:00Z", from: "/home/max", text: "drain open", ping: true, via: "hv tell" });
	const refusing = await loaded({ store, clock: () => now, held: true });
	const first = "The hypervisor has no record of when it last ran; it started at Tue, 17 Nov 2026, 10:30 CET.";
	// The inbox lists the ping to nobody else while the watch's take of it is under way, so that one was refused.
	assert.equal((await pinged(store)).length, 1);
	assert.deepEqual(refusing.reports, []);
	await refusing.stop();

	// Started again before any turn showed that notice: both open the report that is taken.
	now = Date.parse("2026-11-17T09:35:00Z");
	const second = await loaded({ store, clock: () => now });
	assert.ok(await until(() => second.reports.length > 0));
	assert.deepEqual(second.reports[0].split("\n"), [
		first,
		"The hypervisor was not running. It was last seen running at Tue, 17 Nov 2026, 10:30 CET (it notes that every 5 minutes, so it stopped by Tue, 17 Nov 2026, 10:35 CET); it started at Tue, 17 Nov 2026, 10:35 CET.",
		"Now: Tue, 17 Nov 2026, 10:35 CET. No earlier turn of yours on record.",
		"[/home/max] (sent Mon, 16 Nov 2026, 23:05 CET) hv tell: drain open",
	]);
	await fire(second, "agent_start");
	await fire(second, "tool_execution_start", { toolCallId: "quick" });
	await fire(second, "tool_execution_start", { toolCallId: "slow" });
	now = Date.parse("2026-11-17T09:35:40Z");
	assert.equal(await resultOf(second, "quick", "done"), "done\n\n(finished Tue, 17 Nov 2026, 10:35 CET, took 40.0s)");
	now = Date.parse("2026-11-17T09:47:00Z");
	assert.equal(await resultOf(second, "slow", "4"), "4\n\n(finished Tue, 17 Nov 2026, 10:47 CET, took 12m)");
	// The process ends inside the turn: the turn's start is the last on record.
	await second.stop();

	// A day and a bit later, max's message opens with the notice and the time.
	now = Date.parse("2026-11-18T15:35:00Z");
	const third = await loaded({ store, clock: () => now });
	const typed = (await fire(third, "input", { text: "what runs?", source: "interactive" }))[0] as { text: string };
	const opening = [
		"The hypervisor was not running. It was last seen running at Tue, 17 Nov 2026, 10:35 CET (it notes that every 5 minutes, so it stopped by Tue, 17 Nov 2026, 10:40 CET); it started at Wed, 18 Nov 2026, 16:35 CET.",
		"Now: Wed, 18 Nov 2026, 16:35 CET. Your last turn was 30h ago, Tue, 17 Nov 2026, 10:35 CET.",
	].join("\n");
	assert.ok(typed.text.startsWith(`${opening}\n\nwhat runs?\n\n(saved as `), typed.text);
	const again = (await fire(third, "input", { text: typed.text, source: "interactive" }))[0] as { text: string };
	assert.ok(again.text.startsWith("Now: Wed, 18 Nov 2026, 16:35 CET. Your last turn was 30h ago, Tue, 17 Nov 2026, 10:35 CET.\n\nwhat runs?\n\n(saved as "), "a message handed back and sent again opens once, without the notice it already showed");
	now = Date.parse("2026-11-18T15:36:00Z");
	await fire(third, "agent_start");
	await fire(third, "agent_end");
	await third.stop();

	// Weeks later, a ping starts it again.
	now = Date.parse("2026-12-11T14:07:00Z");
	await inbox(store).post({ at: "2026-12-11T14:06:00Z", from: "wait", text: "20 minutes are up.", ping: true });
	const later = await loaded({ store, clock: () => now });
	assert.ok(await until(() => later.reports.length > 0));
	assert.deepEqual(later.reports[0].split("\n"), [
		"The hypervisor was not running. It was last seen running at Wed, 18 Nov 2026, 16:35 CET (it notes that every 5 minutes, so it stopped by Wed, 18 Nov 2026, 16:40 CET); it started at Fri, 11 Dec 2026, 15:07 CET.",
		"Now: Fri, 11 Dec 2026, 15:07 CET. Your last turn was 22d ago, Wed, 18 Nov 2026, 16:36 CET.",
		"[wait] (sent Fri, 11 Dec 2026, 15:06 CET) 20 minutes are up.",
	]);
	await later.stop();
});

test("a write of the time that fails is logged in the store, and the turn goes on", async () => {
	const store = newStore();
	mkdirSync(path.join(store, "alive"));
	const { stop } = await loaded({ store });
	await stop();
	const log = path.join(store, "time.jsonl");
	assert.ok(await until(() => existsSync(log) && readFileSync(log, "utf8").endsWith("\n")));
	assert.match(readFileSync(log, "utf8"), /EISDIR.*alive/);
});

test("a wait still running when the hypervisor's session ends posts that it stopped, for the next session's watch", async () => {
	const store = newStore();
	const { tools, stop } = await loaded({ store });
	await tools.get("wait")!.execute("call", { minutes: 20, note: "look at the build" } as never, undefined, undefined, undefined as never);
	assert.deepEqual(await waitingPings(store), []);
	await stop();
	assert.deepEqual(await waitingPings(store), [`[wait] ${STOPPED}\nYour note: look at the build`]);
});

test("the inbox tool lists what waits without its text, and reads one message or all from a sender as work, out of the inbox", async () => {
	const store = newStore();
	const { tools, stop } = await loaded({ store });
	await stop();
	const tool = tools.get("inbox")!;
	const call = (params: object) => tool.execute("call", params as never, undefined, undefined, undefined as never);
	const at = new Date().toISOString();
	for (const [from, text] of [["agents:a", "a's first"], ["agents:b", "b's only"], ["agents:a", "a's second"]]) await inbox(store).post({ at, from, text, via: "hv tell" });
	const listed = resultText(await call({}));
	assert.doesNotMatch(listed, /first|only|second/, "the listing holds no message's text");
	const ids = listed.split("\n").map((line) => line.split("  ")[0]);
	assert.equal(new Set(ids).size, 3, "each message its own id");
	const one = await call({ id: ids[1] });
	const sent = `(sent ${formatLocalFromISO(at)})`;
	assert.equal(resultText(one), `[agents:b] ${sent} hv tell: b's only`);
	assert.equal(resultText(await call({ from: "agents:a" })), `[agents:a] ${sent} hv tell: a's first\n\n[agents:a] ${sent} hv tell: a's second`);
	assert.equal(resultText(await call({})), "The inbox is empty.");
	assert.equal(readdirSync(path.join(store, "inbox", "read")).length, 3);
	assert.match(resultText(await call({ id: ids[1] })), /No unread message with id/);
	assert.equal(readdirSync(path.join(store, "inbox", "read")).length, 3, "a message is read once");
});


test("hv starts pi in tmux with this extension, on the profile, its turns cached for an hour, and hv tell --ping starts it when it does not run", async () => {
	const at = realpathSync(mkdtempSync(path.join(tmpdir(), "hv-launch-")));
	try {
		const bin = path.join(at, "bin"), hvStore = path.join(at, "store"), calls = path.join(at, "tmux.calls");
		mkdirSync(bin);
		// A tmux whose server runs no session yet: it records each call, one argument a line, and refuses has-session.
		writeFileSync(path.join(bin, "tmux"), `#!/bin/sh\nprintf '%s\\n' "$@" '--' >> "${calls}"\n[ "$1" = has-session ] && exit 1\nexit 0\n`, { mode: 0o755 });
		const env = { PATH: `${bin}:${process.env.PATH}`, HOME: at, HV_STORE: hvStore };
		const ran = spawnSync(path.resolve(import.meta.dirname, "../../hv"), [], { env, encoding: "utf8" });
		assert.equal(ran.status, 0, ran.stderr);
		const started = readFileSync(calls, "utf8").split("--\n").map((call) => call.trimEnd().split("\n")).find((args) => args[0] === "new-session");
		assert.ok(started, "hv opens a tmux session");
		const after = (flag: string) => started.flatMap((arg, i) => (started[i - 1] === flag ? [arg] : []));
		assert.deepEqual(after("-e").filter((e) => !e.includes("=")), [path.resolve(import.meta.dirname, "../src/live.ts")]);
		assert.ok(after("-e").includes("PI_CACHE_RETENTION=long"));
		assert.ok(after("-e").includes("HV_PROFILE=hv"));
		assert.deepEqual(after("--model"), ["anthropic/claude-opus-5-6"]);
		assert.deepEqual(after("--thinking"), ["high"]);
		for (const off of ["--no-extensions", "--no-builtin-tools", "--no-skills", "--no-context-files"]) assert.ok(started.includes(off), off);

		// hv explore, with no TUI running, starts the same TUI, the run as its first message.
		rmSync(calls);
		const explored = spawnSync(path.resolve(import.meta.dirname, "../../hv"), ["explore", "3", "papers"], { env, encoding: "utf8" });
		assert.equal(explored.status, 0, explored.stderr);
		const exploring = readFileSync(calls, "utf8").split("--\n").map((call) => call.trimEnd().split("\n")).find((args) => args[0] === "new-session");
		assert.deepEqual(exploring, [...started, "/explore 3 papers"]);

		// hv tell --ping, while the hypervisor does not run, leaves the ping and starts the same TUI, taking nobody there.
		rmSync(calls);
		const hv = path.resolve(import.meta.dirname, "../../hv");
		const tmuxCalls = () => readFileSync(calls, "utf8").split("--\n").filter(Boolean).map((call) => call.trimEnd().split("\n"));
		const pinging = spawnSync(hv, ["tell", "--ping", "drain open"], { env, cwd: at, encoding: "utf8" });
		assert.equal(pinging.status, 0, pinging.stderr);
		assert.deepEqual(tmuxCalls().find((args) => args[0] === "new-session"), started);
		assert.deepEqual(tmuxCalls().filter((args) => ["select-window", "attach", "switch-client"].includes(args[0])), [], "nobody is taken to it");
		assert.deepEqual(await waitingPings(hvStore), [`[${at}] hv tell: drain open`], "the ping waits for the hypervisor's watch");

		// A plain hv tell starts nothing, nor does a ping while the hypervisor runs.
		rmSync(calls);
		assert.equal(spawnSync(hv, ["tell", "done"], { env, cwd: at, encoding: "utf8" }).status, 0);
		assert.equal(existsSync(calls), false, "no tmux call");
		// hv rank leaves a ping and starts it likewise, but in no tmux server of its own making.
		const ranked = spawnSync(hv, ["rank"], { env, cwd: at, encoding: "utf8" });
		assert.equal(ranked.status, 0, ranked.stderr);
		assert.deepEqual(tmuxCalls().find((args) => args[0] === "new-session"), started);
		assert.deepEqual(tmuxCalls().filter((args) => ["select-window", "attach", "switch-client"].includes(args[0])), []);
		assert.equal((await waitingPings(hvStore)).at(-1), `[what waits on max] max wants it ranked now, ${by("ranking")}.`);
		rmSync(calls);
		writeFileSync(path.join(bin, "tmux"), `#!/bin/sh\nprintf '%s\\n' "$@" '--' >> "${calls}"\nexit 1\n`, { mode: 0o755 });
		const asleep = spawnSync(hv, ["rank"], { env, cwd: at, encoding: "utf8" });
		assert.deepEqual([asleep.status, tmuxCalls().some((args) => /^new-/.test(args[0]))], [1, false]);
		assert.match(asleep.stderr, /no tmux server/);
		assert.equal((await waitingPings(hvStore)).length, 2, "a refused one leaves no ping");

		/** A tmux whose window hv holds these panes, each by what it was started with. */
		const windowOf = (...panes: string[]) => {
			rmSync(calls, { force: true });
			const listed = panes.map((startedWith, n) => `%${n} 99999999 ${startedWith}`).join("\n");
			writeFileSync(path.join(bin, "tmux"), `#!/bin/sh\nprintf '%s\\n' "$@" '--' >> "${calls}"\n[ "$1" = list-panes ] && echo '${listed}'\nexit 0\n`, { mode: 0o755 });
		};
		const starts = () => tmuxCalls().filter((args) => /^(new|respawn)-/.test(args[0]));
		const PI = "node /somewhere/pi-coding-agent/dist/bundle/cli.js", SHELL = "cat pane_contents; exec zsh";
		for (const panes of [[PI], [SHELL, PI]])
			for (const args of [["tell", "--ping", "needs max"], ["rank"], []]) {
				windowOf(...panes);
				assert.equal(spawnSync(hv, args, { env, cwd: at, encoding: "utf8" }).status, 0);
				assert.deepEqual(starts(), [], `hv ${args[0] ?? ""} beside ${panes}`);
			}

		// A window that tmux-resurrect brought back after a reboot holds a shell: the same TUI starts in it.
		const respawned = ["respawn-window", "-k", "-t", "=hypervisor:=hv", ...started.slice(started.indexOf("-c"))];
		for (const [args, message] of [[["tell", "--ping", "needs max"], []], [["rank"], []], [[], []], [["explore", "3", "papers"], ["/explore 3 papers"]]]) {
			windowOf(SHELL);
			assert.equal(spawnSync(hv, args, { env, cwd: at, encoding: "utf8" }).status, 0);
			assert.deepEqual(starts(), [[...respawned, ...message]]);
			assert.equal(tmuxCalls().some((call) => call[0] === "send-keys"), false);
		}

		writeFileSync(path.join(bin, "tmux"), `#!/bin/sh\nprintf '%s\\n' "$@" '--' >> "${calls}"\n[ "$1" = has-session ] && exit 1\nexit 0\n`, { mode: 0o755 });
		// A command hv does not have, as a timer of a newer hv would run on this one starts nothing.
		rmSync(calls);
		for (const command of ["summarize", "offer"]) {
			const unknown = spawnSync(path.resolve(import.meta.dirname, "../../hv"), [command], { env, encoding: "utf8" });
			assert.equal(unknown.status, 2, unknown.stderr);
			assert.match(unknown.stderr, new RegExp(`^hv: no command ${command};`));
		}
		assert.equal(existsSync(calls), false, "no tmux call");
	} finally {
		rmSync(at, { recursive: true, force: true });
	}
});

test("hv writes max's personal account's setup-token as pi's anthropic entry, keeping the other providers, and leaves the entry alone while no token is minted", () => {
	const at = realpathSync(mkdtempSync(path.join(tmpdir(), "hv-token-")));
	try {
		const bin = path.join(at, "bin"), calls = path.join(at, "tmux.calls"), key = path.join(at, "age-key.txt");
		const creds = path.join(at, ".dotfiles", "secrets", "creds", "env"), piDir = path.join(at, "store", "optchat-pi"), auth = path.join(piDir, "auth.json");
		for (const dir of [bin, creds, piDir]) mkdirSync(dir, { recursive: true });
		writeFileSync(path.join(bin, "tmux"), `#!/bin/sh\nprintf '%s\\n' "$@" '--' >> "${calls}"\n[ "$1" = has-session ] && exit 1\nexit 0\n`, { mode: 0o755 });
		// A sops over plain dotenv files: `decrypt --extract '["NAME"]' FILE` prints NAME's value, and fails as the real
		// one does on a name the file lacks, or when the age key SOPS_AGE_KEY_FILE names is not there.
		writeFileSync(
			path.join(bin, "sops"),
			`#!/bin/sh\n[ -e "$SOPS_AGE_KEY_FILE" ] || { echo "sops: failed to get the data key" >&2; exit 128; }\nname=$(printf '%s' "$3" | tr -d '[]"')\nline=$(grep "^$name=" "$4") || exit 1\nprintf '%s\\n' "\${line#*=}"\n`,
			{ mode: 0o755 },
		);
		writeFileSync(key, "");
		// The other account's file beside it, which hv reads only once it is told to run on it.
		writeFileSync(path.join(creds, "claude-helferline.env"), "CLAUDE_CODE_OAUTH_TOKEN=sk-ant-oat01-helferline\nCLAUDE__VALID_UNTIL=2027-10-01\n");
		const piLogin = '{"openrouter":{"type":"api_key","key":"sk-or-keep"},"anthropic":{"type":"oauth","access":"pi-login","refresh":"r","expires":1}}\n';
		const start = (personal: string | null, { ageKey = key } = {}) => {
			const file = path.join(creds, "claude-personal.env");
			if (personal === null) rmSync(file, { force: true });
			else writeFileSync(file, `CLAUDE_CODE_OAUTH_TOKEN=${personal}\nCLAUDE__VALID_UNTIL=2027-10-01\n`);
			writeFileSync(auth, piLogin, { mode: 0o644 });
			rmSync(calls, { force: true });
			const ran = spawnSync(path.resolve(import.meta.dirname, "../../hv"), [], { env: { PATH: `${bin}:${process.env.PATH}`, HOME: at, HV_STORE: path.join(at, "store"), SOPS_AGE_KEY_FILE: ageKey }, encoding: "utf8" });
			const started = existsSync(calls) ? readFileSync(calls, "utf8").split("--\n").map((call) => call.trimEnd().split("\n")).find((args) => args[0] === "new-session") : undefined;
			return { ran, started, written: readFileSync(auth, "utf8") };
		};

		const minted = start("sk-ant-oat01-personal");
		assert.equal(minted.ran.status, 0, minted.ran.stderr);
		assert.ok(minted.started, "hv opens a tmux session");
		assert.deepEqual(JSON.parse(minted.written), {
			openrouter: { type: "api_key", key: "sk-or-keep" },
			anthropic: { type: "oauth", access: "sk-ant-oat01-personal", refresh: "", expires: Date.parse("2027-10-01") },
		});
		assert.equal(statSync(auth).mode & 0o777, 0o600);
		assert.ok(!minted.started.some((arg) => arg.includes("sk-ant-oat01")), "the token is on no command line");

		for (const [what, personal] of [["an unminted token", ""], ["no personal account file", null]] as const) {
			const none = start(personal);
			assert.equal(none.ran.status, 0, `${what}: ${none.ran.stderr}`);
			assert.equal(none.written, piLogin, `${what} leaves pi on what auth.json held`);
		}

		// hv account: which of the accounts with a sign-in the next start writes, personal unless set.
		const account = (...name: string[]) => spawnSync(path.resolve(import.meta.dirname, "../../hv"), ["account", ...name], { env: { PATH: `${bin}:${process.env.PATH}`, HOME: at, HV_STORE: path.join(at, "store"), SOPS_AGE_KEY_FILE: key }, encoding: "utf8" });
		assert.equal(account().stdout, "personal\n");
		assert.match(account("nobody").stderr, /^hv: nobody has no sign-in/);
		assert.equal(account().stdout, "personal\n");
		writeFileSync(path.join(creds, "claude-unminted.env"), "CLAUDE_CODE_OAUTH_TOKEN=\nCLAUDE__VALID_UNTIL=2027-10-01\n");
		assert.match(account("unminted").stderr, /^hv: unminted has no sign-in/);
		assert.equal(account().stdout, "personal\n");
		assert.equal(account("helferline").status, 0);
		assert.equal(account().stdout, "helferline\n");
		assert.equal(JSON.parse(start("sk-ant-oat01-personal").written).anthropic.access, "sk-ant-oat01-helferline");
		assert.equal(account("personal").status, 0);

		const locked = start("sk-ant-oat01-personal", { ageKey: path.join(at, "no-such-key") });
		assert.equal(locked.ran.status, 1);
		assert.match(locked.ran.stderr, /^hv: could not read CLAUDE_CODE_OAUTH_TOKEN and CLAUDE__VALID_UNTIL from .*claude-personal\.env/m);
		assert.equal(locked.started, undefined, "no session starts on a token hv could not read");
		assert.equal(locked.written, piLogin);
	} finally {
		rmSync(at, { recursive: true, force: true });
	}
});

test("hv copies the profile as pi-optchat left it, once, before the first start on it", () => {
	const at = realpathSync(mkdtempSync(path.join(tmpdir(), "hv-copy-")));
	try {
		const bin = path.join(at, "bin"), calls = path.join(at, "tmux.calls"), profile = path.join(at, "store", "optchat", "profiles", "hv"), copy = `${profile}.before-memtree`;
		for (const dir of [bin, path.join(profile, "main")]) mkdirSync(dir, { recursive: true });
		const day = path.join("main", "2026-12-24.jsonl");
		writeFileSync(path.join(profile, day), "as pi-optchat left it");
		const hv = (running: boolean) => {
			// The copy is there by the time the window opens.
			writeFileSync(path.join(bin, "tmux"), `#!/bin/sh\n[ "$1" = has-session ] && exit ${running ? 0 : 1}\n[ "$1" = list-panes ] && ${running ? "echo %1 99999999 pi-coding-agent" : "exit 1"}\n[ "$1" = new-session ] && ls "${copy}" > "${calls}"\nexit 0\n`, { mode: 0o755 });
			const ran = spawnSync(path.resolve(import.meta.dirname, "../../hv"), [], { env: { PATH: `${bin}:${process.env.PATH}`, HOME: at, HV_STORE: path.join(at, "store") }, encoding: "utf8" });
			assert.equal(ran.status, 0, ran.stderr);
		};
		hv(true);
		assert.equal(existsSync(copy), false, "a hypervisor that runs may be writing it");
		hv(false);
		assert.equal(readFileSync(calls, "utf8"), "main\n");
		assert.equal(readFileSync(path.join(copy, day), "utf8"), "as pi-optchat left it");
		writeFileSync(path.join(profile, day), "and what came after");
		hv(false);
		assert.equal(readFileSync(path.join(copy, day), "utf8"), "as pi-optchat left it", "a later start leaves the copy");
		rmSync(copy, { recursive: true });
		writeFileSync(path.join(profile, "batch.json"), "{}");
		hv(false);
		assert.equal(existsSync(copy), false, "a profile memtree has opened is none to go back to");
	} finally {
		rmSync(at, { recursive: true, force: true });
	}
});

test("each message max types is saved as the next numbered file, and reaches the hypervisor with that file's path under it", async () => {
	const at = realpathSync(mkdtempSync(path.join(tmpdir(), "hv-inputs-")));
	try {
		const inputs = path.join(at, ".local", "share", "hypervisor-inputs");
		mkdirSync(inputs, { recursive: true });
		// Numbering goes on from the highest file there, not from how many there are.
		writeFileSync(path.join(inputs, "1.txt"), "first");
		writeFileSync(path.join(inputs, "9.txt"), "ninth");
		writeFileSync(path.join(inputs, "notes.md"), "not one of max's messages");
		const extension = await load((pi) => live({ store: newStore(), home: at, clock: () => Date.parse("2026-12-11T14:07:00Z") })(pi), at);
		const input = async (text: string, source = "interactive") => {
			const results = await Promise.all((extension.handlers.get("input") ?? []).map((handler) => handler({ type: "input", text, source }, extension.context)));
			return results[0] as { action: string; text?: string };
		};
		const paste = "line one\nline two\n\nline four";
		const opened = (await input(paste)).text!;
		const opening = opened.slice(0, opened.indexOf("\n\n"));
		assert.match(opening, /Now: Fri, 11 Dec 2026, 15:07 CET\./, "it opens with the time now");
		assert.equal(opened, `${opening}\n\n${paste}\n\n(saved as ~/.local/share/hypervisor-inputs/10.txt)`);
		assert.equal(readFileSync(path.join(inputs, "10.txt"), "utf8"), paste, "the file holds the message as typed, so its line numbers are the message's");
		const returned = await input(opened);
		assert.equal(returned.text, `${opening.split("\n").at(-1)}\n\n${paste}\n\n(saved as ~/.local/share/hypervisor-inputs/11.txt)`, "a message pi handed back to the editor and max sent again gets one opening and one path line, its new ones");
		assert.equal(readFileSync(path.join(inputs, "11.txt"), "utf8"), paste);
		assert.deepEqual(await input("[agents:board-fix] hv tell: the migration needs max", "extension"), { action: "continue" }, "a report another extension sends is not max's");
		assert.deepEqual(await input("  \n"), { action: "continue" });
		assert.deepEqual(readdirSync(inputs).sort(), ["1.txt", "10.txt", "11.txt", "9.txt", "notes.md"]);
		for (const handler of extension.handlers.get("session_shutdown") ?? []) await handler({ type: "session_shutdown" }, extension.context);
	} finally {
		rmSync(at, { recursive: true, force: true });
	}
});
