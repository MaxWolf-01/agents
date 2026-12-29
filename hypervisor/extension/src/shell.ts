// The hypervisor's shell: pi's bash tool as every pi session of mx's has it, under `job`, and the end of a job it left running.

import { createHash } from "node:crypto";
import type { ExtensionAPI, ToolDefinition } from "@earendil-works/pi-coding-agent";
import { handsOver } from "../../../mx/adapters/pi/inbox.ts";
import { bashUnderJob } from "../../../mx/adapters/pi/job.ts";
import type { Inbox } from "./inbox.ts";

/** What the hypervisor's own pi runs by and signs in with, which a command, another pi among them, is not to run by. */
const OWN = ["PI_CODING_AGENT_DIR", "PI_CACHE_RETENTION", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_OAUTH_TOKEN", "ANTHROPIC_API_KEY"];

/** The session id a command of the hypervisor whose memory is `profile` has: each start is a new session to pi, and a job outlives it, whose end is the next one's to hear. */
export const sessionOf = (profile: string) => `hypervisor-${createHash("sha256").update(profile).digest("hex").slice(0, 12)}`;

/**
 * The shell of the hypervisor whose memory is `profile`. `arrive` moves what mx sent it, such as a job's end, into `inbox` as
 * pings. pi's own way of giving a message amid a turn tells no extension of it, and memory would miss it.
 */
export function shell(pi: ExtensionAPI, profile: string, inbox: Inbox): { tool: ToolDefinition; arrive: () => Promise<void> } {
	const session = sessionOf(profile);
	const adapted = (env: NodeJS.ProcessEnv) => ({ ...Object.fromEntries(Object.entries(env).filter(([name]) => !OWN.includes(name))), PI_SESSION_ID: session });
	return {
		tool: bashUnderJob(pi, adapted) as unknown as ToolDefinition,
		arrive: handsOver(session, ({ at, from, body }) => inbox.post({ at: at.toISOString(), from: from || "mx", text: body, ping: true })),
	};
}
