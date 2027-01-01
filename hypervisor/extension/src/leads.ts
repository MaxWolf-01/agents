// The hypervisor runs on the machine that leads (`leader --help`), and ends once this one hears that another does.

import { execFile } from "node:child_process";
import { mkdirSync, watch } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

export interface LeadConfig {
	/** The directory whose file `heard` holds the last lead this machine has heard of (`leading.py`). */
	dir: string;
	/** Whether another machine leads; it throws where that cannot be told. */
	elsewhere: () => Promise<boolean>;
	/** Ends the hypervisor. */
	end: () => void;
}

const LEADER = fileURLToPath(new URL("../../../bin/leader", import.meta.url));
/** `leader _may`'s exits: where this machine leads, where another does, and where that is still open, as in the middle of a move. */
export const [HERE, ELSEWHERE, OPEN] = [0, 3, 4];
/** How long after a look that could not tell it looks again: what broke it, a checkout half updated say, gives no notice of its end. */
const AGAIN_MS = 60_000;

/** Where a machine keeps what it has heard of the lead (`leading.py`). */
export const leadDirOf = (home: string) => process.env.LEAD_DIR ?? path.join(process.env.XDG_STATE_HOME ?? path.join(home, ".local/state"), "mx/lead");

/** What `leader _may` says of the hypervisor on this machine: whether it may run here, and why not. It throws where that cannot be told. */
export const mayRun = (command = LEADER, ...options: string[]) =>
	new Promise<{ said: number; why: string }>((resolve, reject) =>
		execFile(command, ["_may", ...options], (error, _, why) => {
			const said = error ? error.code : HERE;
			if (said === HERE || said === ELSEWHERE || said === OPEN) resolve({ said, why: why.trim() });
			else reject(error);
		}),
	);

export const leadOf = (home: string, command = LEADER): LeadConfig => ({
	dir: leadDirOf(home),
	elsewhere: async () => (await mayRun(command)).said === ELSEWHERE,
	end: () => void process.kill(process.pid, "SIGTERM"), // by which pi lets go of its memory, as `hv stop` has it
});

/** Watches who leads until `stop` is called. `goesOn` settles with the first look: false where another machine leads. */
export function whileItLeads({ dir, elsewhere, end }: LeadConfig, failed: (error: unknown) => void, againMs = AGAIN_MS): { goesOn: Promise<boolean>; stop: () => void } {
	let again: NodeJS.Timeout | undefined;
	let stopped = false;
	const look = async () => {
		clearTimeout(again);
		try {
			if (!(await elsewhere())) return true;
			if (!stopped) end();
			return false;
		} catch (error) {
			failed(error);
			if (!stopped) again = setTimeout(look, againMs).unref();
			return true;
		}
	};
	mkdirSync(dir, { recursive: true });
	const watcher = watch(dir, { persistent: false }, (_, file) => void (file === "heard" && look()));
	watcher.on("error", failed);
	return {
		goesOn: look(), // it may have moved while pi started
		stop: () => {
			stopped = true;
			clearTimeout(again);
			watcher.close();
		},
	};
}
