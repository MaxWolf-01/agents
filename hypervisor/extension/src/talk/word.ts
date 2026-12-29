// The hypervisor's word into the talk that runs, over a socket in the store: a talk hears of all else it waits for from
// the hub. With no talk to hear it nothing is kept, and the hypervisor learns that.

import { EventEmitter } from "node:events";
import { mkdirSync, rmSync } from "node:fs";
import http from "node:http";
import path from "node:path";
import { ask } from "./hub.ts";

const socketOf = (store: string) => path.join(store, "talk.sock");

/** What the hypervisor says in a talk, on an item of the queue. */
export interface Word {
	item: string;
	text: string;
}
/** Emits a `word` for each. */
export type Words = EventEmitter<{ word: [Word] }>;

/** Says `word` in the talk that runs; throws where none does. */
export async function say(store: string, word: Word): Promise<void> {
	await ask({ socket: socketOf(store) }, "POST", "/", word).catch((error: Error) => {
		throw new Error("no talk runs now, so max does not hear it", { cause: error });
	});
}

/** Hands what is said to `store`'s talk to whoever listens on `words`. */
export async function hearWords(store: string, words: Words): Promise<{ close(): void }> {
	const server = http.createServer(async (request, response) => {
		const chunks: Buffer[] = [];
		for await (const chunk of request) chunks.push(chunk);
		const heard = words.emit("word", JSON.parse(Buffer.concat(chunks).toString()) as Word);
		response.writeHead(heard ? 200 : 409, { "Content-Type": "application/json" }).end("{}");
	});
	const socket = socketOf(store);
	mkdirSync(store, { recursive: true });
	// One that was killed leaves its socket behind.
	rmSync(socket, { force: true });
	await new Promise<void>((ready, refused) => server.once("error", refused).listen(socket, ready));
	return { close: () => void server.close() };
}
