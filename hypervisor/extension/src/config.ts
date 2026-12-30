import { createHash } from "node:crypto";
import { homedir } from "node:os";
import path from "node:path";

/** Where the hypervisor finds things: max's home, and its own store. */
export interface Config {
	home: string;
	store: string;
}

/** The configuration from the environment: the store `$HV_STORE`, or `~/.local/share/hypervisor`; the home `$HV_HOME`, or home. */
export const fromEnvironment = (): Config => ({ store: process.env.HV_STORE ?? path.join(homedir(), ".local/share/hypervisor"), home: process.env.HV_HOME ?? homedir() });

/** The profile's directory, which is the hypervisor's memory. */
export const memoryOf = (store: string, profile = process.env.HV_PROFILE ?? "hv") => path.join(store, "optchat", "profiles", profile);

/** The id by which mx knows the hypervisor whose memory is that profile: each start is a new session to pi, and one of mx's. `hv` works it out likewise. */
export const sessionOf = (store: string, profile?: string) => `hypervisor-${createHash("sha256").update(memoryOf(store, profile)).digest("hex").slice(0, 12)}`;
