import { appendFileSync, readFileSync } from "node:fs";
import type { AssistantMessage } from "@earendil-works/pi-ai";

/** Logs what a model call cost: a turn's as `main`, a summary's as `compactor`. */
export type Usage = (role: "main" | "compactor", reply: AssistantMessage) => void;

/** A line of the usage log, which pi-optchat began and reads too. */
interface Line {
	date: string;
	role: string;
	session?: string;
	provider?: string;
	model: string;
	usage: AssistantMessage["usage"];
}

export function usageLog(file: string, session: string): Usage {
	return (role, { timestamp, provider, model, usage }) => {
		if (!usage.totalTokens) return;
		const line: Line = { date: new Date(timestamp).toISOString(), role, session, provider, model, usage };
		appendFileSync(file, `${JSON.stringify(line)}\n`, { mode: 0o600 });
	};
}

/**
 * The dollars the calls logged in `file` since `since`, an ISO date, cost, or those of one `role` alone; `undefined`
 * where there is no log to read.
 */
export function costSince(file: string, since: string, role?: "main" | "compactor"): number | undefined {
	let text: string;
	try {
		text = readFileSync(file, "utf8");
	} catch {
		return undefined;
	}
	const lines = text.split("\n").flatMap((line) => {
		// A crash can cut a line short.
		try {
			return [JSON.parse(line) as Line];
		} catch {
			return [];
		}
	});
	return lines.reduce((sum, line) => (line.date >= since && (role === undefined || line.role === role) ? sum + line.usage.cost.total : sum), 0);
}
