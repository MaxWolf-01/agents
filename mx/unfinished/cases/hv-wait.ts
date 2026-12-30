#!/usr/bin/env bun
/**
 * The hypervisor's waits, which outlive it: a timer, or a command such as `job wait build`, and then a ping.
 *
 *   hv-wait.ts timer <id> <seconds> <note>
 *   hv-wait.ts on <id> <note> <command> [<args>...]
 *   hv-wait.ts go wait:<id>      what `unfinished` runs, once it is due and after every crash
 */
import { spawnSync } from "node:child_process";
import { hold, put } from "../unfinished.ts";

const [verb, name = "", ...rest] = process.argv.slice(2);
const go = ["hv-wait.ts", "go"];

if (verb === "timer") {
	put(`wait:${name}`, { about: { note: rest[1] }, due: Number(rest[0]), go });
} else if (verb === "on") {
	put(`wait:${name}`, { about: { note: rest[0], command: rest.slice(1) }, go });
} else {
	const wait = hold<{ note: string; command?: string[] }>(name);
	const { note, command } = wait.about;
	const waited = ([program = "", ...args]: string[]) => {
		const { error, signal, stdout } = spawnSync(program, args, { encoding: "utf8" });
		if (error || signal) throw error ?? new Error(`the wait was ended by ${signal}`);
		return stdout.trim();
	};
	const said = command ? wait.step("waited", () => waited(command), { again: true }) : "The time is up.";
	wait.step("ping", () => put(`mail:hypervisor:${name.replace("wait:", "")}`, { about: { body: `${said} Your note: ${note}` } }), { again: true });
}
