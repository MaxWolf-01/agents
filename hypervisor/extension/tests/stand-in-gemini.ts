// A stand-in for Google's Live API as its reference has it (https://ai.google.dev/api/live): a line opens with a setup, a
// turn is answered with sound, its transcript and what it cost, and one without context window compression ends once 15
// minutes of sound have come in.

import { once } from "node:events";
import type { AddressInfo } from "node:net";
import type { TestContext } from "node:test";
import { type WebSocket, WebSocketServer } from "ws";

const PATH = "/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent";
/** Bytes of a minute of what it hears: 16 kHz, 16 bit, mono. */
const MINUTE = 60 * 16_000 * 2;
const LONGEST = 15 * MINUTE;

/** `says` is what it answers each turn with. The first `refuses` lines end for the quota. */
export async function standInGemini(t: TestContext, { key, says, refuses = 0 }: { key: string; says: string; refuses?: number }) {
	const server = new WebSocketServer({ port: 0, host: "127.0.0.1" });
	await once(server, "listening");
	t.after(() => {
		for (const line of server.clients) line.terminate();
		server.close();
	});
	/** The addresses it was asked at, and all it was sent. */
	const asked: string[] = [];
	const got: Record<string, any>[] = [];
	let line: WebSocket | undefined;
	const send = (message: object) => line!.send(JSON.stringify(message));
	server.on("connection", (socket, request) => {
		line = socket;
		asked.push(request.url!);
		if (request.url !== PATH || request.headers["x-goog-api-key"] !== key) return socket.close(1008, "API key not valid.");
		let heard = 0;
		let compresses = false;
		socket.on("message", (data) => {
			const message = JSON.parse(String(data));
			got.push(message);
			if (message.setup) {
				if (refuses-- > 0) return socket.close(1011, "You exceeded your current quota, please check your plan and billing details.");
				compresses = message.setup.contextWindowCompression?.slidingWindow !== undefined;
				send({ setupComplete: {} });
			} else if (message.realtimeInput?.audio) {
				heard += Buffer.byteLength(message.realtimeInput.audio.data, "base64");
				if (heard > LONGEST && !compresses) socket.close(1011, "Deadline expired before operation could complete.");
			} else if (message.clientContent?.turnComplete) {
				send({ serverContent: { modelTurn: { parts: [{ inlineData: { mimeType: "audio/pcm;rate=24000", data: Buffer.alloc(480).toString("base64") } }] } } });
				send({ serverContent: { outputTranscription: { text: says } } });
				send({ serverContent: { turnComplete: true }, usageMetadata: { promptTokensDetails: [{ modality: "TEXT", tokenCount: 1_000_000 }, { modality: "AUDIO", tokenCount: 1_000_000 }], responseTokensDetails: [{ modality: "AUDIO", tokenCount: 1_000_000 }] } });
			}
		});
	});
	return { url: `http://127.0.0.1:${(server.address() as AddressInfo).port}`, asked, got, send };
}
