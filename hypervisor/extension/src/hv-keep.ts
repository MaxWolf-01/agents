// `hv keep`: has the hypervisor run again after a boot and after a crash, on the machine it was started on, until `hv stop`.

import { execFile } from "node:child_process";
import { mkdirSync, watch } from "node:fs";
import { homedir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { oneAtATime } from "./again.ts";
import { ELSEWHERE, leadDirOf, OPEN } from "./leads.ts";

export const USAGE = `usage: hv keep [--again SECONDS]

Keeps the hypervisor running where it was started and hv stop has not ended it since: starts it again once it has ended,
by a crash or a quit, and after a boot. It waits until a tmux server runs, whose saved sessions are restored first, and
until this machine leads (leader --help). After a start that failed, or that did not last SECONDS (default 60), it waits
SECONDS before the next, or until one of those changes. It runs until it is ended, which leaves the hypervisor as it is;
a systemd user service runs it.`;

const HV = fileURLToPath(new URL("../../hv", import.meta.url));
export interface Kept {
	/** Starts the hypervisor where it does not run: its process, or undefined where something has to change first that `changed` tells. */
	start(): Promise<number | undefined>;
	/** Settles once that process has ended. */
	ended(pid: number): Promise<void>;
	/** Calls `look` at each change that may let it start; what it returns ends that. */
	changed(look: () => void): () => void;
}

/** Keeps the hypervisor running until the function it returns is called. After a start that failed or did not last `againMs`, the next comes that much later, or with a change: what broke it may give no notice of its end. */
export function keep({ start, ended, changed }: Kept, failed: (error: unknown) => void, againMs: number): () => void {
	let stopped = false;
	let follows = false;
	let again: NodeJS.Timeout | undefined;
	const look = oneAtATime(async () => {
		if (follows) return;
		clearTimeout(again);
		const later = () => void (stopped || (again = setTimeout(look, againMs)));
		try {
			const pid = await start();
			if (pid === undefined) return;
			follows = true;
			const since = performance.now();
			ended(pid)
				.then(() => performance.now() - since >= againMs, (error) => void failed(error))
				.then((lasted) => {
					follows = false;
					if (lasted) look();
					else later();
				});
		} catch (error) {
			failed(error);
			later();
		}
	}, () => stopped);
	const unwatch = changed(look);
	look();
	return () => {
		stopped = true;
		clearTimeout(again);
		unwatch();
	};
}

/** What in the lead's directory lets it start: who leads, whether anybody has said so since the boot, and that it was started. */
const TELLS = ["heard", "said", "began", "hypervisor-on"];

const live = (): Kept => ({
	start: () =>
		new Promise((resolve, reject) =>
			execFile(HV, ["start", "--kept"], (error, out, why) => {
				if (error && error.code !== ELSEWHERE && error.code !== OPEN) return reject(new Error(why.trim() || String(error)));
				if (!out.trim()) console.error(`hv keep: waits: ${why.trim()}`);
				resolve(out.trim() ? Number(out) : undefined);
			}),
		),
	// It exits with an error where the process is gone already.
	ended: (pid) => new Promise((resolve, reject) => execFile("waitpid", [String(pid)], (error) => (error?.code === "ENOENT" ? reject(error) : resolve()))),
	changed(look) {
		const lead = leadDirOf(homedir());
		const tmux = path.join(process.env.TMUX_TMPDIR || "/tmp", `tmux-${process.getuid!()}`);
		mkdirSync(lead, { recursive: true });
		mkdirSync(tmux, { recursive: true, mode: 0o700 }); // tmux takes no directory that others can enter
		// tmux changes the mode of its socket at each attach and detach.
		const watchers = [watch(lead, (_, file) => void (TELLS.includes(String(file)) && look())), watch(tmux, (event) => void (event === "rename" && look()))];
		return () => watchers.forEach((watcher) => watcher.close());
	},
});

if (import.meta.main) {
	const args = process.argv.slice(2);
	const seconds = !args.length ? 60 : args.length === 2 && args[0] === "--again" ? Number(args[1]) : NaN;
	if (!(seconds > 0)) {
		const help = args[0] === "--help" || args[0] === "-h";
		(help ? console.log : console.error)(USAGE);
		process.exit(help ? 0 : 2);
	}
	keep(live(), (error) => console.error(`hv keep: tries again in ${seconds} s: ${(error as Error).message}`), seconds * 1000);
}
