// The microphone on the audio thread. It says when it hears something that may be him, and while a line is being opened
// it keeps what it hears: the line then gets that first, and catches up over his pauses, so his first words are not lost.

const FRAME_S = 0.02;
/** Sound this much over the room's own, for this many of the last frames, may be him. */
const OVER_DB = 14;
const FRAMES = 25;
const LOUD = 12;
/** What is kept before a stir, and at most. */
const LEAD_S = 1.2;
const KEEP_S = 30;

class Mic extends AudioWorkletProcessor {
	constructor() {
		super();
		this.open = false;
		this.kept = [];
		this.frame = [];
		this.floor = -50;
		this.loud = [];
		this.stirred = false;
		this.port.onmessage = ({ data }) => {
			// Opened for another reason than him, there is nothing to catch up on.
			if (!data.open || !this.stirred) this.kept = [];
			this.open = data.open;
			this.stirred = false;
		};
	}

	process([input], [output]) {
		const heard = input[0];
		const out = output[0];
		if (!heard) return true;
		const block = heard.slice();
		const db = 10 * Math.log10(block.reduce((sum, x) => sum + x * x, 0) / block.length + 1e-10);
		this.listen(db, block.length);
		this.kept.push({ block, quiet: db < this.floor + 6 });
		const blocks = (seconds) => Math.ceil((seconds * sampleRate) / block.length);
		if (!this.open) {
			this.kept.splice(0, this.kept.length - blocks(this.stirred ? KEEP_S : LEAD_S));
			return true;
		}
		// Behind the room by what was kept: a pause is what may be left out.
		if (this.kept.length > 8) {
			const quiet = this.kept.findIndex((one, i) => one.quiet && this.kept[i + 1]?.quiet);
			if (quiet >= 0) this.kept.splice(quiet, 1);
		}
		out.set(this.kept.shift().block);
		return true;
	}

	/** Follows the room's own level, and says so when the last half second rose well over it. */
	listen(db, length) {
		this.frame.push(db);
		if (this.frame.length * length < FRAME_S * sampleRate) return;
		const level = Math.max(...this.frame);
		this.frame = [];
		this.loud.push(level > this.floor + OVER_DB);
		if (this.loud.length > FRAMES) this.loud.shift();
		// Down at once, up slowly: a steady engine becomes the room, a sentence does not.
		this.floor += (level - this.floor) * (level < this.floor ? 0.2 : 0.004);
		const count = this.loud.filter(Boolean).length;
		this.port.postMessage({ level });
		if (!this.open && !this.stirred && count >= LOUD) {
			this.stirred = true;
			this.port.postMessage({ stirred: true });
		}
	}
}
registerProcessor("mic", Mic);

/** The sound as mono PCM16LE at `rate`, 40 ms at a time. What is too high for that rate is taken out before it. */
class Take extends AudioWorkletProcessor {
	constructor({ processorOptions: { rate } }) {
		super();
		this.step = sampleRate / rate;
		this.size = rate / 25;
		this.next = 0;
		this.last = 0;
		this.pcm = [];
	}

	process([input]) {
		const heard = input[0];
		if (!heard) return true;
		for (; this.next < heard.length; this.next += this.step) {
			const i = Math.floor(this.next);
			const before = i ? heard[i - 1] : this.last;
			this.pcm.push(Math.max(-1, Math.min(1, before + (heard[i] - before) * (this.next - i))) * 32767);
		}
		this.next -= heard.length;
		this.last = heard.at(-1);
		if (this.pcm.length >= this.size) {
			const pcm = Int16Array.from(this.pcm);
			this.port.postMessage(pcm.buffer, [pcm.buffer]);
			this.pcm = [];
		}
		return true;
	}
}
registerProcessor("take", Take);
