// The mind behind the voice: the hypervisor's memory and what it can read, in a session of its own inside the talk's
// process. So it answers whether or not the hypervisor's window runs, and leaves that one's turns alone: memory is only
// read here, which needs no lock.

import { readFileSync } from "node:fs";
import path from "node:path";
import { type AgentSession, createAgentSession, DefaultResourceLoader, defineTool, ModelRuntime, SessionManager, SettingsManager, type ToolDefinition } from "@earendil-works/pi-coding-agent";
import { files, readMemory } from "memtree";
import { Type } from "typebox";
import { answer, exploreTools } from "../explore.ts";
import { KINDS } from "../prompt.ts";
import type { HubConfig, Item, Session } from "../queue.ts";
import { absolute } from "../paths.ts";
import { run } from "../run.ts";
import { formatLocal, formatSpan } from "../time.ts";
import { pageText } from "./hub.ts";
import { named, overview, whole } from "./sessions.ts";

export interface Mind {
	/** Takes his sessions as they stand now, what waits on him by its id, the most important first, and what is remembered of the talks before. */
	see(sessions: Session[], order: string[], past: string): void;
	/** What he may ask about all of it: what is on the hypervisor's radar, short and then longer, in the words the voice then has at hand. */
	radar(): Promise<string>;
	/** What he may ask of `item`: what its page and its changes hold, in the words the voice then has at hand. */
	brief(item: Item): Promise<string>;
	/** The answer to what he asked, `about` the item in hand, as the voice says it. */
	answer(question: string, about: Item | undefined, talk: { who: "max" | "voice"; text: string }[]): Promise<string>;
	/** The answer to a question on whom his words are for, by what waits on him, his sessions and the memory (`place.ts`). */
	place(question: string): Promise<string>;
	close(): void;
}

export interface MindConfig {
	home: string;
	store: string;
	hub: HubConfig;
	/** pi's directory, which holds the sign-in. */
	agentDir: string;
	profile?: string;
	/** Hands an order of his to the hypervisor's window. */
	tell(text: string): Promise<void>;
}

const MODEL = "claude-sonnet-5-6";
/** How long an answer may take before he is told that it takes longer. */
const ANSWER_MS = 45_000;
const BRIEF_MS = 90_000;
/** How long it may look for whom his words are for before he is asked. */
const PLACE_MS = 20_000;
const SEARCH_MS = 4000;
/** For how long what was read of an item or of the memory counts as how things stand. */
const FRESH_MS = 10 * 60_000;
/** How much of a page, and of a diff, one call gives. */
const PAGE = 30_000;
const DIFF = 30_000;

export async function mind(config: MindConfig): Promise<Mind> {
	const { home, store, agentDir } = config;
	const runtime = await ModelRuntime.create({ authPath: path.join(agentDir, "auth.json"), modelsPath: null });
	const model = runtime.getModel("anthropic", MODEL);
	if (!model) throw new Error(`pi knows no model ${MODEL}`);
	const settingsManager = SettingsManager.inMemory({});
	const memorized = () => readMemory({ store: files(path.join(store, "optchat", "profiles", config.profile ?? "hv"), { warn: () => {} }), kinds: KINDS, when: formatSpan, warn: () => {} });
	let memory = memorized();
	let sessions: Session[] = [];
	let order: string[] = [];
	let past = "";
	/** What he said last to it, word for word. */
	let words = "";
	const customTools = [
		defineTool({
			name: "sessions",
			label: "Sessions",
			description: "max's open sessions as they stand this moment, a line each; with session, all that is known of that one: what it said last, what it asks him, its page.",
			parameters: Type.Object({ session: Type.Optional(Type.String({ description: "What he called it: its code (k7m4, however he spelt it out), the start of its id, or words of its title." })) }),
			execute: async (_id, { session }) => {
				if (session === undefined) return answer(overview(sessions, order));
				const found = named(sessions, session);
				return answer(`${found.length === 1 ? "" : found.length ? "Several may be meant:\n\n" : "None is called that."}${found.map((one) => whole(one, Date.now())).join("\n\n")}`);
			},
		}),
		...exploreTools({ home, store }).map(quick),
		changesTool(home),
		defineTool({
			name: "zoom",
			label: "Zoom memory",
			description: "Open the line id+n of your memory into the two lines of n/2 under it; n = 1 gives the message whole.",
			parameters: Type.Object({ id: Type.Integer({ minimum: 0 }), n: Type.Optional(Type.Integer({ minimum: 1 })) }),
			execute: async (_id, { id, n = 1 }) => answer(memory.zoom(id, n)),
		}),
		defineTool({
			name: "page",
			label: "Page",
			description: `The text of a page an item links to, by its file:// address, from whichever host has it. ${PAGE / 1000},000 characters a call; offset reads on.`,
			parameters: Type.Object({ href: Type.String(), host: Type.Optional(Type.String({ description: "The host the item names, where it is not this one." })), offset: Type.Optional(Type.Integer({ minimum: 0 })) }),
			execute: async (_id, { href, host, offset = 0 }) => answer(cut(await pageText(config.hub, href, host), offset, PAGE)),
		}),
		defineTool({
			name: "tell_hypervisor",
			label: "Tell the hypervisor",
			description: "Hand on what max wants done, or what he says has changed: whole, with what it is about and which session, since the reader has not heard the talk. His own words go with it. It is taken up within a minute or so.",
			parameters: Type.Object({ text: Type.String() }),
			execute: async (_id, { text }) => (await config.tell(`From a talk with max by voice: ${text}\n\nHis words, as they were transcribed: "${words}"`), answer("Handed on.")),
		}),
	] as ToolDefinition[];
	const resourceLoader = new DefaultResourceLoader({ cwd: home, agentDir, settingsManager, noExtensions: true, noSkills: true, noPromptTemplates: true, noThemes: true, noContextFiles: true, systemPromptOverride: () => `${readFileSync(new URL("./mind.md", import.meta.url), "utf8").trim()}\n\n${memory.render()}` });
	await resourceLoader.reload();
	let loaded = { at: Date.now(), done: Promise.resolve() };
	/** Reads the memory again where that was a while ago, and says when it was read. */
	const load = () => {
		if (Date.now() > loaded.at + FRESH_MS) {
			memory = memorized();
			loaded = { at: Date.now(), done: resourceLoader.reload() };
		}
		return loaded;
	};

	/** What is known of one item: what was read for one question is there for the next. */
	const threads = new Map<string, Thread>();
	const opened = (first = "", tools = customTools): Thread => ({ session: load().done.then(() => createAgentSession({ cwd: home, agentDir, modelRuntime: runtime, model, thinkingLevel: "off", noTools: "builtin", customTools: tools, resourceLoader, settingsManager, sessionManager: SessionManager.inMemory(home) })).then(({ session }) => session), last: Promise.resolve(), first, past: "" });
	const threadOf = (about?: Item, purpose = ""): Thread => {
		const { at } = load();
		const key = `${about ? `${about.id} ${about.version}` : purpose} ${at}`;
		return threads.get(key) ?? threads.set(key, opened(about && `${told(about)}\n\n`)).get(key)!;
	};
	const turn = (thread: Thread, ask: string, ms: number): Promise<string> => {
		const answered = thread.last.catch(() => {}).then(async () => {
			const open = await thread.session;
			const late = setTimeout(() => void open.abort(), ms);
			const text = `${thread.first}${thread.past === past ? "" : `The talks you two had before:\n\n${past}\n\n`}Now: ${formatLocal(new Date())}\n\n${ask}`;
			Object.assign(thread, { first: "", past });
			await open.prompt(text).finally(() => clearTimeout(late));
			const said = open.messages.findLast((message) => message.role === "assistant");
			if (said?.stopReason === "aborted") throw new Error("it took too long");
			if (!said || said.stopReason === "error") throw new Error(said?.errorMessage ?? "it said nothing");
			return said.content.flatMap((part) => (part.type === "text" ? [part.text] : [])).join("").trim();
		});
		thread.last = answered;
		return answered;
	};
	const brief = async (item: Item): Promise<string> => {
		const thread = threadOf(item);
		// Another talk may ask for the same.
		if (thread.brief && Date.now() < thread.brief.at + FRESH_MS) return thread.brief.text;
		thread.briefing = true;
		try {
			thread.brief = { text: await turn(thread, `On "${item.title}". ${BRIEF}`, BRIEF_MS), at: Date.now() };
			return thread.brief.text;
		} catch (error) {
			if (!thread.asked) throw error;
			// His question went before it; what was read by then is known.
			thread.asked = false;
			return await brief(item);
		} finally {
			thread.briefing = false;
		}
	};

	return {
		see: (now, waits, before) => void ([sessions, order, past] = [now, waits, before]),
		// In a thread of its own, so that his first question does not wait for it.
		radar: () => turn(threadOf(undefined, "radar"), `${overview(sessions, order)}\n\n${RADAR}`, BRIEF_MS),
		brief,
		answer(question, about, talk) {
			words = question;
			const thread = threadOf(about);
			if (thread.briefing) {
				thread.asked = true;
				void thread.session.then((open) => open.abort());
			}
			return turn(thread, `${overview(sessions, order)}\n\nThe talk now:\n${talk.map(({ who, text }) => `${who === "max" ? "max" : "the voice"}: ${text}`).join("\n")}\n\nmax says: "${question}"\n\n${ANSWER}`, ANSWER_MS);
		},
		// Each in a thread of its own, since two may be asked at once. It passes nothing on itself: the talk does, by its answer.
		place(question) {
			const thread = opened("", customTools.filter(({ name }) => name !== "tell_hypervisor"));
			return turn(thread, `${overview(sessions, order)}\n\n${question}`, PLACE_MS).finally(() => thread.session.then((open) => open.dispose()));
		},
		close() {
			for (const { session } of threads.values()) void session.then((open) => open.abort().finally(() => open.dispose())).catch(() => {});
			threads.clear();
		},
	};
}

interface Thread {
	session: Promise<AgentSession>;
	/** Its latest turn, which the next one waits for. */
	last: Promise<unknown>;
	/** What its first turn opens with. */
	first: string;
	/** What it was told last of the talks before: a new talk remembers one more. */
	past: string;
	brief?: { text: string; at: number };
	briefing?: boolean;
	/** A question of his cut the brief short. */
	asked?: boolean;
}

/** `tool`, stopped after a while: he waits, and a search of a whole home does not end. What it had found by then counts. */
const quick = (tool: ToolDefinition): ToolDefinition => ({ ...tool, execute: (id, params, signal, ...rest) => tool.execute(id, params, AbortSignal.any([AbortSignal.timeout(SEARCH_MS), ...(signal ? [signal] : [])]), ...rest) });

const BRIEF = "The voice brings this up now, or soon. Read what he may ask about, above all the page it links to and the changes it is about, in as few calls as that takes: he hears of it in seconds. Search in its session's directory, never in all of home. Look first whether it is settled already, merged, shipped or done by somebody else, since it was asked a while ago: if so, say that in your first sentence. Then write what the voice needs to answer him, in at most 250 words: what was done and why, what the page or the diff holds, its largest parts first, what was checked, what is open, and what a yes sets going.";
const RADAR = "Write what the voice needs when he asks what is on your radar, what goes on, or what he is to look at first: from this list and your memory, with no call unless one is needed. First the short version, 40 words at most: what matters most and why, and how many sessions stand still because of him. Then, under it, the five to eight things that matter most, each in one or two spoken sentences that say something of substance, never only its title: where it stands, what hangs on it, and what it needs of him, with the session it is in by its title. Leave out what is done, and say of nothing that it is done or blocked unless the list says so: it is of this minute, and your memory is not. Say of what you know from memory alone how old it is.";
const ANSWER = "Answer him within seconds: from the list, your memory and what you have read where they hold the answer, else with one or two calls. One to four short spoken sentences, the answer first. The list is of this minute, your memory is older: where they differ the list holds, and what you know from memory alone you say with its age. Where he tells you something and asks nothing, such as that a thing is done already or what is to happen with it, hand it on and say only that you did.";

/** An item as the mind is given it: all the queue has, and where its work lies. */
function told(item: Item): string {
	const { asked } = item;
	return [
		`This waits on max: "${item.title}"`,
		`From: ${item.from}.`,
		item.detail,
		item.recap && `What it rests on: ${item.recap}`,
		item.options.length && `Options: ${item.options.join(" ")}`,
		item.unblocks && `His answer sets going: ${item.unblocks}`,
		...item.links.map(({ text, href }) => `Its page "${text}": ${href}`),
		asked?.dir && `Its session works in ${asked.dir}${asked.peer ? `, on the host ${asked.peer}, whose files you reach only as pages` : ""}.`,
		asked?.tickets?.length && `Its tickets, each a file under agent/tickets/ there: ${asked.tickets.join(", ")}.`,
	].filter(Boolean).join("\n");
}

const cut = (text: string, offset: number, limit: number) => (text.length > offset + limit ? `${text.slice(offset, offset + limit)}\n(${text.length} characters; offset ${offset + limit} reads on)` : text.slice(offset));

/** What a branch changes, as git tells it. Nothing a repo's own settings name is run for it. */
export function changesTool(home: string): ToolDefinition {
	return defineTool({
		name: "changes",
		label: "Changes",
		description: `What a git branch changes against the repo's main one: its commits and each file's size of change, or with file that file's diff, ${DIFF / 1000},000 characters a call. Without a branch, the repo's worktrees and latest branches.`,
		parameters: Type.Object({ dir: Type.String({ description: "A directory in the repo: absolute, or under ~/." }), branch: Type.Optional(Type.String()), file: Type.Optional(Type.String({ description: "From the repo's root." })), offset: Type.Optional(Type.Integer({ minimum: 0 })) }),
		execute: async (_id, { dir, branch, file, offset = 0 }, signal) => {
			const git = (...args: string[]) => run("git", ["-C", absolute(home, dir), "-c", "core.fsmonitor=false", ...args], { signal, timeout: 15_000 });
			if (branch === undefined) return answer(`${await git("worktree", "list")}\n${await git("for-each-ref", "--sort=-committerdate", "--count=25", "--format=%(refname:short) %(committerdate:relative): %(subject)", "refs/heads")}`);
			const tip = (await git("rev-parse", "--verify", "--end-of-options", `${branch}^{commit}`)).trim();
			const main = await Promise.any(["master", "main"].map((name) => git("rev-parse", "--verify", `refs/heads/${name}`)));
			const base = (await git("merge-base", main.trim(), tip)).trim();
			if (base === tip) return answer(`Everything on ${branch} is on the main branch already. Its latest commits:\n${await git("log", "-8", "--stat=100", "--format=%h %s%n%b", tip)}`);
			if (file !== undefined) return answer(cut(await git("diff", "--no-ext-diff", "--no-textconv", base, tip, "--", file), offset, DIFF));
			return answer(cut(`${await git("log", "--format=%h %s%n%b", `${base}..${tip}`)}\n${await git("diff", "--no-ext-diff", "--stat=120", base, tip)}`, offset, DIFF));
		},
	}) as ToolDefinition;
}
