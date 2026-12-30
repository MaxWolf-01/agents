/** Does `work` at each call of what it returns, one at a time until `over`: however many calls come meanwhile, once more after the one under way. */
export function oneAtATime(work: () => Promise<void>, over: () => boolean): () => void {
	let working = false;
	let again = false;
	return async () => {
		again = true;
		if (working) return;
		working = true;
		while (again && !over()) {
			again = false;
			await work();
		}
		working = false;
	};
}
