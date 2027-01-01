// The hypervisor's shell: pi's bash tool as every pi session of mx's has it, under `job`.

import { existsSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import type { ExtensionAPI, ToolDefinition } from "@earendil-works/pi-coding-agent";
import { bashUnderJob } from "../../../mx/adapters/pi/job.ts";
import { AGENT_TIMEZONE } from "./time.ts";

/** What the hypervisor's own pi runs by and signs in with, which a command, another pi among them, is not to run by. */
const OWN = ["PI_CODING_AGENT_DIR", "PI_CACHE_RETENTION", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_OAUTH_TOKEN", "ANTHROPIC_API_KEY"];
/** `hv` and `drain`, which only max's machines have; mx's own commands are on every pi session's path. */
const BIN = fileURLToPath(new URL("../../../bin", import.meta.url));

/** Where NixOS keeps the zones. Without `TZDIR` its programs find none there, and take a zone they do not find for UTC without a word. */
const NIXOS_ZONES = "/etc/zoneinfo";

/** The bash tool of the hypervisor, whose commands run in the mx session `session`. */
export function shell(pi: ExtensionAPI, session: string): ToolDefinition {
	const adapted = (env: NodeJS.ProcessEnv) => ({ ...Object.fromEntries(Object.entries(env).filter(([name]) => !OWN.includes(name))), PI_SESSION_ID: session, TZ: AGENT_TIMEZONE, ...(!env.TZDIR && existsSync(NIXOS_ZONES) && { TZDIR: NIXOS_ZONES }), PATH: [BIN, env.PATH].join(path.delimiter) });
	return bashUnderJob(pi, adapted) as unknown as ToolDefinition;
}
