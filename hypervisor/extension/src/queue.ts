// What waits on max: the container hub's queue of the sessions' open questions and to-dos, of his life items, and of the
// tickets and the retros' findings that wait on him, which the hypervisor judges. The hub (mx/bin/container-hub, whose --help
// gives its API) lists the items at `/api/hub`, tells over an event stream when they change, and shows each at the place a
// judgment gives it. The judgments are one file in the store, which this module alone writes, in the hypervisor's process and
// in `hv judge`'s, and the hub reads (its --judgments); beside it, in another, the hub reads when the last ranking was and
// when the next one is due.

import { createHash } from "node:crypto";
import { mkdirSync, readFileSync, renameSync, rmSync, writeFileSync } from "node:fs";
import http from "node:http";
import path from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import { oneAtATime } from "./again.ts";
import { by } from "./inbox.ts";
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
	/** The item's kind, which a version that knows none of that name leaves the judgment by; judgments from before it was kept lack it. */
	kind?: string;
	/** Left out of the queue (`leftOut`). */
	left?: true;
}

/** One thing that waits on max. */
export interface Item {
	/** The key the hub looks its judgment up by: `<unit key>/<handle>`, `life/<id>`, or `ticket/` or `finding/` and `<repo>:<slug or id>`. */
	id: string;
	kind: "question" | "todo" | "life" | "ticket" | "finding";
	/** The project and session that ask, the life item's source, or a tracker's repo with how the item stands there. */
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
	/** What it leans on, its page first. */
	links: { text: string; href: string }[];
	/** The handles a session asks a ticket's open questions under. */
	asks?: string[];
	/** Where an answer goes: the asking session's unit, on the peer that has it, and the item's handle there; and where that session works, on which tickets. None for a life item. */
	asked?: { unit: string; handle: string; peer?: string; dir?: string; tickets: string[] };
	/** The quadrant max put it in himself: urgent and important, each 0 or 1. */
	placed?: [number, number];
	version: string;
	/** The judgment of the item as it stands; none where nothing judged it, or it changed since. */
	judged?: Held;
	/** When, in epoch milliseconds, that judgment has to be looked at again (`LOOK_AGAIN_MS`). */
	lapses?: number;
	/** What took it off his list for now, in words; none while it is on it. */
	away?: string;
	/** His word on it, where he called it done with one. */
	said?: string;
	/** Until when, in epoch seconds, he skipped it: it comes after the others. */
	skipped?: number;
}

/** One of his sessions that has not ended, as its hub shows it. */
export interface Session {
	/** The hub's key of it. */
	unit: string;
	/** What he calls it by; "" where mx keeps no record of it. */
	code: string;
	title: string;
	short: string;
	project: string;
	/** "waiting" is held up in its own window, by what `stuck` says. */
	state: string;
	stuck: string;
	/** The headline of its last turn. */
	said: string;
	/** Whether a run of its turn, or a job it waits for, is under way. */
	working: boolean;
	jobs: number;
	/** Epoch seconds. */
	last: number;
	asks: Pick<Ask, "handle" | "kind" | "headline" | "detail">[];
	tickets: string[];
	/** How full its context is, in percent. */
	used?: number;
	dir?: string;
	/** Where its session page lies if it has one, as a file:// address on its host. */
	page?: string;
	peer?: string;
}

/** What waits on max now, what is off his list until its time or until it changes, his sessions, and the hosts whose items are missing since their hub does not answer. */
export interface Queue {
	items: Item[];
	away: Item[];
	sessions: Session[];
	peers: string[];
	silent: string[];
	/** The kinds that a hub which answered lists nothing of, not even that there is none, as one from before them does. Life items too while no hub has asked lifelog: an older one then answers as one that is given no lifelog, an empty list `at` null. And tickets and findings of one that does not say which trackers it read, as an older one leaves out without a word what it could not read. */
	untold: Item["kind"][];
	/** What a hub could not read. */
	unread: Unread[];
}

/** A source of life items, or a tracker, that could not be read. */
export interface Unread {
	/** What it is called. */
	source: string;
	/** What the ids of its items begin with, each on a colon or a slash, or an item's whole id. */
	ids: string[];
	/** When it was last read, in epoch seconds. Its items as of then are still listed. Null if it was never read; absent from an older hub, which lists no life items of a failed source. */
	read?: number | null;
}

/** The judgments' file in the store, which the hub is started with (dotfiles, nix/home/hosts/zephyrus.nix). */
const JUDGMENTS = "judgments.json";
/** The file beside it that says how the ranking stands. */
const RANKING = "ranking.json";
const READ_MS = 30_000;
/** How long a stream that ended, or a hub that does not answer, is left before the next try, since nothing here is told when a relayed host's hub is back. */
const RETRY_MS = 30_000;
/** The least time from one ranking to the next that a change brings: under the hour the prompt cache lives, so that the next one still reads it. */
const EVERY_MS = 50 * 60_000;
/** With at least this much time left to its deadline, an item is judged again once half of that time is gone. */
const LOOK_AGAIN_MS = 24 * 3_600_000;
/** The hub's events after which its items may differ: the stream opened, a session's page, the life items or max's acts on the items changed, a peer is back. */
const CHANGES = new Set(["code", "disk", "life", "queue", "reached"]);

/** What max's act left of an item, as the hub keeps it. */
export interface Mark {
	act?: string;
	/** Epoch seconds. */
	until?: number;
	word?: string;
	place?: [number, number];
}

/** The hub's answer to `/api/hub`, as far as the queue is read from it. */
interface HubIndex {
	units: Unit[];
	life?: { items: { id: string; source: string; title: string; detail?: string; at?: number; due?: number }[]; failed?: { source: string; of?: string; read?: number | null }[]; at?: number | null } | null;
	tracked?: { items: { id: string; kind: "ticket" | "finding"; of: string; title: string; detail: string; says: string; options: string[]; asks: string[]; unblocks: string; links: Item["links"] }[]; read?: string[]; failed: { source: string; ids?: string[]; read?: number | null }[] } | null;
	queue?: Record<string, Mark>;
	peers?: string[];
	unreachable?: unknown;
}
interface Unit {
	unit: string;
	session: string | null;
	resume?: string;
	worked_on?: string[];
	project?: string;
	title: string;
	asks?: Ask[];
	state?: string;
	dismissed?: boolean;
	short?: string;
	called?: string;
	status_line?: string;
	last?: number;
	started?: number;
	waiting_for?: string | null;
	tty_job?: unknown;
	runs?: unknown[];
	background?: { watcher?: boolean }[];
	context?: { used_percentage?: number } | null;
	/** Its account's directory, under which its session page lies. */
	account?: string;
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
	links?: { text: string; href: string }[];
}

/** Where a hub's index lists the items of each kind. */
const LISTED_IN: Record<Item["kind"], keyof HubIndex> = { question: "units", todo: "units", life: "life", ticket: "tracked", finding: "tracked" };
const KINDS = Object.keys(LISTED_IN) as Item["kind"][];
/** Whether what `index` does not list under `field` is gone, but for what it says failed. */
const tells = (index: HubIndex, field: keyof HubIndex) => Boolean(field === "tracked" ? index.tracked?.read : index[field]);

/** Everything that waits on max: this host's items and those of the hosts its hub relays, each with its judgment. */
export async function waiting(config: HubConfig, store: string): Promise<Queue> {
	const own = await get(config, "/api/hub");
	const peers = own.peers ?? [];
	const theirs = await Promise.all(peers.map((peer) => get(config, `${relayed(peer)}/api/hub`).catch(() => undefined)));
	const answered = theirs.flatMap((index, i) => (index && !index.unreachable ? [{ index, peer: peers[i] }] : []));
	const held = judgments(store);
	const sessions = [sessionsOf(own), ...answered.map(({ index, peer }) => sessionsOf(index, peer))].flat();
	const all = once([itemsOf(own), ...answered.map(({ index, peer }) => itemsOf(index, peer))].flat()).map((item) => (held[item.id]?.of === item.version ? { ...item, judged: held[item.id], lapses: lapse(item, held[item.id]) } : item));
	const indexes = [own, ...answered.map(({ index }) => index)];
	return {
		items: all.filter((item) => !item.away),
		away: all.filter((item) => item.away),
		sessions,
		peers,
		silent: peers.filter((_, i) => !theirs[i] || theirs[i].unreachable),
		untold: KINDS.filter((kind) => indexes.some((index) => !tells(index, LISTED_IN[kind])) || (kind === "life" && indexes.every(({ life }) => life?.at === null))),
		unread: indexes.flatMap(({ life, tracked }) => [
			...(life?.failed ?? []).map(({ source, of, read }) => (of ? { source: `the unfinished work set aside by ${of}`, ids: [`life/${source}:${of}/`] } : { source: `lifelog's ${source}`, ids: [`life/${source}:`], read })),
			...(tracked?.failed ?? []).flatMap(({ source, ids, read }) => (ids ? [{ source, ids, read }] : [])),
		]),
	};
}

/** Each thing once, though two hosts read its tracker, as the one has it that keeps a mark of his; and no ticket whose every question a session asks, since he answers it there. */
function once(items: Item[]): Item[] {
	const asked = new Set(items.flatMap((item) => (item.asked ? [item.asked.handle] : [])));
	const marked = (item: Item) => Boolean(item.away || item.placed || item.skipped);
	const held = new Map<string, Item>();
	for (const item of items) if (!held.has(item.id) || (marked(item) && !marked(held.get(item.id)!))) held.set(item.id, item);
	return [...held.values()].filter(({ asks }) => !asks?.length || !asks.every((handle) => asked.has(handle)));
}

/** How many ranked things the queue holds, beside those graded most important: half an hour of his, at the 145 s he takes from a message to one session to the next to another (agent/research/33-maxs-time-with-agents-measured). */
export const SITTING = 12;

/** Whether nobody but the tracker brings it up: such a thing stands in the queue only once it is judged worth it. */
const tracked = ({ kind }: Item) => kind === "ticket" || kind === "finding";

/** Whether `item` is in his queue: what he placed himself, what is judged and not left out, and what a session or his life brings from the start. */
export const stands = (item: Item) => item.placed !== undefined || (item.judged ? !item.judged.left : !tracked(item));

/** The hub's quadrants in its reading order, by his own placing before the judgment; what nothing placed comes last. */
export function quadrant(item: Item): number {
	const place = item.placed ?? (item.judged && [+(item.judged.urgent >= 2), +(item.judged.important >= 2)]);
	if (!place) return 4;
	const [urgent, important] = place;
	return important ? (urgent ? 0 : 1) : urgent ? 2 : 3;
}
const score = (item: Item) => (item.judged ? item.judged.urgent + item.judged.important : 0);

/** When it was asked, or by when it is due; what nothing dates comes last. */
const dated = (item: Item) => item.since ?? item.due ?? Number.MAX_VALUE;

/** Below 0 where `a` is worth his time before `b`, as the hub's page has it (mx/hub/page/queue.ts); of two graded alike, what a session or his life asks comes before what a tracker holds. */
const worth = (a: Item, b: Item) => quadrant(a) - quadrant(b) || score(b) - score(a) || +tracked(a) - +tracked(b) || dated(a) - dated(b);

/** The order of his queue: what he skipped last. */
export const byPlace = (a: Item, b: Item) => (a.skipped ?? 0) - (b.skipped ?? 0) || worth(a, b);

/**
 * The ids of the judged things the queue leaves out: a ticket or a finding not worth more than the middle of what else waits, or,
 * where nothing else does, worth starting on neither ground; and what comes after the first `SITTING`, what he placed himself among them.
 * What is graded most important stands whatever came before it: a deadline is graded urgent only once it is near.
 */
export function leftOut(items: Item[]): Set<string> {
	const judged = items.filter((item) => item.judged).toSorted(worth);
	const others = judged.filter((item) => !tracked(item) && item.skipped === undefined);
	const middle = others[Math.floor(others.length / 2)];
	const enters = (item: Item) => !tracked(item) || (middle ? worth(item, middle) < 0 : quadrant(item) < 3);
	const placed = items.filter((item) => item.placed);
	const ranked = judged.filter((item) => !item.placed);
	const standing = new Set(ranked.filter(enters).slice(0, Math.max(0, SITTING - placed.length)));
	return new Set(ranked.filter((item) => !standing.has(item) && item.judged!.important < 3).map(({ id }) => id));
}

/** Whether the hypervisor has to judge `item`: nothing did as it stands, or its deadline has come much closer since. */
export const open = (item: Item, now: number) => !item.judged || (item.lapses !== undefined && item.lapses <= now);

function lapse(item: Item, judged: Held): number | undefined {
	const at = Date.parse(judged.at);
	const left = item.due === undefined ? 0 : item.due * 1000 - at;
	return left >= LOOK_AGAIN_MS ? at + left / 2 : undefined;
}

/** An item as it stands, in few signs: what `hv waiting` shows of its version, and a judgment of it names. */
export const stamp = (item: Item) => item.version.slice(0, 8);

/** A judgment as it is given: of which item, and `of` its `stamp` as it was read. */
export type Given = { id: string; of: string } & Judgment;

/**
 * Judges the items of `queue` that `given` names. One that changed since it was read stays not judged. Returns the ids
 * given of those, and of what waits no longer. `wait` waits a moment for another process that writes the judgments.
 */
export function judge(store: string, queue: Queue, given: Given[], now: number, wait?: () => void): { gone: string[]; changed: string[] } {
	const items = new Map(queue.items.map((item) => [item.id, item]));
	const gone = given.map(({ id }) => id).filter((id) => !items.has(id));
	const changed = given.filter(({ id, of }) => items.has(id) && stamp(items.get(id)!) !== of).map(({ id }) => id);
	const judged = given
		.filter(({ id }) => !gone.includes(id) && !changed.includes(id))
		.map(({ id, urgent, important, why, step }) => [id, { urgent, important, why: line(why), step: line(step), at: new Date(now).toISOString(), of: items.get(id)!.version, kind: items.get(id)!.kind }] as const);
	rewrite(store, (held) => laid({ ...held, ...Object.fromEntries(judged) }, queue), wait);
	return { gone, changed };
}

/** The judgments that still hold: those of an item that waits as it was judged, or will again, and of one that may wait where this process does not see it: on a silent host, of a kind it does not know, of one a hub does not list, or from what could not be read. */
function standing(held: Record<string, Held>, queue: Queue): Record<string, Held> {
	const versions = new Map([...queue.items, ...queue.away].map((item) => [item.id, item.version]));
	const seen = (kind: string) => !queue.silent.length && KINDS.some((known) => known === kind && !queue.untold.includes(known));
	const unread = (id: string) => queue.unread.some(({ ids }) => ids.some((start) => (/[:/]$/.test(start) ? id.startsWith(start) : id === start)));
	return Object.fromEntries(Object.entries(held).filter(([id, { of, kind }]) => (versions.has(id) ? versions.get(id) === of : !seen(kind ?? kindIn(id)) || unread(id))));
}

/** The kind an id names (`Item.id`); a question's and a to-do's are spelled alike. */
const kindIn = (id: string) => KINDS.find((kind) => id.startsWith(`${kind}/`)) ?? "question";

/** The judgments that still hold, each saying whether the queue leaves its item out. */
function laid(held: Record<string, Held>, queue: Queue): Record<string, Held> {
	const kept = standing(held, queue);
	const left = leftOut(queue.items.map((item) => ({ ...item, judged: kept[item.id] })));
	const listed = new Set(queue.items.map(({ id }) => id));
	return Object.fromEntries(Object.entries(kept).map(([id, { left: was, ...one }]) => [id, (listed.has(id) ? left.has(id) : was) ? { ...one, left: true } : one]));
}

/** How often, and how long apart, the file's writer is waited for: it holds it for one read and one write, so after some 2 s it was killed at it. */
const WAITS = 400;
const pause = (): void => void Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 5);

/** Writes the judgments anew from what they are, no other process writing meanwhile. */
function rewrite(store: string, change: (held: Record<string, Held>) => Record<string, Held>, wait = pause): void {
	mkdirSync(store, { recursive: true });
	const writing = path.join(store, `${JUDGMENTS}.writing`);
	for (let waited = 0; ; waited++, wait()) {
		try {
			writeFileSync(writing, "", { flag: "wx" });
			break;
		} catch (error) {
			if ((error as NodeJS.ErrnoException).code !== "EEXIST") throw error;
			if (waited >= WAITS) rmSync(writing, { force: true });
		}
	}
	try {
		replace(store, JUDGMENTS, change(judgments(store)));
	} finally {
		rmSync(writing, { force: true });
	}
}

/** A timer: runs `then` after `ms`, unless the function it returns is called first. Keeps no process running. */
export type After = (ms: number, then: () => void) => () => void;
const after: After = (ms, then) => {
	// Node fires a timer longer than this at once.
	const timer = setTimeout(then, Math.min(ms, 2 ** 31 - 1)).unref();
	return () => clearTimeout(timer);
};

/** How the ranking stands, as the hub reads it from `ranking.json` (`container-hub --help`, --rank). Times are epoch seconds. */
interface Ranking {
	/** The hypervisor's process, and its start time in /proc: with either gone, nothing ranks. */
	pid: number;
	started: string;
	/** When the last ranking began; null before the first. */
	last: number | null;
	/** When the next one is due; null where nothing came since the last. */
	next: number | null;
	running: boolean;
	/** Seconds from one ranking to the next, at least. */
	every: number;
}

/** What the hypervisor's turns tell the ranking. */
export interface Ranker {
	/** A turn began that max asked a ranking of (`hv rank`). */
	taken(): void;
	/** The turn ended; where it `broke` off, what it left to judge is due again. */
	settled(broke: boolean): void;
	stop(): void;
}

/**
 * Follows the hub's event stream, and those of the hosts it relays. A judgment whose item changed or went leaves the file,
 * and `ask` starts the turn of a ranking when something is there to judge, at most one every `EVERY_MS`, across starts too, for
 * each item once until it is judged or changes. Where `ask` returns false no turn started, and the next look asks again.
 * A ranking max asked for (`hv rank`) counts as one. A hub that does not run is tried again every `retry` ms; any other failure goes to `failed`.
 */
export function watchQueue(config: HubConfig, store: string, ask: (text: string) => boolean, failed: (error: unknown) => void, given: { clock?: () => number; after?: After; retry?: number } = {}): Ranker {
	const { clock, after: timer, retry } = { clock: Date.now, after, retry: RETRY_MS, ...given };
	const stopping = new AbortController();
	const { signal } = stopping;
	const seconds = (ms: number) => (Number.isFinite(ms) ? ms / 1000 : null);
	/** What there is to judge, as the last look saw it. */
	let toJudge: string[] = [];
	/** What of it a ranking was given: it brings no other until it changes. */
	const ranked = new Set<string>();
	let last = -Infinity;
	try {
		last = (kept<Partial<Ranking>>(store, RANKING).last ?? -Infinity) * 1000;
	} catch (error) {
		failed(error);
	}
	/** When the next is due; Infinity where nothing came since the last. */
	let due = Infinity;
	let running = false;
	let cancel = () => {};
	let told = "";
	const tell = () => {
		const now: Ranking = { pid: process.pid, started: startedAt(), last: seconds(last), next: seconds(due), running, every: EVERY_MS / 1000 };
		const text = JSON.stringify(now);
		if (text === told) return;
		try {
			replace(store, RANKING, now);
			told = text;
		} catch (error) {
			failed(error);
		}
	};
	const taken = () => {
		last = clock();
		due = Infinity;
		running = true;
		for (const key of toJudge) ranked.add(key);
		tell();
	};

	const look = followQueue(
		config,
		store,
		(queue) => {
			const held = judgments(store);
			if (JSON.stringify(laid(held, queue)) !== JSON.stringify(held)) rewrite(store, (held) => laid(held, queue));

			const now = clock();
			// What he skipped is set aside for this sitting, so it brings no ranking until that is over.
			const unjudged = queue.items.filter((item) => open(item, now) && item.skipped === undefined);
			// No session hears his word on a ticket or a finding. Once it is carried out the thing changes or goes, and his mark with it.
			const words = queue.away.filter((item) => tracked(item) && item.said);
			toJudge = [...unjudged.map((item) => [item.id, item.version, item.judged?.at].join(" ")), ...words.map((item) => [item.id, item.version, item.said].join(" "))];
			// One that is due stays due since the same moment, or each look would write another one down, which the hub tells on as a change to look at.
			due = toJudge.some((key) => !ranked.has(key)) ? Math.min(due, Math.max(now, last + EVERY_MS)) : Infinity;
			if (due <= now && !running && ask(`${unjudged.length} of ${queue.items.length} to judge${words.length ? `, and max's word on ${words.length} to carry out` : ""}, ${by("ranking")}.`)) taken();
			tell();
			const next = Math.min(due > now ? due : Infinity, ...queue.items.flatMap((item) => (item.lapses !== undefined && item.lapses > now ? [item.lapses] : [])));
			cancel();
			cancel = Number.isFinite(next) ? timer(next - now, look) : () => {};
		},
		(error) => ["ENOENT", "ECONNREFUSED"].includes((error as NodeJS.ErrnoException).code ?? "") || failed(error),
		signal,
		retry,
	);
	tell();
	return {
		taken,
		settled(broke) {
			if (!running) return;
			running = false;
			if (broke) ranked.clear();
			tell();
			look();
		},
		stop() {
			stopping.abort();
			cancel();
		},
	};
}

/** This process's start time in /proc, which tells it from a later one of the same pid. */
const startedAt = () => readFileSync("/proc/self/stat", "utf8").split(") ").at(-1)!.split(" ")[19]!;

/**
 * Follows the queue over the hub's event stream and those of the hosts it relays, until `signal` ends it: hands it to
 * `now` as a stream opens and after each change, once more after the look under way however many changes come meanwhile.
 * A stream that ends is tried again every `retry` ms. What it answers with looks at once.
 */
export function followQueue(config: HubConfig, store: string, now: (queue: Queue) => void | Promise<void>, failed: (error: unknown) => void, signal: AbortSignal, retry = RETRY_MS): () => void {
	const followed = new Set<string>();
	const report = (error: unknown) => void (signal.aborted || failed(error));
	const look = oneAtATime(
		() =>
			waiting(config, store)
				.then((queue) => {
					if (signal.aborted) return;
					for (const peer of queue.peers) follow(`${relayed(peer)}/events`);
					return now(queue);
				})
				.catch(report),
		() => signal.aborted,
	);
	const follow = (stream: string) => {
		if (followed.has(stream)) return;
		followed.add(stream);
		void (async () => {
			while (!signal.aborted) {
				await listen(config, stream, (type) => CHANGES.has(type) && look(), signal).catch(report);
				await sleep(retry, undefined, { signal, ref: false }).catch(() => {});
			}
		})();
	};
	follow("/events");
	return look;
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
function itemsOf(index: HubIndex, peer?: string): Item[] {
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
					since: ask.written || unit.last || unit.started || undefined,
					links: (ask.links ?? []).map(({ text, href }) => ({ text: plain(text), href })),
					asked: { unit: unit.unit, handle: ask.handle, ...dirOf(unit), tickets: unit.worked_on ?? [], ...(peer === undefined ? {} : { peer }) },
				}),
			),
		);
	const life = (index.life?.items ?? [])
		.filter((item) => !item.at)
		.map((item) => versioned({ id: `life/${item.id}`, kind: "life" as const, from: item.source === "unfinished" ? "unfinished work" : item.source, title: item.title, detail: item.detail ?? "", recap: "", options: [], unblocks: "", due: item.due ?? undefined, links: [] }));
	const trackers = (index.tracked?.items ?? []).map(({ id, kind, of, title, detail, says, options, asks, unblocks, links }) => versioned({ id, kind, from: `${of}, ${says}`, title, detail, recap: "", options, unblocks, links, asks }));
	return [...asked, ...life, ...trackers].map((item) => {
		const mark = index.queue?.[item.id];
		return { ...item, away: awayBy(mark), ...(mark?.act === "done" && mark.word ? { said: mark.word } : {}), ...(mark?.act === "skip" ? { skipped: mark.until } : {}), ...(mark?.place ? { placed: mark.place } : {}) };
	});
}

/** What takes an item off max's list, in words, from the mark the hub keeps of his act on it. */
function awayBy(mark?: Mark): string | undefined {
	if (mark?.act === "later") return `put off until ${formatLocal(new Date(mark.until! * 1000))}`;
	if (mark?.act === "done") return mark.word ? `done: ${mark.word}` : "done";
	return mark?.act === "let-go" ? "let go" : undefined;
}

/** The sessions that run on one host, less those he put aside. */
function sessionsOf(index: HubIndex, peer?: string): Session[] {
	return index.units
		.filter((unit) => unit.session && unit.state !== undefined && unit.state !== "ended" && !unit.dismissed)
		.map((unit) => ({
			unit: unit.unit,
			code: unit.called ?? "",
			title: plain(unit.title),
			short: unit.short ?? "",
			project: unit.project ?? "",
			state: unit.tty_job ? "waiting" : unit.state!,
			stuck: unit.tty_job ? "a job of its own waits on him" : (unit.waiting_for ?? ""),
			said: plain(unit.status_line ?? ""),
			working: Boolean(unit.runs?.length || unit.background?.some(({ watcher }) => !watcher)),
			jobs: unit.background?.length ?? 0,
			last: unit.last ?? 0,
			asks: (unit.asks ?? []).map(({ handle, kind, headline, detail }) => ({ handle, kind, headline: plain(headline), detail: plain(detail) })),
			tickets: unit.worked_on ?? [],
			...(unit.context?.used_percentage === undefined ? {} : { used: unit.context.used_percentage }),
			...dirOf(unit),
			...(unit.account ? { page: `file://${unit.account}/session-pages/${unit.session}/index.html` } : {}),
			...(peer === undefined ? {} : { peer }),
		}));
}
const dirOf = ({ resume }: Unit) => ({ dir: /^cd (.+?) && /.exec(resume ?? "")?.[1] });

/** `item` with its version: a digest of what a judgment of it rests on, so not of when its record was written. */
function versioned(item: Omit<Item, "version" | "judged">): Item {
	const { title, detail, recap, options, unblocks, due } = item;
	return { ...item, version: createHash("sha256").update(JSON.stringify([title, detail, recap, options, unblocks, due])).digest("hex").slice(0, 16) };
}

/** The store's judgments by item id; none before the first. */
const judgments = (store: string) => kept<Record<string, Held>>(store, JUDGMENTS);

/** What the store's file `name` holds; an empty object before it is first written. */
export function kept<T extends object>(store: string, name: string): T {
	try {
		return JSON.parse(readFileSync(path.join(store, name), "utf8"));
	} catch (error) {
		if ((error as NodeJS.ErrnoException).code === "ENOENT") return {} as T;
		throw error;
	}
}

/** Replaces the store's file `name` whole, so the hub never reads half of it. */
export function replace(store: string, name: string, held: object) {
	mkdirSync(store, { recursive: true });
	const file = path.join(store, name);
	writeFileSync(`${file}.tmp`, `${JSON.stringify(held, null, 2)}\n`);
	renameSync(`${file}.tmp`, file);
}

/** The path under which the hub relays `peer`'s own. */
export const relayed = (peer: string) => `/h/${encodeURIComponent(peer)}`;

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
export function plain(html: string): string {
	return html
		.replace(/<\/(p|li|tr|h\d|div|pre|blockquote)>|<br\s*\/?>/g, "\n")
		.replace(/<\/t[dh]>/g, " ")
		.replace(/<[^>]*>/g, "")
		.replace(/&(\w+|#\w+);/g, (whole, name) => ENTITIES[name] ?? whole)
		.replace(/\s*\n\s*/g, "\n")
		.trim();
}

const line = (text: string) => text.replace(/\s+/g, " ").trim();
