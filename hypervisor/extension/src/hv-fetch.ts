// `hv fetch`: brings the messages Jarvis left the hypervisor into its inbox, where they wait like an orchestrator's
// reports. A systemd user timer runs it, since the VPS cannot reach the laptop.

import { fileURLToPath } from "node:url";
import { fetchFromJarvis, JARVIS, jarvisFromEnvironment } from "./jarvis.ts";
import { run } from "./run.ts";
import { command } from "./said.ts";
import { formatLocalFromISO } from "./time.ts";

export const USAGE = `usage: hv fetch

Moves the messages Jarvis left the hypervisor in its outbox on the VPS into the hypervisor's inbox, from jarvis, and
deletes them there. It reaches the VPS as $HV_JARVIS_HOST (default jarvis) with the key $HV_JARVIS_KEY (default
~/.ssh/hypervisor-jarvis).`;

/** The `hv` script, whose `tell` reaches the hypervisor. */
const HV = fileURLToPath(new URL("../../hv", import.meta.url));

if (import.meta.main)
	await command(USAGE, (args) => !args.length, async () => {
		const count = await fetchFromJarvis(jarvisFromEnvironment(), async ({ at, text }) => void (await run(HV, ["tell", "--sender", JARVIS], { input: `(written ${formatLocalFromISO(at)}) ${text}` })));
		return count ? `${count} from Jarvis left in the hypervisor's inbox.` : "Nothing from Jarvis.";
	});
