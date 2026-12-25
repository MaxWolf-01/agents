// The model call behind each line memory writes: the turns' model, system prompt and tools, so that it reads what the turns cached.

import { clampThinkingLevel, type Message, type Tool } from "@earendil-works/pi-ai";
import type { ExtensionContext } from "@earendil-works/pi-coding-agent";
import { type Ask, cachePayload, type Model } from "memtree";
import type { Usage } from "./usage.ts";

/** The providers' words, as pi passes them on, for a reply the model or a safety filter refused. */
const REFUSALS = /^(refusal|sensitive|content_filter|incomplete\.content_filter|SAFETY|PROHIBITED_CONTENT|BLOCKLIST|SPII|RECITATION)$/;

type PiModel = NonNullable<ExtensionContext["model"]>;

export function summaries(ctx: ExtensionContext, tools: () => Tool[], log: Usage): Model {
	return async (ask, signal, started) => {
		const model = ctx.model;
		if (!model) throw new Error("no model is chosen to write memory's lines with");
		const effort = clampThinkingLevel(model, "low");
		const stream = ctx.modelRegistry.streamSimple(
			model,
			{ systemPrompt: ask.system, messages: ask.messages.map((message) => piMessage(message, model)), tools: tools() },
			{
				sessionId: "hypervisor-summaries",
				signal,
				...(effort === "off" ? {} : { reasoning: effort }),
				onPayload: (payload) => (model.api === "anthropic-messages" ? cachePayload(payload, { end: false }) : payload),
			},
		);
		for await (const event of stream) {
			if (event.type === "start") continue;
			if (event.type !== "error") started();
			break;
		}
		const reply = await stream.result();
		log("compactor", reply);
		if (reply.stopReason === "error" && REFUSALS.test(reply.rawStopReason ?? "")) return { text: reply.errorMessage ?? "", stop: "refused" };
		if (reply.stopReason === "error" || reply.stopReason === "aborted") throw new Error(reply.errorMessage ?? `the call was ${reply.stopReason}`);
		const text = reply.content.flatMap((block) => (block.type === "text" ? [block.text] : [])).join("");
		return reply.stopReason === "length" || reply.content.some((block) => block.type === "toolCall") ? { text, stop: "unfinished" } : { text };
	};
}

/** A message of the request as pi takes it: an answer names the model that gave it. */
function piMessage({ role, content }: Ask["messages"][number], model: PiModel): Message {
	const timestamp = Date.now();
	if (role === "user") return { role, content, timestamp };
	const usage = { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, totalTokens: 0, cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, total: 0 } };
	return { role, content: content.filter((block) => block.type === "text"), api: model.api, provider: model.provider, model: model.id, usage, stopReason: "stop", timestamp };
}
