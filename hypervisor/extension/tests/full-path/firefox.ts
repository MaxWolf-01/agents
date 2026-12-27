// A real Firefox without a window, on a profile of its own, driven over Marionette, the protocol it speaks itself:
// https://firefox-source-docs.mozilla.org/testing/marionette/Protocol.html

import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdirSync, writeFileSync } from "node:fs";
import net from "node:net";
import path from "node:path";
import { createInterface } from "node:readline";

export interface Firefox {
	go(url: string): Promise<void>;
	/** What the body of a function, `script`, returns in the page, awaited. */
	page<T>(script: string, ...args: unknown[]): Promise<T>;
	/** The same in Firefox's own code, which may change what the page is allowed. */
	browser<T>(script: string, ...args: unknown[]): Promise<T>;
	/** A click as a person's, on the element `selector` finds. */
	click(selector: string): Promise<void>;
	close(): Promise<void>;
}

/** Starts it on the new profile `dir`. Its microphone is made up and allowed, and its sound goes to a device that plays nothing, so it needs no sound server. */
export async function firefox(dir: string, env: NodeJS.ProcessEnv): Promise<Firefox> {
	mkdirSync(dir);
	const prefs = { "marionette.port": 0, "media.navigator.streams.fake": true, "media.navigator.permission.disabled": true, "media.cubeb.backend": "alsa" };
	const alsa = path.join(dir, "asound.conf");
	writeFileSync(alsa, "pcm.!default { type null }\nctl.!default { type null }\n");
	writeFileSync(path.join(dir, "user.js"), Object.entries(prefs).map(([name, value]) => `user_pref(${JSON.stringify(name)}, ${JSON.stringify(value)});\n`).join(""));
	const browser = spawn("firefox", ["--headless", "--no-remote", "--marionette", "--profile", dir, "about:blank"], { env: { ...env, ALSA_CONFIG_PATH: alsa, MOZ_REMOTE_ALLOW_SYSTEM_ACCESS: "1" }, stdio: ["ignore", "pipe", "pipe"] });
	const said: string[] = [];
	const port = await new Promise<number>((found, gone) => {
		for (const stream of [browser.stdout, browser.stderr])
			createInterface({ input: stream }).on("line", (line) => {
				said.push(line);
				const listening = /Listening on port (\d+)/.exec(line);
				if (listening) found(Number(listening[1]));
			});
		browser.once("exit", () => gone(new Error(`Firefox ended before it could be driven:\n${said.join("\n")}`)));
	});
	const line = net.connect(port, "127.0.0.1");
	const waits = new Map<number, { resolve(value: unknown): void; reject(error: Error): void }>();
	let come = Buffer.alloc(0);
	line.on("data", (data: Buffer) => {
		come = Buffer.concat([come, data]);
		for (let colon = come.indexOf(":"); colon > 0; colon = come.indexOf(":")) {
			const end = colon + 1 + Number(come.subarray(0, colon));
			if (come.length < end) return;
			const message = JSON.parse(come.subarray(colon + 1, end).toString());
			come = come.subarray(end);
			if (!Array.isArray(message)) continue;
			const [, id, error, result] = message;
			if (error) waits.get(id)?.reject(new Error(`${error.error}: ${error.message}`));
			else waits.get(id)?.resolve(result);
			waits.delete(id);
		}
	});
	let sent = 0;
	const call = (name: string, params: object = {}) =>
		new Promise<any>((resolve, reject) => {
			waits.set(++sent, { resolve, reject });
			const text = JSON.stringify([0, sent, name, params]);
			line.write(`${Buffer.byteLength(text)}:${text}`);
		});
	const run = async <T>(script: string, args: unknown[]) => (await call("WebDriver:ExecuteScript", { script: `return (async (...given) => { ${script} })(...arguments)`, args })).value as T;
	await call("WebDriver:NewSession", { capabilities: { alwaysMatch: { timeouts: { script: 30_000 } } } });
	return {
		go: (url) => call("WebDriver:Navigate", { url }),
		page: (script, ...args) => run(script, args),
		async browser(script, ...args) {
			await call("Marionette:SetContext", { value: "chrome" });
			return run<any>(script, args).finally(() => call("Marionette:SetContext", { value: "content" }));
		},
		async click(selector) {
			const { value } = await call("WebDriver:FindElement", { using: "css selector", value: selector });
			await call("WebDriver:ElementClick", { id: Object.values(value)[0] });
		},
		async close() {
			line.destroy();
			if (browser.exitCode !== null) return;
			const ended = once(browser, "exit");
			browser.kill();
			await ended;
		},
	};
}
