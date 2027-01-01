// For the tests of what reads a mailbox: mx's part in it, as files alone and in this process. `job.full.ts` has the real one.
import { mkdirSync, readdirSync, readFileSync, renameSync, rmdirSync, rmSync, writeFileSync } from "node:fs";
import path from "node:path";
import { type Keeper, resolveSession } from "./inbox.ts";

/** `mx` is the directory of mx's state. */
export function keepsFiles(mx: () => string): Keeper {
	const lasting = (session: string) => resolveSession(path.join(mx(), "sessions"), session);
	const boxes = () => readdirSync(path.join(mx(), "mail"), { withFileTypes: true }).flatMap((entry) => (entry.isDirectory() ? [entry.name] : []));
	return {
		leave(session, message) {
			const dir = path.join(mx(), "mail", lasting(session));
			mkdirSync(dir, { recursive: true });
			writeFileSync(path.join(dir, `.${message.id}`), JSON.stringify(message));
			renameSync(path.join(dir, `.${message.id}`), path.join(dir, `kept-${encodeURIComponent(message.id)}.json`));
		},
		took(ids, keep) {
			for (const session of boxes()) {
				const dir = path.join(mx(), "mail", session);
				for (const name of readdirSync(dir).filter((name) => name.endsWith(".json"))) {
					const text = readFileSync(path.join(dir, name), "utf8");
					const id = /"id":"([^"]*)"/.exec(text)?.[1];
					if (!id || !ids.includes(id)) continue;
					const read = path.join(mx(), "mail-read", lasting(session));
					if (keep) mkdirSync(read, { recursive: true });
					if (keep) writeFileSync(path.join(read, `msg-${id}.json`), text);
					rmSync(path.join(dir, name));
				}
				if (!readdirSync(dir).length) rmdirSync(dir);
			}
		},
	};
}
