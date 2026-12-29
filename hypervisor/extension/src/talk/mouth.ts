// The voice's sound where it comes through this process: played as it arrives, which is sooner than he hears it, and
// each word of it told at the time he does. What he spoke over is neither heard nor told.

import type { Sound } from "./voice.ts";

export interface Mouth {
	/** Mono PCM16LE at the rate the mouth has. */
	play(pcm: Buffer): void;
	/** `text` is heard at `at`, by `performance.now()`; without it, once what was played so far is. */
	say(text: string, at?: number): void;
	hush(): void;
	/** When what was played ends. */
	until(): number;
}

export function mouth(out: ReturnType<Sound["stream"]>, rate: number, said: (text: string) => void): Mouth {
	const words = new Set<NodeJS.Timeout>();
	let until = 0;
	return {
		play(pcm) {
			until = Math.max(until, performance.now()) + (pcm.length / 2 / rate) * 1000;
			out.play(pcm);
		},
		say(text, at = until) {
			const word = setTimeout(() => (words.delete(word), said(text)), Math.max(0, at - performance.now()));
			words.add(word);
		},
		hush() {
			for (const word of words) clearTimeout(word);
			words.clear();
			if (until > performance.now()) out.hush();
			until = 0;
		},
		until: () => until,
	};
}
