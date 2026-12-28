// A stand-in for the container hub: it answers on a unix socket as the real one does (dotfiles, bin/container-hub).

import { mkdtempSync, readFileSync, realpathSync, rmSync } from "node:fs";
import http from "node:http";
import { tmpdir } from "node:os";
import path from "node:path";
import type { TestContext } from "node:test";
import { queueTools } from "../src/tools.ts";
import { resultText } from "./helpers.ts";

/** A hub of the test's own whose answers, by path, the test sets, and those to an act by `acted`. `tell` sends an event to the streams of one path, and `hangUp` ends them. The tools and the hub share `clock`. */
export async function standInHub(t: TestContext, answers: Record<string, object>, clock = Date.now, acted: (body: object, token: unknown) => { status: number; body: object } = () => ({ status: 404, body: { error: "no act is stood in for" } })) {
	const dir = realpathSync(mkdtempSync(path.join(tmpdir(), "hv-hub-")));
	const socket = path.join(dir, "hub.sock");
	const store = path.join(dir, "store");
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
		if (request.method === "POST") {
			let sent = "";
			request.on("data", (chunk) => (sent += chunk));
			request.on("end", () => {
				const { status, body } = acted(JSON.parse(sent), request.headers["x-hub-token"]);
				response.writeHead(status, { "Content-Type": "application/json" });
				response.end(JSON.stringify(body));
			});
			return;
		}
		const said = answers[request.url!];
		response.writeHead(said ? 200 : 502, { "Content-Type": "application/json" });
		response.end(JSON.stringify(said ?? { error: "silent" }));
	});
	const start = () => new Promise<void>((resolve) => server.listen(socket, resolve));
	t.after(() => {
		server.closeAllConnections();
		server.close();
		rmSync(dir, { recursive: true, force: true });
	});
	const [waiting, judge, act] = queueTools({ socket }, store, clock);
	const call = (tool: typeof waiting, params: object) => tool.execute("call", params as never, undefined, undefined, undefined as never).then(resultText);
	return {
		config: { socket },
		store,
		answers,
		start,
		streams: (address: string) => at(address).size,
		tell: (type: string, address = "/events") => at(address).forEach((stream) => stream.write(`data: ${JSON.stringify({ type })}\n\n`)),
		hangUp: (address = "/events") => at(address).forEach((stream) => stream.end()),
		waiting: (params = {}) => call(waiting, params),
		act: (params: object) => call(act, params),
		judge: (...judgments: object[]) => call(judge, { judgments }),
		file: () => JSON.parse(readFileSync(path.join(store, "judgments.json"), "utf8")) as Record<string, Record<string, unknown>>,
	};
}
