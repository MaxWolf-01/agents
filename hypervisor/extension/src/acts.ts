// The acts on what waits on max: each is one call of his hub's, the same a press in its tab makes.

import type { HubConfig, Mark } from "./queue.ts";
import { ask } from "./talk/hub.ts";

/** An act on an item, as the hub's `POST /api/queue` takes it. */
export interface Act {
	id: string;
	act: "skip" | "later" | "done" | "let-go" | "take-back";
	until?: string;
	past_deadline?: boolean;
	word?: string;
}

/** Does one act on an item, on whichever host it waits. Returns the item's mark after it, as the hub keeps it; throws with the hub's words where it refuses. */
export async function act(config: HubConfig, asked: Act): Promise<Mark | undefined> {
	const { token } = (await ask(config, "GET", "/api/token")) as { token: string };
	return ((await ask(config, "POST", "/api/queue", asked, token)) as { mark?: Mark | null }).mark ?? undefined;
}
