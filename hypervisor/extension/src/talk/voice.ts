// The seam every voice sits behind. A voice hears max and speaks to him; what it is told and what it hands over is the
// same for each, so another one is one more file like `gpt-live.ts` or `cascade.ts`, and a line in `voices.ts`.
// The sound itself is the page's: over WebRTC straight between the page and the service, or as PCM through this process.

import { namesWork } from "./outward.ts";

/** What a line opens with. */
export interface Opening {
	/** How to talk, and what waits on him. */
	instructions: string;
	/** What was said before in this talk, oldest first. */
	history: { who: "max" | "voice"; text: string }[];
	/** What the voice does first. */
	say: string;
	/** Names and terms he may say. */
	terms: string[];
}

/** The page's end of the sound. A voice uses one of the two. */
export interface Sound {
	/** The page's WebRTC offer; `accept` gives it the service's answer. */
	offer(): Promise<string>;
	accept(sdp: string): void;
	/** Mono PCM16LE both ways. `play` takes what he is to hear, and `hush` drops what he has not heard of it yet. */
	stream(rates: { hears: number; speaks: number }, heard: (pcm: Buffer) => void): { play(pcm: Buffer): void; hush(): void };
}

/** What a line tells the talk. */
export interface Hears {
	heard(text: string): void;
	said(text: string): void;
	/** The voice hands over what it cannot do itself. */
	handed(ask: string): void;
	/** What the line has cost so far. */
	cost(usd: number): void;
	closed(why: string): void;
}

export interface VoiceLine {
	/** Tells the voice what to do now. */
	instruct(text: string): void;
	/** Gives it what it may need, unspoken; with `ask`, on what it handed over. */
	know(text: string, ask?: string): void;
	/** Has it say `text`, in its own words. */
	tell(text: string, ask?: string): void;
	close(): void;
}

export interface Voice {
	open(opening: Opening, sound: Sound, hears: Hears): Promise<VoiceLine>;
}

const KEPT_BACK = "This is about his work, so it cannot be said here: tell him that it is on the page.";

/** `voice`, given nothing that names max's work. Every voice is opened through this. */
export function guarded(voice: Voice): Voice {
	const safe = (text: string) => (namesWork(text) ? KEPT_BACK : text);
	return {
		async open({ instructions, history, say, terms }, sound, hears) {
			const kept = { instructions: instructions.split("\n").filter((line) => !namesWork(line)).join("\n"), history: history.filter((line) => !namesWork(line)), say: safe(say), terms: terms.filter((term) => !namesWork(term)) };
			const line = await voice.open(kept, sound, hears);
			return { instruct: (text) => line.instruct(safe(text)), know: (text, ask) => line.know(safe(text), ask), tell: (text, ask) => line.tell(safe(text), ask), close: () => line.close() };
		},
	};
}
