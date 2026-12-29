/** Looks once at the start and every `ms` after; a look that fails goes to `failed`. */
export function watch(look: () => Promise<void>, ms: number, failed: (error: unknown) => void) {
	const looked = () => look().catch(failed);
	const timer = setInterval(() => void looked(), ms);
	timer.unref();
	return { look: looked, stop: () => clearInterval(timer), started: looked() };
}
