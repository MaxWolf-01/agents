// What waits on max: the container hub's queue of the sessions' open questions and to-dos and of his life items, which the
// hypervisor judges. The hub (dotfiles, bin/container-hub, whose --help gives its API) lists the items at `/api/hub`, tells
// over an event stream when they change, and shows each at the place a judgment gives it. The judgments are one file
// in the store, which only `judge` writes and the hub reads (its --judgments).

import { createHash } from "node:crypto";
import { mkdirSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import http from "node:http";
import path from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import type { Inbox } from "./inbox.ts";
import { age } from "./time.ts";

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
}

/** What waits on max now, and the hosts whose items are missing since their hub does not answer. */
export interface Queue {
	items: Item[];
	peers: string[];
	silent: string[];
}

/** The judgments' file in the store, which the hub is started with (dotfiles, nix/home/hosts/zephyrus.nix). */
const JUDGMENTS = "judgments.json";
const READ_MS = 30_000;
/** How long a dropped stream, or a hub that does not run, is left before the next try: nothing tells when a hub is back. */
const RETRY_MS = 30_000;
/** The least time between two pings, so sessions that ask one after another cost one turn. */
const GAP_MS = 10 * 60_000;
/** The hub's events after which its items may differ: the stream opened, a session's page or the life items changed, a peer is back. */
const CHANGES = new Set(["code", "disk", "life", "reached"]);

/** The hub's answer to `/api/hub`, as far as the queue is read from it. */
interface HubIndex {
	units: { unit: string; session: string | null; project?: string; title: string; asks?: Ask[] }[];
	life?: { items: { id: string; source: string; title: string; detail?: string; at?: number; due?: number }[] };
	queue?: Record<string, { sig: string; dismissed?: boolean }>;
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
	const items = [own, ...answered].flatMap(itemsOf).map((item) => (held[item.id]?.of === item.version ? { ...item, judged: held[item.id] } : item));
	return { items, peers, silent: peers.filter((_, i) => !theirs[i] || theirs[i].unreachable) };
}

/**
 * Judges the items of `queue` that `given` names, and returns the ids it names that no longer wait. The judgments of
 * items that wait no longer go, unless a host is silent, whose items cannot be told from gone ones.
 * Reads and writes in one go, so two calls in one turn keep each other's.
 */
export function judge(store: string, queue: Queue, given: ({ id: string } & Judgment)[], now = new Date()): string[] {
	const items = new Map(queue.items.map((item) => [item.id, item]));
	const kept = Object.entries(judgments(store)).filter(([id]) => items.has(id) || queue.silent.length);
	const judged = given.flatMap(({ id, urgent, important, why, step }) => {
		const item = items.get(id);
		return item ? [[id, { urgent, important, why: line(why), step: line(step), at: now.toISOString(), of: item.version }] as const] : [];
	});
	mkdirSync(store, { recursive: true });
	const file = path.join(store, JUDGMENTS);
	writeFileSync(`${file}.tmp`, `${JSON.stringify(Object.fromEntries([...kept, ...judged]), null, 2)}\n`);
	renameSync(`${file}.tmp`, file);
	return given.map(({ id }) => id).filter((id) => !items.has(id));
}

/**
 * Follows the hub's event stream, and those of the hosts it relays, and leaves a ping in `inbox` once something waits on
 * max that nothing judged, at most one every `gap` ms. Each item is announced once a version; every ping counts all that
 * is not judged. A hub that does not run is tried again every `retry` ms; any other failure goes to `failed`.
 */
export function watchQueue(config: HubConfig, store: string, inbox: Inbox, failed: (error: unknown) => void, { gap = GAP_MS, retry = RETRY_MS } = {}) {
	const stopping = new AbortController();
	const { signal } = stopping;
	const followed = new Set<string>();
	const announced = new Set<string>();
	let looking = false;
	let again = false;
	let pinged = -Infinity;
	let later: ReturnType<typeof setTimeout> | undefined;

	const look = async () => {
		const queue = await waiting(config, store);
		for (const peer of queue.peers) follow(`${relayed(peer)}/events`);
		const open = queue.items.filter((item) => !item.judged);
		const version = (item: Item) => `${item.id} ${item.version}`;
		if (signal.aborted || !open.some((item) => !announced.has(version(item)))) return;
		const wait = pinged + gap - performance.now();
		if (wait > 0) {
			later ??= setTimeout(() => ((later = undefined), changed()), wait).unref();
			return;
		}
		await inbox.post({ at: new Date().toISOString(), from: "what waits on max", text: `${open.length} of ${queue.items.length} not judged.`, ping: true });
		pinged = performance.now();
		for (const item of open) announced.add(version(item));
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
		clearTimeout(later);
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
		cut([item.title, item.detail].filter(Boolean).join(" — ")),
		...(item.options.length ? [cut(item.options.join(" "))] : []),
		`unblocks: ${item.unblocks || "not said"}`,
		...(whole && item.recap ? [item.recap] : []),
		judged ? `judged ${age(now - Date.parse(judged.at))} ago: urgent ${judged.urgent}, important ${judged.important}. ${judged.why} First step: ${judged.step}` : "not judged",
	].join("\n  ");
}
/** How much of an item's words the list shows. */
const LISTED = 400;

/** What waits on max on one host, less what he dismissed. An appointment is a time to be somewhere, which the hub ranks nowhere. */
function itemsOf(index: HubIndex): Item[] {
	const asked = index.units
		.filter((unit) => unit.session)
		.flatMap((unit) =>
			(unit.asks ?? []).map((ask) => ({
				// How the hub tab signs an item, under which it keeps max's mark on it (queueItems in bin/container-hub.html).
				signed: JSON.stringify([ask.headline, ask.options.map((o) => o.letter), ask.written]),
				...versioned({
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
			})),
		);
	const life = (index.life?.items ?? [])
		.filter((item) => !item.at)
		.map((item) => ({
			signed: JSON.stringify([item.title, item.due]),
			...versioned({ id: `life/${item.id}`, kind: "life" as const, from: item.source, title: item.title, detail: item.detail ?? "", recap: "", options: [], unblocks: "", due: item.due ?? undefined }),
		}));
	return [...asked, ...life].filter(({ id, signed }) => !(index.queue?.[id]?.dismissed && index.queue[id].sig === signed)).map(({ signed, ...item }) => item);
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

/** The path under which the hub relays `peer`'s own. */
const relayed = (peer: string) => `/h/${encodeURIComponent(peer)}`;

/** The hub's JSON answer to a GET of `address`. */
function get(config: HubConfig, address: string): Promise<HubIndex> {
	return new Promise((resolve, reject) => {
		const asked = http.get({ socketPath: config.socket, path: address, agent: false, signal: AbortSignal.timeout(READ_MS) }, (answer) => {
			const chunks: Buffer[] = [];
			answer.on("data", (chunk: Buffer) => chunks.push(chunk));
			answer.on("error", reject);
			answer.on("end", () => {
				const body = Buffer.concat(chunks).toString();
				if (answer.statusCode !== 200) return reject(new Error(`the hub answered ${address} with ${answer.statusCode}: ${body.slice(0, 300)}`));
				try {
					resolve(JSON.parse(body));
				} catch (error) {
					reject(error);
				}
			});
		});
		asked.on("error", reject);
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
