// `hv say`: the hypervisor says something to max in the talk by voice that runs.

import { command, said } from "./said.ts";
import { say } from "./talk/word.ts";

export const USAGE = `usage: hv say <id> <text>...   (or the text on stdin)

Says one or two sentences to max aloud in the talk that runs now, on a thing that waits on him: that he put it off there and you
did not, why, and what you need of him. What you do put off he hears from the talk by itself. Fails where no talk runs.`;

if (import.meta.main)
	await command(USAGE, ([id]) => Boolean(id), async ([item, ...words], store) => {
		const text = await said(words);
		if (!text) throw new Error("the text is empty");
		await say(store, { item: item!, text });
		return "The talk has it, and says it to him.";
	});
