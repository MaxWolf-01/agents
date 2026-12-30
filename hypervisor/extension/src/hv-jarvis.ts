// `hv jarvis`: the hypervisor leaves Jarvis a message, through its mailbox (`jarvis.ts`).

import { jarvisFromEnvironment, tellJarvis } from "./jarvis.ts";
import { command, said } from "./said.ts";

export const USAGE = `usage: hv jarvis <message>...   (or the message on stdin)

Leaves Jarvis, max's life assistant on his VPS, a message. It waits in Jarvis's inbox until Jarvis's next wake; what Jarvis
answers waits in the hypervisor's inbox, from jarvis. It reaches the VPS as hv fetch does.`;

if (import.meta.main) await command(USAGE, () => true, async (args) => tellJarvis(jarvisFromEnvironment(), await said(args)));
