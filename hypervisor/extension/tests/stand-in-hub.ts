// A stand-in for the container hub: it answers on a unix socket as the real one does (dotfiles, bin/container-hub).

import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, realpathSync, rmSync } from "node:fs";
import http from "node:http";
import { tmpdir } from "node:os";
import path from "node:path";
import type { TestContext } from "node:test";
import { act, type Act } from "../src/acts.ts";
import { judged } from "../src/hv-judge.ts";
import { listed } from "../src/hv-waiting.ts";
import type { Given } from "../src/queue.ts";

/** A hub of the test's own whose answers, by path, the test sets, one with an `error` a refusal; `posted` holds what it was sent. `tell` sends an event to the streams of one path, and `hangUp` ends them. The commands and the hub share `clock`. */
export async function standInHub(t: TestContext, answers: Record<string, object>, clock = Date.now) {
	const dir = realpathSync(mkdtempSync(path.join(tmpdir(), "hv-hub-")));
	const socket = path.join(dir, "hub.sock");
	const store = path.join(dir, "store");
	const posted: Record<string, unknown>[] = [];
	const read: string[] = [];
	const streams = new Map<string, Set<http.ServerResponse>>();
	const at = (address: string) => streams.get(address) ?? streams.set(address, new Set()).get(address)!;
	const server = http.createServer((request, response) => {
		if (request.url!.endsWith("/events")) {
			response.writeHead(200, { "Content-Type": "text/event-stream" });
			response.write('retry: 1000\n: connected\n\ndata: {"type": "code"}\n\n');
			at(request.url!).add(response);
			response.on("close", () => at(request.url!).delete(response));
			return;
		}
		read.push(request.url!);
		const said = answers[request.url!];
		const body: Buffer[] = [];
		request.on("data", (chunk: Buffer) => body.push(chunk));
		request.on("end", () => {
			if (request.method === "POST") {
				assert.equal(request.headers["x-hub-token"], (answers["/api/token"] as { token: string }).token);
				posted.push({ path: request.url!, ...JSON.parse(Buffer.concat(body).toString()) });
			}
			response.writeHead(!said ? 502 : "error" in said ? 409 : 200, { "Content-Type": "application/json" });
			response.end(JSON.stringify(said ?? { error: "silent" }));
		});
	});
	const start = () => new Promise<void>((resolve) => server.listen(socket, resolve));
	t.after(() => {
		server.closeAllConnections();
		server.close();
		rmSync(dir, { recursive: true, force: true });
	});
	/** The item as the last listing showed it, by its id: what a judgment takes back. */
	const seen = new Map<string, string>();
	return {
		config: { socket },
		store,
		answers,
		posted,
		start,
		reads: (address: string) => read.filter((url) => url === address).length,
		streams: (address: string) => at(address).size,
		tell: (type: string, address = "/events") => at(address).forEach((stream) => stream.write(`data: ${JSON.stringify({ type })}\n\n`)),
		hangUp: (address = "/events") => at(address).forEach((stream) => stream.end()),
		waiting: async ({ id }: { id?: string } = {}) => {
			const text = await listed({ socket }, store, id, clock());
			for (const item of text.split("\n\n")) if (item.includes("\n  of: ")) seen.set(item.split("\n")[0]!, item.split("\n  of: ")[1]!);
			return text;
		},
		act: (asked: Act) => act({ socket }, asked),
		judge: (...judgments: Omit<Given, "of">[]) => judged({ socket }, store, judgments.map((one) => ({ ...one, of: seen.get(one.id) ?? "" })), clock()),
		file: () => JSON.parse(readFileSync(path.join(store, "judgments.json"), "utf8")) as Record<string, Record<string, unknown>>,
	};
}
