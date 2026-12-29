// Whether something is named in what was said aloud, where a transcription wrote it down.

interface Named {
	id: string;
	title: string;
	material: string;
	code?: string;
}

/** Whether `text` names `item`: a sentence of it has words of the title, or of the session's code, that no other of `items` has, one for every dozen it is long. */
export function names(text: string, item: Named, items: Named[]): boolean {
	const others = new Set(items.filter(({ id }) => id !== item.id).flatMap(({ title, material }) => termsOf(`${title} ${material}`)));
	const own = termsOf(item.title).filter((term) => !others.has(term) && !COMMON.has(term));
	return text.split(/[.?!]\s/).some((sentence) => {
		const words = termsOf(sentence);
		const hits = own.filter((term) => words.some((word) => word === term || (term.length >= 5 && word.length >= 5 && (word.startsWith(term) || term.startsWith(word)))));
		return hits.length > sentence.split(/\s+/).length / 12;
	}) || (item.code !== undefined && /\d/.test(item.code) && spelt(text).includes(item.code));
}
const termsOf = (text: string) => text.toLowerCase().match(/[\p{L}\p{N}]{4,}/gu) ?? [];
/** Words of a title that a sentence may have by chance. */
export const COMMON = new Set("the and for one that are was not you about after again also before could does done each every first from have into just make more next only other over page session should some still than that their them then there these they this those through what when where which will with work would your".split(" "));

const DIGITS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"];
/** A code as it was said, "K seven, M four", as it is written: k7m4. */
export const spelt = (said: string) => (said.toLowerCase().match(/[a-z]+|\d/g) ?? []).map((part) => (DIGITS.includes(part) ? DIGITS.indexOf(part) : part)).join("");
