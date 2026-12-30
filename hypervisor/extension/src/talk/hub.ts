// The hub, as a talk uses it beside its queue: a page's text, and max's answer typed into the session that asked, as the
// hub's own page types one.

import http from "node:http";
import { type HubConfig, type Item, plain, relayed } from "../queue.ts";
import { by } from "../inbox.ts";
import { type Answer, HYPERVISOR } from "./core.ts";

/** The hub waits on the session's screen to take the text, twice, before it answers. */
const TYPE_MS = 60_000;

/** An answer as its session reads it: his words, that they were spoken, and what they were said to. */
function spokenAnswer(handle: string | undefined, { words, asked, confirmed, instead, perhaps, takesBack }: Answer): string {
	if (takesBack) return `max takes this back, which was typed here from a talk with him by voice: "${words}". He says that it was not meant for you: do nothing on it, and undo what you began because of it.${handle === undefined ? "" : ` ${handle} is still open.`}`;
	const note = [
		"max said this aloud, in a talk; the wording is the transcription's, so a name or a term in it may be misheard.",
		asked && `What he heard just before: "${asked}"`,
		instead && `It was first taken for an answer to "${instead}", and he did not mean it for that.`,
		perhaps && `Nobody could tell whom he said it to; it may be about "${perhaps}".`,
		confirmed && `Before it was sent he was told: "${confirmed.saidBack}" He said: "${confirmed.yes}"`,
	];
	return `${handle === undefined ? "" : `${handle}: `}${words}\n\n(${note.filter(Boolean).join(" ")})`;
}

/** Gives `answer` to the session that asked, or to the hypervisor's window what is for the hypervisor, puts an item off or is on one no session asked; throws with why it did not get there. */
export async function deliver(config: HubConfig, tell: (text: string) => Promise<void>, item: Item | undefined, answer: Answer): Promise<void> {
	if (answer.item === HYPERVISOR.id) return tell(`In a talk by voice, max said to you: ${spokenAnswer(undefined, answer)}`);
	if (!item) throw new Error("nothing waits on it any more");
	if (answer.later) return tell(`In a talk by voice, max ${answer.takesBack ? "wants back on his list what he put off, so do not put it off, or take that back" : "puts this off; do it now, for he waits to hear until when"}, ${by("ranking")}: "${item.title}" (${item.id}). ${spokenAnswer(undefined, { ...answer, takesBack: false })}`);
	if (!item.asked) return tell(`On "${item.title}" (${item.id}): ${spokenAnswer(undefined, answer)}`);
	const { unit, handle, peer } = item.asked;
	const { token } = (await ask(config, "GET", "/api/token")) as { token: string };
	await ask(config, "POST", `${peer === undefined ? "" : relayed(peer)}/api/type`, { unit, text: spokenAnswer(handle, answer) }, token);
}

/** The text of a page the hub serves, by the file:// address a session links it by, on `peer` where it is not this host's. */
export async function pageText(config: HubConfig, href: string, peer?: string): Promise<string> {
	if (!href.startsWith("file://")) throw new Error(`${href} is no file of ours, and nothing else is opened`);
	const page = await fetched(config, "GET", `${peer === undefined ? "" : relayed(peer)}/f${new URL(href).pathname}`);
	if (page.status !== 200) throw new Error(`the hub answered ${page.status} for it`);
	return /^\s*</.test(page.text) ? plain(page.text.replace(/<(script|style|svg|head)\b[\s\S]*?<\/\1>/gi, " ")) : page.text;
}

/** Asks the hub, and answers with its JSON; throws with what it said where it refused, its whole answer as the cause. */
export async function ask(config: HubConfig, method: string, path: string, body?: object, token?: string): Promise<unknown> {
	const { status, text } = await fetched(config, method, path, body, token);
	const said = parse(text);
	if (status === 200) return said;
	throw new Error(typeof said?.error === "string" ? said.error : `the hub answered ${status}`, { cause: said });
}

function fetched(config: HubConfig, method: string, path: string, body?: object, token?: string): Promise<{ status?: number; text: string }> {
	return new Promise((resolve, reject) => {
		const headers = { ...(body ? { "Content-Type": "application/json" } : {}), ...(token ? { "X-Hub-Token": token } : {}) };
		const asked = http.request({ socketPath: config.socket, method, path, headers, agent: false, signal: AbortSignal.timeout(TYPE_MS) }, (answer) => {
			const chunks: Buffer[] = [];
			answer.on("data", (chunk: Buffer) => chunks.push(chunk));
			answer.on("error", reject);
			answer.on("end", () => resolve({ status: answer.statusCode, text: Buffer.concat(chunks).toString() }));
		});
		asked.on("error", (error) => reject(new Error(`the hub does not answer (${error.message})`)));
		asked.end(body && JSON.stringify(body));
	});
}

function parse(text: string): { error?: unknown } | undefined {
	try {
		return JSON.parse(text);
	} catch {
		return undefined;
	}
}
