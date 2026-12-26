// How the hypervisor answers a talk: a socket in the store that is there while a talk's process runs.

import { rmSync } from "node:fs";
import net from "node:net";
import path from "node:path";
import { Type } from "typebox";
import { defineTool, type ToolDefinition } from "@earendil-works/pi-coding-agent";

const socketOf = (store: string) => path.join(store, "talk.sock");
const NOBODY = "No talk is on, so max did not hear it. Tell him where he reads you.";

/** The answer_aloud tool: has the voice of the talk that is on say something to max. */
export function answerAloudTool(store: string): ToolDefinition {
	return defineTool({
		name: "answer_aloud",
		label: "Answer aloud",
		description: "Answer what max asked in a talk by voice that is on now, by the ask his question names. The voice says it to him in its own words: one to three short spoken sentences, with no markup, path or id. Several answers to one ask are said one after another.",
		parameters: Type.Object({ ask: Type.String({ description: "The ask, as the question names it." }), text: Type.String({ description: "What he is to hear." }) }),
		execute: async (_id, said) => ({ content: [{ type: "text" as const, text: await reply(store, said) }], details: undefined }),
	}) as ToolDefinition;
}

/** Hands `said` to the talk that is on, and answers with what became of it. */
export function reply(store: string, said: { ask: string; text: string }): Promise<string> {
	return new Promise((resolve) => {
		const line = net.connect(socketOf(store), () => line.end(JSON.stringify(said)));
		let answer = "";
		line.on("data", (chunk) => (answer += chunk));
		line.on("error", () => resolve(NOBODY));
		line.on("close", () => resolve(answer || NOBODY));
	});
}

/** Takes the hypervisor's answers for as long as the process runs; `told` says whether a talk is on to hear one. */
export async function takeReplies(store: string, told: (ask: string, text: string) => boolean): Promise<() => void> {
	const at = socketOf(store);
	// One left by a process that was killed answers nothing.
	if (!(await answers(at))) rmSync(at, { force: true });
	const server = net.createServer({ allowHalfOpen: true }, (line) => {
		let text = "";
		line.on("error", () => {});
		line.on("data", (chunk) => (text += chunk));
		line.on("end", () => {
			const said = JSON.parse(text) as { ask: string; text: string };
			line.end(told(said.ask, said.text) ? "The voice says it to max now." : NOBODY);
		});
	});
	await new Promise<void>((ready, refused) => server.once("error", refused).listen(at, ready));
	return () => server.close();
}

const answers = (at: string) =>
	new Promise<boolean>((resolve) => {
		const line = net.connect(at, () => (line.destroy(), resolve(true)));
		line.on("error", () => resolve(false));
	});
