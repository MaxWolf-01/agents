// Adapted from pi-optchat (https://github.com/jonaslsaa/pi-optchat, src/checkpoint.ts), under the notice in ../LICENSE-pi-optchat.

import { execFile } from "node:child_process";
import { existsSync, rmSync, statSync, writeFileSync } from "node:fs";
import path from "node:path";
import { promisify } from "node:util";

const exec = promisify(execFile);

/** Each commit stores the day's log again as a loose object, and git's own gc counts objects, not bytes: past this size the commit packs them itself. */
const LOOSE_KIB = 16_384;
/** A git killed mid-commit leaves its lock behind. No live git holds one this long; a younger one may be at work, and the next turn commits. */
const STALE_LOCK_MS = 10 * 60_000;
const LOCKS = ["index.lock", "HEAD.lock", "refs/heads/main.lock"];

/** Commits what changed in the memory's directory to the git repository in it, made on the first call. */
export async function checkpoint(dir: string): Promise<void> {
	const git = async (...args: string[]) => (await exec("git", ["-C", dir, ...args], { maxBuffer: 1_000_000 })).stdout;
	if (!existsSync(path.join(dir, ".git"))) await git("init", "-q", "-b", "main");
	if (!existsSync(path.join(dir, ".gitignore"))) writeFileSync(path.join(dir, ".gitignore"), "/usage.jsonl\n*.tmp\n");
	for (const lock of LOCKS.map((name) => path.join(dir, ".git", name))) {
		const made = statSync(lock, { throwIfNoEntry: false })?.mtimeMs;
		if (made !== undefined && Date.now() - made < STALE_LOCK_MS) return;
		rmSync(lock, { force: true });
	}
	await git("add", "-A", "--", ".");
	if (!(await git("diff", "--cached", "--name-only")).trim()) return;
	await git("-c", "user.name=hypervisor", "-c", "user.email=hypervisor@localhost", "-c", "commit.gpgsign=false", "commit", "-q", "-m", "Save the hypervisor's memory");
	const loose = Number(/^size: (\d+)$/m.exec(await git("count-objects", "-v"))?.[1]);
	// Without cruft packs, the default only from git 2.40, young unreachable objects stay loose and every later commit would gc again.
	if (loose > LOOSE_KIB) await git("-c", "gc.cruftPacks=true", "gc", "--quiet").catch(() => {});
}
