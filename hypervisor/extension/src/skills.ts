// The hypervisor's skills: what only some of its turns need, each a folder with a SKILL.md, in pi's format, under `live/`.
// A message that starts such a turn names the skill, and the turn's requests carry its text (`carrying` in `transcript.ts`).

import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { formatSkillsForPrompt, loadSkillsFromDir, stripFrontmatter } from "@earendil-works/pi-coding-agent";

const LIVE = fileURLToPath(new URL("../../live", import.meta.url));

/** pi leaves out a skill it cannot parse, and a turn that needs it would go on without its text. */
function skills() {
	const { skills, diagnostics } = loadSkillsFromDir({ dir: LIVE, source: "hypervisor" });
	if (diagnostics.length) throw new Error(diagnostics.map(({ path, message }) => `${path}: ${message}`).join("\n"));
	return skills;
}

/** How a message names the skill its turn goes by. `bin/drain` words its ping so too. */
export const by = (skill: string) => `by your skill ${skill}`;

/** Each skill's name, description and file, as pi lists them in a system prompt. */
export const listed = () => formatSkillsForPrompt(skills()).trim();

/** Each skill's text, by its name. */
export const texts = () => new Map(skills().map(({ name, filePath }) => [name, stripFrontmatter(readFileSync(filePath, "utf8")).trim()]));
