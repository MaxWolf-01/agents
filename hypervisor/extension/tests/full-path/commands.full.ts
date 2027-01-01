// hv's own commands as the hypervisor runs them, from its shell, beside a stand-in for the hub and one for ssh that runs the
// real mailbox script on a scratch workspace, and answers for another machine who leads.

import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { EventEmitter, once } from "node:events";
import { mkdirSync, mkdtempSync, readdirSync, readFileSync, realpathSync, rmSync, symlinkSync, utimesSync, writeFileSync } from "node:fs";
import { hostname, tmpdir } from "node:os";
import path from "node:path";
import { test } from "node:test";
import { sessionOf } from "../../src/config.ts";
import { hearWords, type Words } from "../../src/talk/word.ts";
import { standInHub } from "../stand-in-hub.ts";

const HV = path.resolve(import.meta.dirname, "../../../hv");
const MAILBOX = path.resolve(import.meta.dirname, "../../../jarvis-mailbox");

test("hv lists what waits, judges it, keeps what he says matters, speaks in the talk, and carries messages to and from Jarvis", { timeout: 120_000 }, async (t) => {
	const dir = realpathSync(mkdtempSync(path.join(tmpdir(), "hv-commands-")));
	t.after(() => rmSync(dir, { recursive: true, force: true }));
	const [home, bin, workspace] = ["home", "bin", "workspace"].map((name) => path.join(dir, name)) as [string, string, string];
	for (const made of [path.join(home, ".local/state/container-hub"), bin, path.join(workspace, "inbox"), path.join(workspace, "outbox/hypervisor")]) mkdirSync(made, { recursive: true });
	writeFileSync(path.join(bin, "ssh"), `#!/usr/bin/env bash\nwhile [[ $1 == -* ]]; do shift 2; done\nhost=$1; shift\n[[ $host == jarvis ]] || { cat "${dir}/lead"; exit; }\nSSH_ORIGINAL_COMMAND="$*" exec ${JSON.stringify(MAILBOX)}\n`, { mode: 0o755 });
	writeFileSync(path.join(dir, "key"), "");
	writeFileSync(path.join(dir, "lead"), "lead=0 - -\n"); // what the other machine says of who leads
	const id = "efefefef-0000-4000-8000-000000000009/Q1";
	const ask = { handle: "Q1", kind: "question", written: 1_798_100_000, headline: "Does a third failure tell the user?", detail: "", recap: "", unblocks: "", options: [], links: [] };
	const hub = await standInHub(t, { "/api/hub": { units: [{ unit: id.split("/")[0], session: id.split("/")[0], project: "app", title: "Upload retries", asks: [ask] }], life: { items: [], failed: [] }, queue: {}, peers: [] } });
	await hub.start();
	symlinkSync(hub.config.socket, path.join(home, ".local/state/container-hub/hub.sock"));
	const env: NodeJS.ProcessEnv = { ...process.env, PATH: `${bin}:${process.env.PATH}`, HOME: home, HV_STORE: hub.store, HV_JARVIS_KEY: path.join(dir, "key"), JARVIS_WORKSPACE: workspace, MACHINES_FILE: path.join(dir, "machines.json") };
	writeFileSync(env.MACHINES_FILE!, JSON.stringify([hostname(), "elsewhere"].map((name) => ({ name, ssh: name, queue: "/mx/bin/queue" }))));
	for (const name of ["TMUX", "TMUX_PANE"]) delete env[name];
	const hv = (args: string[], input = "") => new Promise<{ code: number; out: string; err: string }>((resolve) => {
		const child = execFile(HV, args, { env, encoding: "utf8" }, (error, out, err) => resolve({ code: error ? Number(error.code) : 0, out, err }));
		child.stdin!.end(input);
	});

	const of = /^ {2}of: (\S+)$/m.exec((await hv(["waiting"])).out)![1];
	const judgment = { id, of, urgent: 2, important: 3, why: "Frees the notice, 30 minutes.", step: "Read the two options." };
	assert.deepEqual(await hv(["judge"], JSON.stringify([judgment])), { code: 0, out: "Judged 1. Everything that waits is judged.\n", err: "" });
	assert.equal(hub.file()[id]!.step, judgment.step);
	const refused = await hv(["judge"], JSON.stringify([{ ...judgment, urgent: 7 }]));
	assert.deepEqual([refused.code, refused.out], [1, ""]);
	assert.match(refused.err, /^hv judge: nothing is judged: .* lacks a fitting urgent/);
	assert.equal((await hv(["judge", "x"])).code, 2);

	mkdirSync(path.join(home, ".local/share/hypervisor-inputs"), { recursive: true });
	writeFileSync(path.join(home, ".local/share/hypervisor-inputs/1.txt"), "Morning. The thesis comes first this week.");
	assert.match((await hv(["matters", "keep"], "The thesis comes first this week.\n")).out, /^Kept: 1\. /);
	assert.match((await hv(["waiting"])).out, /matters to him now.*\n1\. .*"The thesis comes first this week\."/);

	assert.deepEqual([(await hv(["say", id, "I could not."])).code, (await hv(["say"])).code], [1, 2]);
	const words: Words = new EventEmitter();
	const hearing = await hearWords(hub.store, words);
	const heard = once(words, "word");
	assert.equal((await hv(["say", id], "I could not.\n")).code, 0);
	assert.deepEqual(await heard, [{ item: id, text: "I could not." }]);
	hearing.close();

	assert.equal((await hv(["jarvis", "Is Friday free?"])).code, 0);
	const [left] = readdirSync(path.join(workspace, "inbox"));
	assert.equal(readFileSync(path.join(workspace, "inbox", left!), "utf8"), "Is Friday free?\n");
	const answer = path.join(workspace, "outbox/hypervisor/answer.md");
	writeFileSync(answer, "It is.\nAll day.\n");
	utimesSync(answer, new Date("2026-12-20T09:00:00Z"), new Date("2026-12-20T09:00:00Z"));
	const host = path.join(home, ".config/hypervisor/host");
	mkdirSync(path.dirname(host), { recursive: true });
	writeFileSync(host, "elsewhere\n");
	assert.match((await hv(["fetch"])).out, /^Nothing fetched here: the hypervisor runs on elsewhere until the lead has first moved/);
	writeFileSync(host, `${hostname()}\n`);
	assert.equal((await hv(["fetch"])).out.trim().split("\n").at(-1), "1 from Jarvis left in the hypervisor's inbox.");
	assert.deepEqual(readdirSync(path.dirname(answer), { recursive: true }), [`.held-${hostname()}`], "no message is left there");
	const told = readdirSync(path.join(hub.store, "inbox")).map((name) => JSON.parse(readFileSync(path.join(hub.store, "inbox", name), "utf8")));
	assert.deepEqual(told.map(({ from, text, ping }) => [from, text, ping]), [["jarvis", "(written Sun, 20 Dec 2026, 10:00 CET) It is.\nAll day.", false]]);

	// A message longer than `sessions tell` takes, once mx has a record of the hypervisor.
	const mx = path.join(home, ".local/state/mx"), session = "y6m6w6kymk7k779w", known = sessionOf(hub.store, "hv");
	mkdirSync(path.join(mx, "sessions/ids"), { recursive: true });
	writeFileSync(path.join(mx, "sessions/ids", known), session);
	writeFileSync(path.join(mx, `sessions/${session}.json`), JSON.stringify({ id: session, code: "y6m6", names: ["hypervisor"], contexts: [{ id: known, harness: "pi", since: 1000, why: "new" }], origin: null, held: null, machine: { host: hostname(), moves: 0 }, cwd: "/", runs_on: { model: "", effort: "" }, context: null }));
	const long = `${"It is a long day. ".repeat(600)}The end.`;
	writeFileSync(answer, long);
	assert.equal((await hv(["fetch"])).out.trim().split("\n").at(-1), "1 from Jarvis left in the hypervisor's inbox.");
	const box = path.join(mx, "mail", session);
	const { body, letter } = JSON.parse(readFileSync(path.join(box, readdirSync(box)[0]!), "utf8"));
	assert.equal(letter, true);
	assert.ok(readFileSync(/Attached: `~\/([^`]+)`/.exec(body)![1]!.replace(/^/, `${home}/`), "utf8").includes(long));

	writeFileSync(answer, "And Saturday.\n");
	writeFileSync(path.join(dir, "lead"), `lead=1 elsewhere ${hostname()}\n`); // it moved while this machine slept
	assert.match((await hv(["fetch"])).out, /^Nothing fetched here: elsewhere leads/);
	assert.ok(readdirSync(path.dirname(answer)).includes("answer.md"));
});
