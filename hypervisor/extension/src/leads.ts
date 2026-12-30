// The hypervisor runs on the machine that leads (`lead --help`), and ends once this one hears that another does.

import { execFile } from "node:child_process";
import { mkdirSync, watch } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

export interface LeadConfig {
	/** The directory whose file `heard` holds the last lead this machine has heard of (`leading.py`). */
	dir: string;
	/** Whether another machine leads. */
	elsewhere: () => Promise<boolean>;
	/** Ends the hypervisor. */
	end: () => void;
}

const LEAD = fileURLToPath(new URL("../../../bin/lead", import.meta.url));
/** `lead _may`'s exit where another machine leads. */
const ELSEWHERE = 3;

export const leadOf = (home: string): LeadConfig => ({
	dir: process.env.LEAD_DIR ?? path.join(process.env.XDG_STATE_HOME ?? path.join(home, ".local/state"), "mx/lead"),
	elsewhere: () => new Promise((resolve) => execFile(LEAD, ["_may"], (error) => resolve(error?.code === ELSEWHERE))),
	end: () => void process.kill(process.pid, "SIGTERM"), // by which pi lets go of its memory, as `hv stop` has it
});

/** Watches who leads until the function it returns is called. */
export function whileItLeads({ dir, elsewhere, end }: LeadConfig, failed: (error: unknown) => void): () => void {
	const look = () => void elsewhere().then((so) => so && end(), failed);
	mkdirSync(dir, { recursive: true });
	const watcher = watch(dir, { persistent: false }, (_, file) => file === "heard" && look());
	watcher.on("error", failed);
	look(); // it may have moved while pi started
	return () => watcher.close();
}
