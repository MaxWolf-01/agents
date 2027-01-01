// `hv fetch`: brings the messages Jarvis left the hypervisor into its inbox, where they wait like an orchestrator's
// reports. A systemd user timer runs it on each machine that may lead, since the VPS can reach none of them.

import { fileURLToPath } from "node:url";
import { fetchFromJarvis, JARVIS, jarvisFromEnvironment } from "./jarvis.ts";
import { HERE, mayRun } from "./leads.ts";
import { run } from "./run.ts";
import { command } from "./said.ts";
import { formatLocalFromISO } from "./time.ts";

export const USAGE = `usage: hv fetch

Moves the messages Jarvis left the hypervisor in its outbox on the VPS into the hypervisor's inbox, from jarvis, and
deletes them there. It does that only on the machine the hypervisor runs on (leader --help), which it asks the other
machines about first; on any other it says which that is, and leaves the messages. It reaches the VPS as $HV_JARVIS_HOST
(default jarvis) with the key $HV_JARVIS_KEY (default ~/.ssh/hypervisor-jarvis, which it takes from max's secrets where it
is not there yet).`;

/** The `hv` script, whose `tell` reaches the hypervisor. */
const HV = fileURLToPath(new URL("../../hv", import.meta.url));

/** Has `fetch` bring the messages, and counts them, where the hypervisor runs here by what `leader` said; what hv fetch says of it. */
export async function fetchWhereItRuns({ said, why }: Awaited<ReturnType<typeof mayRun>>, fetch: () => Promise<number>): Promise<string> {
	if (said !== HERE) return `Nothing fetched here: ${why}`;
	const count = await fetch();
	return count ? `${count} from Jarvis left in the hypervisor's inbox.` : "Nothing from Jarvis.";
}

if (import.meta.main)
	await command(USAGE, (args) => !args.length, async () =>
		fetchWhereItRuns(await mayRun(undefined, "--ask"), () =>
			fetchFromJarvis(jarvisFromEnvironment(), async ({ at, text }) => void (await run(HV, ["tell", "--sender", JARVIS], { input: `(written ${formatLocalFromISO(at)}) ${text}` }))),
		),
	);
