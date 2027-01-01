// The seam to Jarvis: a message hv jarvis sends lands in Jarvis's inbox, and what Jarvis leaves in its outbox
// reaches the hypervisor by `hv fetch`, on one machine. ssh is a stand-in on PATH that runs the real mailbox script, the key's
// forced command, against a workspace in a scratch directory, as sshd would with the request in SSH_ORIGINAL_COMMAND.

import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { chmodSync, existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, realpathSync, rmSync, statSync, utimesSync, writeFileSync } from "node:fs";
import { hostname, tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { after, test } from "node:test";
import { fetchFromJarvis, type JarvisConfig, tellJarvis } from "../src/jarvis.ts";

const MAILBOX = fileURLToPath(new URL("../../jarvis-mailbox", import.meta.url));
const HV = fileURLToPath(new URL("../../hv", import.meta.url));
/** The biggest report the mailbox takes: its `max_bytes`. */
const MAX_BYTES = Number(/^max_bytes=(\d+)$/m.exec(readFileSync(MAILBOX, "utf8"))![1]);
const dir = realpathSync(mkdtempSync(path.join(tmpdir(), "hv-jarvis-")));
after(() => rmSync(dir, { recursive: true, force: true }));

const bin = path.join(dir, "bin");
mkdirSync(bin);
writeFileSync(
	path.join(bin, "ssh"),
	`#!/usr/bin/env bash
# Real ssh offers the agent's keys before -i's, and max's own key logs in as root, past the forced command.
[[ " $* " == *" IdentityAgent=none "* ]] || { echo "ssh: the agent's keys would be offered before the mailbox key" >&2; exit 255; }
while [[ $1 == -* ]]; do shift 2; done
shift
SSH_ORIGINAL_COMMAND="$*" exec ${JSON.stringify(MAILBOX)}
`,
);
chmodSync(path.join(bin, "ssh"), 0o755);
process.env.PATH = `${bin}:${process.env.PATH}`;

/** A VPS of its own: Jarvis's workspace with its inbox, the hypervisor's store on the laptop, and a mailbox key. */
function laptopAndJarvis() {
	const at = mkdtempSync(path.join(dir, "case-"));
	const workspace = path.join(at, "workspace");
	mkdirSync(path.join(workspace, "inbox"), { recursive: true });
	const key = path.join(at, "key");
	writeFileSync(key, "");
	process.env.JARVIS_WORKSPACE = workspace;
	const config: JarvisConfig = { host: "jarvis", key, secret: path.join(at, "secret"), machine: "pc" };
	return { config, workspace, store: path.join(at, "store"), outbox: path.join(workspace, "outbox/hypervisor") };
}

/** Runs the mailbox as the key's forced command, with `request` as what the laptop asked for. */
function mailbox(workspace: string, request: string | undefined, input = "") {
	const env = { ...process.env, JARVIS_WORKSPACE: workspace, SSH_ORIGINAL_COMMAND: request };
	if (request === undefined) delete env.SSH_ORIGINAL_COMMAND;
	return spawnSync(MAILBOX, { env, input, encoding: "utf8" });
}

test("a message hv jarvis sends waits in Jarvis's inbox as one report from the hypervisor, whole and as written", async () => {
	const { config, workspace } = laptopAndJarvis();
	const message = "max's thesis deadline moved to 2026-11-20 (from the jku mail he forwarded).\nPut it in his calendar. — ü ✓";
	const answer = await tellJarvis(config, message);
	const reports = readdirSync(path.join(workspace, "inbox"));
	assert.equal(reports.length, 1, "one report, and no dotfile left behind");
	assert.match(reports[0], /^hypervisor-.*\.md$/);
	assert.equal(readFileSync(path.join(workspace, "inbox", reports[0]), "utf8"), `${message}\n`);
	assert.ok(answer.includes(reports[0]), "the hypervisor learns under what name it waits");
});

test("Jarvis's messages, left while the laptop was off, are left for the hypervisor oldest first, each with when Jarvis wrote it, and leave the outbox", async () => {
	const { config, workspace, store, outbox } = laptopAndJarvis();
	mkdirSync(outbox, { recursive: true });
	// Named against their age, so the order can only come from when Jarvis wrote them.
	writeFileSync(path.join(outbox, "a-later.md"), "The thesis deadline is in your calendar now.\n");
	writeFileSync(path.join(outbox, "b-earlier.md"), "max asked me to tell you: no coding on Sunday.\n");
	utimesSync(path.join(outbox, "a-later.md"), new Date("2026-10-14T08:00:00Z"), new Date("2026-10-14T08:00:00Z"));
	utimesSync(path.join(outbox, "b-earlier.md"), new Date("2026-10-13T21:00:00Z"), new Date("2026-10-13T21:00:00Z"));
	writeFileSync(path.join(outbox, ".being-written.md"), "half a mess");

	const left: { at: string; text: string }[] = [];
	const leave = async (message: (typeof left)[0]) => void left.push(message);
	await assert.rejects(fetchFromJarvis(config, () => Promise.reject(new Error("no inbox"))), /no inbox/);
	assert.equal(await fetchFromJarvis({ ...config, machine: "laptop" }, () => assert.fail("pc has them")), 0, "what one machine could not leave waits for it");
	assert.equal(await fetchFromJarvis(config, leave), 2);
	assert.deepEqual(left, [
		{ at: "2026-10-13T21:00:00.000Z", text: "max asked me to tell you: no coding on Sunday." },
		{ at: "2026-10-14T08:00:00.000Z", text: "The thesis deadline is in your calendar now." },
	]);
	assert.deepEqual(readdirSync(outbox).filter((name) => !name.startsWith(".held-")), [".being-written.md"], "a message Jarvis is still writing stays for the next fetch");
	assert.equal(await fetchFromJarvis(config, leave), 0, "a fetched message arrives once");
	assert.equal(mailbox(workspace, "fetch pc").stdout, "", "and an outbox Jarvis never made fetches nothing");
});

test("of two machines that fetch at the same moment each message reaches one, and what a machine held and never deleted reaches the next after a day", async () => {
	const { config, workspace, outbox } = laptopAndJarvis();
	mkdirSync(outbox, { recursive: true });
	const names = Array.from({ length: 40 }, (_, n) => `m${n}`);
	for (const name of names) writeFileSync(path.join(outbox, name), name);
	const got: string[] = [];
	await Promise.all(["pc", "laptop"].map((machine) => fetchFromJarvis({ ...config, machine }, async ({ text }) => void got.push(text))));
	assert.deepEqual(got.sort(), [...names].sort());

	for (const name of ["a", "b"]) writeFileSync(path.join(outbox, name), name);
	assert.equal(mailbox(workspace, "fetch pc").stdout.trim().split("\n").length, 2, "and pc dies before it has them");
	const yesterday = new Date(Date.now() - 25 * 3600_000);
	utimesSync(path.join(outbox, ".held-pc"), yesterday, yesterday);
	assert.equal(await fetchFromJarvis({ ...config, machine: "laptop" }, async () => {}), 2);
});

test("the mailbox key runs tell, fetch and delete of an outbox message, and refuses a shell or any other path", () => {
	const { workspace, outbox } = laptopAndJarvis();
	mkdirSync(outbox, { recursive: true });
	writeFileSync(path.join(workspace, "secret"), "x");
	for (const request of [undefined, "", "bash", "cat /etc/shadow", "delete pc ../secret", "delete pc ../../workspace/secret", "delete pc *", "delete .. secret", "fetch", "fetch ../..", "fetch .held-pc", "tell; rm -rf /"]) {
		const ran = mailbox(workspace, request, "hello");
		assert.notEqual(ran.status, 0, `${request} is refused`);
	}
	assert.deepEqual(readdirSync(workspace).sort(), ["inbox", "outbox", "secret"]);
	assert.deepEqual(readdirSync(path.join(workspace, "inbox")), []);
});

test("an empty message and one over the mailbox's limit leave nothing in Jarvis's inbox", async () => {
	const { config, workspace } = laptopAndJarvis();
	for (const input of ["", "x".repeat(MAX_BYTES + 1)]) assert.notEqual(mailbox(workspace, "tell", input).status, 0);
	await assert.rejects(tellJarvis(config, "  \n"), /empty/);
	assert.deepEqual(readdirSync(path.join(workspace, "inbox")), []);
});

test("a machine without the mailbox key takes it from max's secrets, and says which is missing where they have none or cannot be read", async () => {
	const { config, workspace } = laptopAndJarvis();
	const fresh = { ...config, key: path.join(dir, "fresh/.ssh/hypervisor-jarvis") };
	await assert.rejects(tellJarvis(fresh, "hi"), /no mailbox key at .*fresh.*, and none in max's secrets to take there \(.*secret\)/);
	writeFileSync(config.secret, "sealed");
	const sops = path.join(bin, "sops");
	writeFileSync(sops, `#!/bin/sh\necho "no age key" >&2; exit 128\n`, { mode: 0o755 });
	await assert.rejects(tellJarvis(fresh, "hi"), /cannot be read: .*no age key/);
	assert.equal(existsSync(fresh.key), false);
	writeFileSync(sops, `#!/bin/sh\n[ "$*" = "decrypt ${config.secret}" ] && echo "the key"\n`, { mode: 0o755 });
	await tellJarvis(fresh, "hi");
	assert.deepEqual([readFileSync(fresh.key, "utf8"), statSync(fresh.key).mode & 0o777], ["the key\n", 0o600]);
	assert.equal(readdirSync(path.join(workspace, "inbox")).length, 1);
});

test("hv fetch leaves Jarvis's messages where the hypervisor runs on another machine, and says which", () => {
	const { config, workspace, outbox } = laptopAndJarvis();
	mkdirSync(outbox, { recursive: true });
	writeFileSync(path.join(outbox, "m"), "for the one that leads");
	const home = path.dirname(workspace);
	const machines = path.join(home, "machines.json");
	writeFileSync(machines, JSON.stringify([hostname(), "laptop"].map((name) => ({ name, queue: "/mx/bin/queue" }))));
	mkdirSync(path.join(home, ".config/hypervisor"), { recursive: true });
	const host = path.join(home, ".config/hypervisor/host");
	const env = { ...process.env, HOME: home, HV_STORE: path.join(home, "store"), HV_JARVIS_KEY: config.key, MACHINES_FILE: machines };
	const fetches = () => spawnSync(HV, ["fetch"], { env, encoding: "utf8" });
	writeFileSync(host, "laptop\n");
	const elsewhere = fetches();
	assert.deepEqual([elsewhere.status, readdirSync(outbox)], [0, ["m"]]);
	assert.match(elsewhere.stdout, /^Nothing fetched here: the hypervisor runs on laptop until the lead has first moved/);
	writeFileSync(host, `${hostname()}\n`);
	assert.match(fetches().stdout, /^1 from Jarvis/);
});
