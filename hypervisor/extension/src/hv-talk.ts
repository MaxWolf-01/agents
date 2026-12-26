// `hv talk`: max talks with the hypervisor by voice, about what waits on him.

import { spawn } from "node:child_process";
import { mkdirSync, readFileSync } from "node:fs";
import { homedir } from "node:os";
import path from "node:path";
import { parseArgs } from "node:util";
import { inbox } from "./inbox.ts";
import { hubOf } from "./queue.ts";
import { ask } from "./talk/hub.ts";
import { decide } from "./talk/decide.ts";
import { gptLive } from "./talk/gpt-live.ts";
import { takeReplies } from "./talk/reply.ts";
import { logTo, startTalk } from "./talk/run.ts";
import { serve } from "./talk/server.ts";
import { guarded } from "./talk/voice.ts";

export const USAGE = `usage: hv talk [--port N] [--at URL]... [--no-open] [--hub SOCKET]

Talk with the hypervisor by voice about what waits on you, hands off. It opens a page that opens the microphone and
speaks first: the most important thing in your hub's queue, whose own page comes up beside it. Say what you think of it,
ask about it, or say "next", "not now", "show me" or "that's all". What you answer is typed into the session that
asked, in your own words. The microphone is open while the page says so, from two rising notes to two falling ones;
ctrl+c here, "end" on the page or closing it ends the talk.

A line to the voice costs $0.05 a minute and is open only while one of you has something to say.

  --port N       the port of this machine the page is on (default 8378; 0 picks one)
  --at URL       an address the page is opened at from elsewhere, such as https://host.tailnet.ts.net:8378 once
                 \`tailscale serve\` puts the port there; repeatable
  --no-open      print the page's address and open nothing
  --hub SOCKET   the hub whose queue it is (default ~/.local/state/container-hub/hub.sock)

OpenAI hears the talk, and is given what waits on you, but for what names helferline. OPENAI_API_KEY is its key, which hv
takes from your secrets where it is not set. Each talk is kept, word for word, in $HV_STORE/talks/.`;

if (import.meta.main) {
	const { values } = options();
	if (values.help) {
		console.log(USAGE);
		process.exit(0);
	}
	const { OPENAI_API_KEY: key, HV_STORE: store } = process.env;
	if (!key || !store) fail(`${key ? "HV_STORE" : "OPENAI_API_KEY"} is not set; start it as hv talk`);
	const hub = values.hub ? { socket: values.hub } : hubOf(homedir());
	const { url: hubUrl } = (await ask(hub, "GET", "/.health").catch((error) => fail(`${error.message}; what waits on you is its queue`))) as { url: string };
	const messages = inbox(store);
	const voice = guarded(gptLive({ key }));
	const prompt = readFileSync(new URL("./talk/prompt.md", import.meta.url), "utf8");
	mkdirSync(store, { recursive: true });
	const pageOf = (href: string, peer?: string) => (href.startsWith("file://") ? `${hubUrl}${peer === undefined ? "" : `/h/${encodeURIComponent(peer)}`}/f${new URL(href).pathname}` : href);

	const served = await serve({
		port: Number(values.port),
		at: values.at,
		log: (line) => console.log(line),
		begin: (sound, screen) => startTalk({ hub, store, inbox: messages, voice, prompt, pageOf, decide: (state) => decide(state, { key }), log: logTo(path.join(store, "talks"), new Date().toISOString().replace(/[:.]/g, "-")) }, sound, screen),
	}).catch((error) => fail(error.code === "EADDRINUSE" ? `port ${values.port} is taken, by another hv talk where one runs: http://127.0.0.1:${values.port}/` : error.message));
	const stop = await takeReplies(store, (ask, text) => {
		served.talk()?.replied(ask, text);
		return served.talk() !== undefined;
	});
	console.log(`The talk is at ${served.url}; ctrl+c ends it.`);
	if (!values["no-open"]) spawn("xdg-open", [served.url], { stdio: "ignore", detached: true }).on("error", () => console.error("open it in a browser")).unref();
	for (const signal of ["SIGINT", "SIGTERM", "SIGHUP"] as const)
		process.once(signal, async () => {
			stop();
			await served.close();
			process.exit(0);
		});
}

function options() {
	try {
		return parseArgs({ options: { port: { type: "string", default: "8378" }, at: { type: "string", multiple: true, default: [] }, "no-open": { type: "boolean", default: false }, hub: { type: "string" }, help: { type: "boolean", short: "h", default: false } } });
	} catch (error) {
		return fail(`${(error as Error).message}; hv talk --help lists the options`);
	}
}

function fail(why: string): never {
	console.error(`hv talk: ${why}`);
	process.exit(2);
}
