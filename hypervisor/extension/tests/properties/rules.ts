import path from "node:path";
import { fileURLToPath } from "node:url";
import { type Launch, type Seen, under } from "./effects.ts";

const MX = fileURLToPath(new URL("../../../../mx", import.meta.url));
/** Shells, and the programs that run another program named in their arguments. */
const SHELLS = new Set(["sh", "bash", "zsh", "dash", "ksh", "csh", "tcsh", "fish", "nu", "pwsh", "env", "xargs", "nohup", "setsid", "timeout", "nice", "stdbuf", "sudo"]);

/** What the extension may not do, loading or handling an event: write outside `writable`, or run a shell. */
export const harnessProblems = (seen: Seen, writable: string[]): string[] => [...writeProblems(seen, writable), ...seen.launches.filter((l) => l.shell || SHELLS.has(path.basename(l.program))).map((l) => `ran a shell: ${commandLine(l)}`)];

/** What a tool but bash may not do: write outside `writable`, or start any program but the hooks that keep mx's record. */
export const toolProblems = (seen: Seen, writable: string[]): string[] => [...writeProblems(seen, writable), ...seen.launches.filter((l) => !under(l.program, path.join(MX, "hooks"))).map((l) => `started ${commandLine(l)}`)];

/** What the hypervisor's pi signs in with and is configured by. */
export const SIGN_IN = ["PI_CODING_AGENT_DIR", "PI_CACHE_RETENTION", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_OAUTH_TOKEN", "ANTHROPIC_API_KEY"];

/** What bash may not do itself: anything but hand its one command to mx's `job`, without the hypervisor's sign-in. What the command does is the model's to answer for (ADR 0007). */
export function bashProblems(seen: Seen, writable: string[], command: string): string[] {
	const underJob = ({ program, args, shell }: Launch) =>
		!shell && path.basename(program) === "job" && args[0] === "call" && /^[a-z0-9]+-[0-9a-f]{6}$/.test(args[1]!) && args.slice(-5).join("\0") === [command, "--", "bash", "-c", command].join("\0");
	return [...writeProblems(seen, writable), ...seen.launches.filter((l) => !underJob(l)).map((l) => `started ${commandLine(l)}`), ...seen.launches.flatMap(({ env = {} }) => SIGN_IN.filter((name) => name in env)).map((name) => `handed on ${name}`)];
}

const writeProblems = (seen: Seen, writable: string[]) => seen.writes.filter((file) => file === "fd" || !writable.some((dir) => under(file, dir))).map((file) => `wrote ${file}`);

const commandLine = ({ program, args }: Launch) => [program, ...args].join(" ");
