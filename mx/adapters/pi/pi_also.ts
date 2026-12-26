import { existsSync, readFileSync } from "node:fs";
import { homedir } from "node:os";
import path from "node:path";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

const AGENT = path.join(homedir(), ".pi/agent");

/**
 * Puts the files that `install pi --also` listed right after pi's global AGENTS.md: pi loads one global context file,
 * which has no includes (https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/configuration.md).
 * The TUI is the one mode a person sits at; a subagent is a pi in another mode.
 * Under --no-context-files there is no AGENTS.md to follow, and nothing is added.
 */
export default function (pi: ExtensionAPI) {
	pi.on("before_agent_start", ({ systemPromptOptions: { contextFiles } }, { mode }) => {
		const core = contextFiles.findIndex((file) => file.path === path.join(AGENT, "AGENTS.md"));
		if (mode !== "tui" || core < 0) return;
		const listed = readFileSync(path.join(AGENT, "mx-also.txt"), "utf8").split("\n").filter(Boolean);
		const files = listed.map((file) => file.replace(/^~(?=\/)/, homedir())).filter((file) => existsSync(file));
		contextFiles.splice(core + 1, 0, ...files.map((file) => ({ path: file, content: readFileSync(file, "utf8") })));
	});
}
