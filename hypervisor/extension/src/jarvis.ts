// The seam to Jarvis, max's life assistant on his VPS: the hypervisor leaves a message in Jarvis's inbox, and `hv fetch`
// brings Jarvis's messages to the hypervisor into its inbox. Both go over ssh with a key of the hypervisor's own, whose
// forced command on the VPS is `hypervisor/jarvis-mailbox`: the key can do what that script does and nothing else. The
// VPS cannot open a connection to max's machines, so the one the hypervisor runs on pulls.

import { existsSync } from "node:fs";
import { mkdir, rename, rm, writeFile } from "node:fs/promises";
import { homedir, hostname } from "node:os";
import path from "node:path";
import { run } from "./run.ts";

/** How a machine reaches the mailbox: the ssh host, the key whose forced command it is, and the name by which the mailbox holds messages for it. `secret` is the key as max's secrets have it. */
export interface JarvisConfig {
	host: string;
	key: string;
	secret: string;
	machine: string;
}

/** The sender `hv fetch` names Jarvis's messages by. */
export const JARVIS = "jarvis";
const SSH_TIMEOUT_MS = 30_000;

/** The configuration from the environment. */
export function jarvisFromEnvironment(): JarvisConfig {
	return { host: process.env.HV_JARVIS_HOST ?? "jarvis", key: process.env.HV_JARVIS_KEY ?? path.join(homedir(), ".ssh/hypervisor-jarvis"), secret: path.join(homedir(), ".dotfiles/secrets/creds/raw/hypervisor-jarvis"), machine: hostname() };
}

/** Leaves `message` in Jarvis's inbox, where it waits for Jarvis's next wake, and says under what name. */
export async function tellJarvis(config: JarvisConfig, message: string): Promise<string> {
	if (!message.trim()) throw new Error("the message is empty");
	const name = (await mailbox(config, ["tell"], `${message.trim()}\n`)).trim();
	return `Left in Jarvis's inbox as ${name}; Jarvis reads it at its next wake.`;
}

/**
 * Moves every message Jarvis left the hypervisor from its outbox to `leave`, oldest first, each with
 * when Jarvis wrote it, and only then deletes them on the VPS. The mailbox holds what it gave this machine for it alone, so a
 * run that stops in between leaves them to arrive again, here, never lost. Returns how many arrived.
 */
export async function fetchFromJarvis(config: JarvisConfig, leave: (message: { at: string; text: string }) => Promise<void>): Promise<number> {
	const messages = (await mailbox(config, ["fetch", config.machine]))
		.split("\n")
		.filter(Boolean)
		.map((line) => {
			const [name, mtime, text] = line.split(" ");
			return { name, at: new Date(Number(mtime) * 1000).toISOString(), text: Buffer.from(text ?? "", "base64").toString("utf8").trim() };
		});
	for (const { at, text } of messages) if (text) await leave({ at, text });
	if (messages.length) await mailbox(config, ["delete", config.machine, ...messages.map((m) => m.name)]);
	return messages.length;
}

/**
 * Runs one request of the mailbox's on the VPS, with the mailbox key offered first and no prompt to answer. A
 * `Host *` IdentityFile in max's ssh config is offered too, and the agent's keys go before every file, so with the
 * agent on, max's own key logs in as root and the request runs in his shell instead of the mailbox.
 */
async function mailbox({ host, key, secret }: JarvisConfig, request: string[], input?: string): Promise<string> {
	if (!existsSync(key)) await takeKey(key, secret);
	const ssh = ["-i", key, "-o", "StrictHostKeyChecking=accept-new", "-o", "IdentitiesOnly=yes", "-o", "IdentityAgent=none", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", host, ...request];
	try {
		return await run("ssh", ssh, { input, timeout: SSH_TIMEOUT_MS });
	} catch (error) {
		throw new Error(`Jarvis's mailbox on ${host}, ${request[0]}: ${(error as Error).message.replace(/^ssh -i: /, "")}`);
	}
}

/** Puts the key where ssh reads it, from max's secrets. */
async function takeKey(key: string, secret: string): Promise<void> {
	if (!existsSync(secret)) throw new Error(`no mailbox key at ${key}, and none in max's secrets to take there (${secret}); hypervisor/jarvis-mailbox says how one is made`);
	const text = await run("sops", ["decrypt", secret]).catch((error: Error) => {
		throw new Error(`no mailbox key at ${key}, and the one in max's secrets cannot be read: ${error.message}`);
	});
	const coming = `${key}.${process.pid}`;
	try {
		await mkdir(path.dirname(key), { recursive: true, mode: 0o700 });
		await writeFile(coming, text, { mode: 0o600 });
		await rename(coming, key);
	} finally {
		await rm(coming, { force: true });
	}
}
