/** What a command was given to say: its arguments, or without any, its stdin. */
export async function said(args: string[]): Promise<string> {
	if (args.length || process.stdin.isTTY) return args.join(" ").trim();
	const chunks: Buffer[] = [];
	for await (const chunk of process.stdin) chunks.push(chunk as Buffer);
	return Buffer.concat(chunks).toString().trim();
}

/** Runs a command of `hv`'s on its arguments and the store, or prints how it is used: with `--help`, and where `takes` refuses them. */
export async function command(usage: string, takes: (args: string[]) => boolean, does: (args: string[], store: string) => Promise<string>): Promise<void> {
	const args = process.argv.slice(2);
	const help = args[0] === "--help" || args[0] === "-h";
	const name = usage.match(/^usage: (hv \w+)/)![1];
	const store = process.env.HV_STORE;
	if (help || !takes(args) || !store) {
		(help ? console.log : console.error)(store || help ? usage : `${name}: HV_STORE is not set; run it as ${name}\n\n${usage}`);
		process.exit(help ? 0 : 2);
	}
	try {
		console.log(await does(args, store));
	} catch (error) {
		console.error(`${name}: ${(error as Error).message}`);
		process.exit(1);
	}
}
