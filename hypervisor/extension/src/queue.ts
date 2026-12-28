// What waits on max: the container hub's queue of the sessions' open questions and to-dos and of his life items, which the
// hypervisor judges. The hub (dotfiles, bin/container-hub, whose --help gives its API) lists the items at `/api/hub`, tells
// over an event stream when they change, and shows each at the place a judgment gives it. The judgments are one file
// in the store, which this module alone writes and the hub reads (its --judgments).

import { createHash } from "node:crypto";
import { mkdirSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import http from "node:http";
import path from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import type { Inbox } from "./inbox.ts";
import { age, formatLocal } from "./time.ts";

/** Where the hub listens. */
export interface HubConfig {
	socket: string;
}

/** The socket the hub of the user whose home is `home` listens on by default. */
export const hubOf = (home: string): HubConfig => ({ socket: path.join(home, ".local/state/container-hub/hub.sock") });

/** Where an item sits, as the hub reads it: two grades of 0 to 3, a line on why, and the first small step. */
export interface Judgment {
	urgent: number;
	important: number;
	why: string;
	step: string;
}

/** A judgment as the file keeps it; the hub reads the four fields above and lets the others be. */
interface Held extends Judgment {
	/** When it was judged. */
	at: string;
	/** The item as it was judged, by its `version`: under another, the item has changed since. */
	of: string;
}

/** One thing that waits on max. */
export interface Item {
	/** The key the hub looks its judgment up by: `<unit key>/<handle>`, or `life/<id>`. */
	id: string;
	kind: "question" | "todo" | "life";
	/** The project and session that ask, or the life item's source. */
	from: string;
	title: string;
	detail: string;
	recap: string;
	options: string[];
	/** What the asking session says an answer sets going. */
	unblocks: string;
	/** Epoch seconds: when it was asked, and by when it has to be done. */
	since?: number;
	due?: number;
	version: string;
	/** The judgment of the item as it stands; none where nothing judged it, or it changed since. */
	judged?: Held;
	/** When, in epoch milliseconds, that judgment has to be looked at again (`LOOK_AGAIN_MS`). */
	lapses?: number;
	/** What took it off his list for now, in words; none while it is on it. */
	away?: string;
}

/** An act of max's on an item, as the hub's `POST /api/queue` takes it. */
export interface Act {
	id: string;
	act: "skip" | "later" | "done" | "let-go" | "take-back";
	until?: string;
	past_deadline?: boolean;
	word?: string;
}

/** What waits on max now, what is off his list until its time or until it changes, and the hosts whose items are missing since their hub does not answer. */
export interface Queue {
	items: Item[];
	away: Item[];
	peers: string[];
	silent: string[];
}

/** The judgments' file in the store, which the hub is started with (dotfiles, nix/home/hosts/zephyrus.nix). */
const JUDGMENTS = "judgments.json";
const READ_MS = 30_000;
/** How long a stream that ended, or a hub that does not answer, is left before the next try, since nothing here is told when a relayed host's hub is back. */
const RETRY_MS = 30_000;
/** The least time between two pings, so sessions that ask one after another cost one turn. */
const GAP_MS = 10 * 60_000;
/** With at least this much time left to its deadline, an item is judged again once half of that time is gone. */
const LOOK_AGAIN_MS = 24 * 3_600_000;
/** The hub's events after which its items may differ: the stream opened, a session's page, the life items or max's acts on the items changed, a peer is back. */
const CHANGES = new Set(["code", "disk", "life", "queue", "reached"]);

/** The hub's answer to `/api/hub`, as far as the queue is read from it. */
interface HubIndex {
	units: { unit: string; session: string | null; project?: string; title: string; asks?: Ask[] }[];
	life?: { items: { id: string; source: string; title: string; detail?: string; at?: number; due?: number }[] };
	queue?: Record<string, { act?: string; until?: number; word?: string }>;
	peers?: string[];
	unreachable?: unknown;
}
interface Ask {
	handle: string;
	kind: "question" | "todo";
	written: number;
	headline: string;
	detail: string;
	recap: string;
	unblocks?: string;
	options: { letter: string; text: string }[];
}

/** Everything that waits on max: this host's items and those of the hosts its hub relays, each with its judgment. */
export async function waiting(config: HubConfig, store: string): Promise<Queue> {
	const own = await get(config, "/api/hub");
	const peers = own.peers ?? [];
	const theirs = await Promise.all(peers.map((peer) => get(config, `${relayed(peer)}/api/hub`).catch(() => undefined)));
	const answered = theirs.filter((index) => index !== undefined && !index.unreachable) as HubIndex[];
	const held = judgments(store);
	const all = [own, ...answered].flatMap(itemsOf).map((item) => (held[item.id]?.of === item.version ? { ...item, judged: held[item.id], lapses: lapse(item, held[item.id]) } : item));
	return { items: all.filter((item) => !item.away), away: all.filter((item) => item.away), peers, silent: peers.filter((_, i) => !theirs[i] || theirs[i].unreachable) };
}

/** Does one act on an item, on whichever host it waits. Returns the item's mark after it, as the hub keeps it; throws with the hub's words where it refuses. */
export async function act(config: HubConfig, asked: Act): Promise<{ act?: string; until?: number } | null> {
	const { token } = (await get(config, "/api/token")) as unknown as { token: string };
	const [status, body] = await request(config, "/api/queue", { method: "POST", headers: { "Content-Type": "application/json", "X-Hub-Token": token } }, JSON.stringify(asked));
	const said = JSON.parse(body) as { mark?: { act?: string; until?: number }; error?: string };
	if (status !== 200) throw new Error(said.error ?? `the hub answered ${status}`);
	return said.mark ?? null;
}

/** Whether the hypervisor has to judge `item`: nothing did as it stands, or its deadline has come much closer since. */
export const open = (item: Item, now: number) => !item.judged || (item.lapses !== undefined && item.lapses <= now);

function lapse(item: Item, judged: Held): number | undefined {
	const at = Date.parse(judged.at);
	const left = item.due === undefined ? 0 : item.due * 1000 - at;
	return left >= LOOK_AGAIN_MS ? at + left / 2 : undefined;
}

/**
 * Judges the items of `queue` that `given` names. `read` holds the version of each item the hypervisor last read: one
 * that changed since, or that it never read, stays not judged. Returns the ids given of those, and of what waits no longer.
 * Reads and writes the file in one go, so two calls in one turn keep each other's judgments.
 */
export function judge(store: string, queue: Queue, given: ({ id: string } & Judgment)[], read: ReadonlyMap<string, string>, now: number): { gone: string[]; changed: string[] } {
	const items = new Map(queue.items.map((item) => [item.id, item]));
	const gone = given.map(({ id }) => id).filter((id) => !items.has(id));
	const changed = given.map(({ id }) => id).filter((id) => items.has(id) && items.get(id)!.version !== read.get(id));
	const judged = given
		.filter(({ id }) => !gone.includes(id) && !changed.includes(id))
		.map(({ id, urgent, important, why, step }) => [id, { urgent, important, why: line(why), step: line(step), at: new Date(now).toISOString(), of: items.get(id)!.version }] as const);
	write(store, { ...standing(store, queue), ...Object.fromEntries(judged) });
	return { gone, changed };
}

/** The judgments that still hold: those of an item that waits as it was judged, or will again, and of one a silent host may still have. */
function standing(store: string, queue: Queue): Record<string, Held> {
	const versions = new Map([...queue.items, ...queue.away].map((item) => [item.id, item.version]));
	return Object.fromEntries(Object.entries(judgments(store)).filter(([id, { of }]) => (versions.has(id) ? versions.get(id) === of : queue.silent.length > 0)));
}

/** A timer: runs `then` after `ms`, unless the function it returns is called first. Keeps no process running. */
export type After = (ms: number, then: () => void) => () => void;
const after: After = (ms, then) => {
	// Node fires a timer longer than this at once.
	const timer = setTimeout(then, Math.min(ms, 2 ** 31 - 1)).unref();
	return () => clearTimeout(timer);
};

/**
 * Follows the hub's event stream, and those of the hosts it relays. A judgment whose item changed or went leaves the file,
 * and a ping in `inbox` says when something is there to judge, at most one every `GAP_MS`, for each item once until it is
 * judged or changes. A hub that does not run is tried again every `retry` ms; any other failure goes to `failed`.
 */
export function watchQueue(config: HubConfig, store: string, inbox: Inbox, failed: (error: unknown) => void, given: { clock?: () => number; after?: After; retry?: number } = {}) {
	const { clock, after: timer, retry } = { clock: Date.now, after, retry: RETRY_MS, ...given };
	const stopping = new AbortController();
	const { signal } = stopping;
	const followed = new Set<string>();
	const announced = new Set<string>();
	let looking = false;
	let again = false;
	let pinged = -Infinity;
	let cancel = () => {};

	const look = async () => {
		const queue = await waiting(config, store);
		if (signal.aborted) return;
		for (const peer of queue.peers) follow(`${relayed(peer)}/events`);
		const held = judgments(store);
		const kept = standing(store, queue);
		if (Object.keys(kept).length < Object.keys(held).length) write(store, kept);

		const now = clock();
		const unjudged = queue.items.filter((item) => open(item, now));
		const key = (item: Item) => [item.id, item.version, item.judged?.at].join(" ");
		const news = () => unjudged.some((item) => !announced.has(key(item)));
		if (news() && now >= pinged + GAP_MS) {
			await inbox.post({ at: new Date(now).toISOString(), from: "what waits on max", text: `${unjudged.length} of ${queue.items.length} to judge.`, ping: true });
			pinged = now;
			for (const item of unjudged) announced.add(key(item));
		}
		const next = Math.min(news() ? pinged + GAP_MS : Infinity, ...queue.items.flatMap((item) => (item.lapses !== undefined && item.lapses > now ? [item.lapses] : [])));
		cancel();
		cancel = Number.isFinite(next) ? timer(next - now, () => void changed()) : () => {};
	};
	/** Looks once more after the look under way, however many changes come meanwhile. */
	const changed = async () => {
		again = true;
		if (looking) return;
		looking = true;
		while (again && !signal.aborted) {
			again = false;
			await look().catch(report);
		}
		looking = false;
	};
	const report = (error: unknown) => {
		if (!signal.aborted && !["ENOENT", "ECONNREFUSED"].includes((error as NodeJS.ErrnoException).code ?? "")) failed(error);
	};
	const follow = (stream: string) => {
		if (followed.has(stream)) return;
		followed.add(stream);
		void (async () => {
			while (!signal.aborted) {
				await listen(config, stream, (type) => CHANGES.has(type) && void changed(), signal).catch(report);
				await sleep(retry, undefined, { signal, ref: false }).catch(() => {});
			}
		})();
	};
	follow("/events");
	return () => {
		stopping.abort();
		cancel();
	};
}

/** The item as the hypervisor reads it in the list, or `whole`, with all it rests on. */
export function shownItem(item: Item, now: number, whole = false): string {
	const when = [
		...(item.since ? [`waiting ${age(now - item.since * 1000)}`] : []),
		...(item.due ? [item.due * 1000 < now ? `overdue ${age(now - item.due * 1000)}` : `due in ${age(item.due * 1000 - now)}`] : []),
	];
	const cut = (text: string) => (whole || text.length <= LISTED ? text : `${text.slice(0, LISTED)}…`);
	const { judged } = item;
	return [
		item.id,
		[item.kind === "todo" ? "to-do" : item.kind, item.from, ...when].join(" · "),
		item.title,
		...(item.detail ? [cut(item.detail)] : []),
		...(item.options.length ? [cut(item.options.join(" "))] : []),
		`unblocks: ${item.unblocks || "not said"}`,
		...(whole && item.recap ? [item.recap] : []),
		judged ? `judged ${age(now - Date.parse(judged.at))} ago: urgent ${judged.urgent}, important ${judged.important}. ${judged.why} First step: ${judged.step}${open(item, now) ? " Its deadline has come closer since: judge it again." : ""}` : "not judged",
	].join("\n  ");
}
/** How much of an item's words the list shows. */
const LISTED = 400;

/** What waits on max on one host, on his list or off it. An appointment is a time to be somewhere, which the hub ranks nowhere. */
function itemsOf(index: HubIndex): Item[] {
	const asked = index.units
		.filter((unit) => unit.session)
		.flatMap((unit) =>
			(unit.asks ?? []).map((ask) =>
				versioned({
					id: `${unit.unit}/${ask.handle}`,
					kind: ask.kind,
					from: [unit.project, plain(unit.title)].filter(Boolean).join(", "),
					title: plain(ask.headline),
					detail: plain(ask.detail),
					recap: plain(ask.recap),
					options: ask.options.map((o) => `(${o.letter}) ${plain(o.text)}`),
					unblocks: plain(ask.unblocks ?? ""),
					since: ask.written || undefined,
				}),
			),
		);
	const life = (index.life?.items ?? [])
		.filter((item) => !item.at)
		.map((item) => versioned({ id: `life/${item.id}`, kind: "life" as const, from: item.source, title: item.title, detail: item.detail ?? "", recap: "", options: [], unblocks: "", due: item.due ?? undefined }));
	return [...asked, ...life].map((item) => ({ ...item, away: awayBy(index.queue?.[item.id]) }));
}

/** What takes an item off max's list, in words, from the mark the hub keeps of his act on it. */
function awayBy(mark?: { act?: string; until?: number; word?: string }): string | undefined {
	if (mark?.act === "later") return `put off until ${formatLocal(new Date(mark.until! * 1000))}`;
	if (mark?.act === "done") return mark.word ? `done: ${mark.word}` : "done";
	return mark?.act === "let-go" ? "let go" : undefined;
}

/** `item` with its version: a digest of what a judgment of it rests on, so not of when its record was written. */
function versioned(item: Omit<Item, "version" | "judged">): Item {
	const { title, detail, recap, options, unblocks, due } = item;
	return { ...item, version: createHash("sha256").update(JSON.stringify([title, detail, recap, options, unblocks, due])).digest("hex").slice(0, 16) };
}

/** The store's judgments by item id; none before the first. */
function judgments(store: string): Record<string, Held> {
	try {
		return JSON.parse(readFileSync(path.join(store, JUDGMENTS), "utf8"));
	} catch (error) {
		if ((error as NodeJS.ErrnoException).code === "ENOENT") return {};
		throw error;
	}
}

/** Replaces the store's judgments whole, so the hub never reads half of them. */
function write(store: string, held: Record<string, Held>) {
	mkdirSync(store, { recursive: true });
	const file = path.join(store, JUDGMENTS);
	writeFileSync(`${file}.tmp`, `${JSON.stringify(held, null, 2)}\n`);
	renameSync(`${file}.tmp`, file);
}

/** The path under which the hub relays `peer`'s own. */
const relayed = (peer: string) => `/h/${encodeURIComponent(peer)}`;

/** The hub's JSON answer to a GET of `address`. */
async function get(config: HubConfig, address: string): Promise<HubIndex> {
	const [status, body] = await request(config, address);
	if (status !== 200) throw new Error(`the hub answered ${address} with ${status}: ${body.slice(0, 300)}`);
	return JSON.parse(body);
}

/** The status and the body the hub answers a request to `address` with. */
function request(config: HubConfig, address: string, how: http.RequestOptions = {}, sent = ""): Promise<[number, string]> {
	return new Promise((resolve, reject) => {
		const asked = http.request({ socketPath: config.socket, path: address, agent: false, signal: AbortSignal.timeout(READ_MS), ...how }, (answer) => {
			const chunks: Buffer[] = [];
			answer.on("data", (chunk: Buffer) => chunks.push(chunk));
			answer.on("error", reject);
			answer.on("end", () => resolve([answer.statusCode!, Buffer.concat(chunks).toString()]));
		});
		asked.on("error", reject);
		asked.end(sent);
	});
}

/** Hands `heard` the type of each event of the hub's stream at `address`, until the stream ends or `signal` ends it. */
function listen(config: HubConfig, address: string, heard: (type: string) => void, signal: AbortSignal): Promise<void> {
	return new Promise((resolve, reject) => {
		const asked = http.get({ socketPath: config.socket, path: address, agent: false, signal }, (answer) => {
			let rest = "";
			answer.setEncoding("utf8");
			answer.on("data", (chunk: string) => {
				const lines = (rest + chunk).split("\n");
				rest = lines.pop()!;
				for (const line of lines) if (line.startsWith("data: ")) heard(JSON.parse(line.slice(6)).type);
			});
			answer.on("error", reject);
			answer.on("end", resolve);
		});
		// The stream alone keeps no process running.
		asked.on("socket", (socket) => socket.unref());
		asked.on("error", reject);
	});
}

const ENTITIES: Record<string, string> = { amp: "&", lt: "<", gt: ">", quot: '"', "#x27": "'", "#39": "'" };

/** The hub's HTML as the text it shows, a block's end a line's. */
function plain(html: string): string {
	return html
		.replace(/<\/(p|li|tr|h\d|div|pre|blockquote)>|<br\s*\/?>/g, "\n")
		.replace(/<\/t[dh]>/g, " ")
		.replace(/<[^>]*>/g, "")
		.replace(/&(\w+|#\w+);/g, (whole, name) => ENTITIES[name] ?? whole)
		.replace(/\s*\n\s*/g, "\n")
		.trim();
}

const line = (text: string) => text.replace(/\s+/g, " ").trim();
