// `hv talk`: max talks with the hypervisor by voice, about what waits on him.

import { spawn } from "node:child_process";
import { EventEmitter } from "node:events";
import { mkdirSync, readFileSync } from "node:fs";
import { homedir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { parseArgs } from "node:util";
import { hubOf } from "./queue.ts";
import { run } from "./run.ts";
import { ask } from "./talk/hub.ts";
import { decide } from "./talk/decide.ts";
import { type Screen, startTalk } from "./talk/run.ts";
import { logTo, memoryOf, pastTalks } from "./talk/talks.ts";
import { mind } from "./talk/mind.ts";
import { serve } from "./talk/server.ts";
import type { Sound } from "./talk/voice.ts";
import { VOICES } from "./talk/voices.ts";
import { hearWords, type Words } from "./talk/word.ts";

/** The `hv` script, which tells the hypervisor's window of a message and starts it where it does not run. */
const HV = fileURLToPath(new URL("../../hv", import.meta.url));
/** How many of the last talks the page shows. */
const SHOWN = 10;

export const USAGE = `usage: hv talk [--try] [--voice NAME] [--port N] [--at URL]... [--no-open] [--hub SOCKET]

Talk with the hypervisor by voice about what waits on you, hands off. It opens a page that opens the microphone and
speaks first: the most important thing in your hub's queue, whose own page comes up beside it. Say what you think of it,
ask about it, or say "next", "not now", "show me" or "that's all". What you answer is typed into the session that
asked, in your own words, and you hear which one that was: "that was not for them" takes it back. What cannot be undone,
such as a release, is said back to you first and waits for your yes. Where it is not plain whom your words are for, that
is looked at for some seconds, and you are asked where it stays unclear. "Not before the first of March" puts a thing off: the hypervisor's window works out until when, and you hear
the time once the hub's list has it so. "That's done, I called them" takes it off that list as done.
Ask what is on its radar, which sessions are blocked, or for a session's code, by which you can also name one. Questions
are looked up in the hypervisor's memory, the page, the files and the diffs, whether or not its window runs. An idea, an
order or thinking aloud goes to that window in your words, and it starts for it.

A browser may keep the page silent until you click it; no talk begins before you can hear it.
Say "I don't hear anything" where you still hear nothing: the talk stops, and the page says what to press.
The microphone is open while the page says so, from two rising notes to two falling ones. Ctrl+c here, "end" on the
page or closing it ends the talk.

  --try          open the page without starting a talk, to set how loud the voice is
  --voice NAME   who hears and speaks; a line to it is open, and paid for, only while one of you has something to say
                   gemini    Google, about $0.04 a minute, and the default once your secrets hold gemini-cloud-credit: a
                             GEMINI_API_KEY of a project on the paid tier. On the free one Google may improve its products
                             with what it hears, and allows 20 lines a day
                   gpt-live  OpenAI, about $0.05 a minute; the default until then, and the one to take where Google refuses
                   cascade   ElevenLabs hears and speaks, OpenAI thinks, about $0.03 a minute; needs ELEVENLABS_API_KEY
  --port N       the port of this machine the page is on (default 8378; 0 picks one)
  --at URL       an address the page is opened at from elsewhere, a phone say: https://host.tailnet.ts.net:8378 once
                 \`tailscale serve --https=8378 8378\` runs beside this; repeatable
  --no-open      print the page's address and open nothing
  --hub SOCKET   the hub whose queue it is (default ~/.local/state/container-hub/hub.sock)

The voice's maker hears the talk and is given what waits on you, reminders about your health and life included. OpenAI
reads your words whichever voice it is, with OPENAI_API_KEY, which hv takes from your secrets where it is not set. Claude
looks up what you ask, on the hypervisor's own sign-in.

Each talk is kept, word for word, in $HV_STORE/talks/, and the page shows the last ones. The next talk remembers them, and
does not bring up again what you answered in them until something about it changes. When a talk ends, the hypervisor's window finds it in its inbox.`;

if (import.meta.main) {
	const { values } = options();
	if (values.help) {
		console.log(USAGE);
		process.exit(0);
	}
	const { OPENAI_API_KEY: key, HV_STORE: store } = process.env;
	const chosen = Object.hasOwn(VOICES, values.voice) ? VOICES[values.voice]! : fail(`no voice ${values.voice}; there is ${Object.keys(VOICES).join(", ")}`);
	const missing = ["HV_STORE", "OPENAI_API_KEY", ...chosen.keys].find((name) => !process.env[name]);
	if (missing || !key || !store) fail(`${missing} is not set; start it as hv talk`);
	const hub = values.hub ? { socket: values.hub } : hubOf(homedir());
	const { url: hubUrl } = (await ask(hub, "GET", "/.health").catch((error) => fail(`${error.message}; what waits on you is its queue`))) as { url: string };
	const { PI_CODING_AGENT_DIR: agentDir = path.join(store, "optchat-pi"), HV_PROFILE: profile } = process.env;
	const tell = async (text: string, waits = false) => {
		await run(HV, ["tell", ...(waits ? [] : ["--ping"])], { input: text });
	};
	const thinks = await mind({ home: homedir(), store, hub, agentDir, profile, tell }).catch((error) => fail(`the hypervisor's mind does not open: ${error.message}`));
	const voice = chosen.voice({ ...process.env } as Record<string, string>);
	// What this starts, git and the hypervisor's window among it, has no use for them.
	for (const name of ["OPENAI_API_KEY", ...chosen.keys]) delete process.env[name];
	const prompt = readFileSync(new URL("./talk/prompt.md", import.meta.url), "utf8");
	mkdirSync(store, { recursive: true });
	const pageOf = (href: string, peer?: string) => (href.startsWith("file://") ? `${hubUrl}${peer === undefined ? "" : `/h/${encodeURIComponent(peer)}`}/f${new URL(href).pathname}` : href);

	const talks = path.join(store, "talks");
	const words: Words = new EventEmitter();
	const begin = (sound: Sound, screen: Screen) => {
		const past = memoryOf(talks, Date.now());
		return startTalk({ hub, store, tell, words, mind: thinks, voice, prompt, pageOf, decide: (state) => decide(state, { key }), log: logTo(past.file), past }, sound, screen);
	};
	const served = await serve({
		port: Number(values.port),
		at: values.at,
		log: (line) => console.log(line),
		past: () => ({ dir: talks, talks: pastTalks(talks, SHOWN) }),
		begin,
	}).catch((error) => fail(error.code === "EADDRINUSE" ? `port ${values.port} is taken, by another hv talk where one runs: http://127.0.0.1:${values.port}/` : error.message));
	const hearing = await hearWords(store, words);
	const url = `${served.url}${values.try ? "?try" : ""}`;
	console.log(`The talk is at ${url}; ctrl+c ends it.`);
	if (!values["no-open"]) spawn("xdg-open", [url], { stdio: "ignore", detached: true }).on("error", () => console.error("open it in a browser")).unref();
	for (const signal of ["SIGINT", "SIGTERM", "SIGHUP"] as const)
		process.once(signal, async () => {
			await served.close();
			thinks.close();
			hearing.close();
			process.exit(0);
		});
}

function options() {
	try {
		return parseArgs({ options: { port: { type: "string", default: "8378" }, at: { type: "string", multiple: true, default: [] }, "no-open": { type: "boolean", default: false }, try: { type: "boolean", default: false }, hub: { type: "string" }, voice: { type: "string", default: "gpt-live" }, help: { type: "boolean", short: "h", default: false } } });
	} catch (error) {
		return fail(`${(error as Error).message}; hv talk --help lists the options`);
	}
}

function fail(why: string): never {
	console.error(`hv talk: ${why}`);
	process.exit(2);
}
