// `hv rank`: max wants what waits on him ranked now. It leaves the hypervisor the ping a due ranking leaves it (`queue.ts`),
// which reaches it within seconds, or at its next start (`hv` starts it for it).

import { ASKS_RANKING, by, inbox } from "./inbox.ts";

export const USAGE = `usage: hv rank

Has the hypervisor rank what waits on max now, whether or not anything came since the last ranking, and starts it, in its
tmux window and taking nobody there, when it does not run. The next ranking a change brings then waits its time from this
one. The container hub's rank button runs it (container-hub --rank).

It refuses to start the hypervisor where no tmux server runs: one started here would come up before the saved sessions do,
and would end with whatever ran this command.`;

if (import.meta.main) {
	const args = process.argv.slice(2);
	const help = args[0] === "--help" || args[0] === "-h";
	const store = process.env.HV_STORE;
	if (help || args.length || !store) {
		(help ? console.log : console.error)(store || help ? USAGE : `hv rank: HV_STORE is not set; run it as hv rank\n\n${USAGE}`);
		process.exit(help ? 0 : 2);
	}
	await inbox(store).post({ at: new Date().toISOString(), from: ASKS_RANKING, text: `max wants it ranked now, ${by("ranking")}.`, ping: true });
	console.log("Asked the hypervisor for a ranking.");
}
