import { randomUUID } from "node:crypto";
import { closeSync, fsyncSync, openSync, readFileSync, renameSync, writeSync } from "node:fs";

/** A message that has reached the hypervisor and that no turn has finished with. */
export interface Pending {
	id: string;
	text: string;
	date: string;
	/** Memory's refs to the images it came with. */
	images?: string[];
}

/**
 * The messages of `file` that wait for a turn or for its end, so that one a crash cut off is answered after the next start.
 * pi-optchat keeps the same files in the same shape, so either program takes up what the other left.
 */
export function pending(file: string) {
	let items = read(file);
	/** Those a run has read. */
	const taken = new Set<string>();
	/** Those that wait in pi's queue, which Escape hands back to the editor. */
	const queued = new Set<string>();
	const save = (next: Pending[]) => {
		replace(file, JSON.stringify(next));
		items = next;
	};
	return {
		/** On disk once it returns. */
		add(text: string, inQueue: boolean, images: string[] = []): Pending {
			const item = { id: randomUUID(), text, date: new Date().toISOString(), ...(images.length ? { images } : {}) };
			save([...items, item]);
			if (inQueue) queued.add(item.id);
			return item;
		},
		/** The oldest message no run has read that `matches`, read by one from now on. */
		take(matches: (item: Pending) => boolean): Pending | undefined {
			const item = items.find((i) => !taken.has(i.id) && matches(i));
			if (item) taken.add(item.id);
			return item;
		},
		/** The messages no run has read. */
		unread: () => items.filter((i) => !taken.has(i.id)),
		/** The run ended: what it read is done with, and so is what it left in pi's queue, which went back to the editor. */
		settle() {
			const next = items.filter((i) => !taken.has(i.id) && !queued.has(i.id));
			if (next.length < items.length) save(next);
			taken.clear();
			queued.clear();
		},
	};
}

/** pi-optchat's older journals hold a report as its bare text, and none of its reports has a date. */
function read(file: string): Pending[] {
	let text: string;
	try {
		text = readFileSync(file, "utf8");
	} catch (error) {
		if ((error as NodeJS.ErrnoException).code === "ENOENT") return [];
		throw error;
	}
	const saved = JSON.parse(text) as (string | Partial<Pending>)[];
	return saved.map((item) => {
		const { id = randomUUID(), text, date = new Date().toISOString(), images } = typeof item === "string" ? { text: item } : item;
		if (typeof text !== "string") throw new Error(`${file} holds a message without its text.`);
		return { id, text, date, ...(images ? { images } : {}) };
	});
}

function replace(file: string, text: string) {
	const next = openSync(`${file}.tmp`, "w", 0o600);
	try {
		writeSync(next, text);
		fsyncSync(next);
	} finally {
		closeSync(next);
	}
	renameSync(`${file}.tmp`, file);
}
