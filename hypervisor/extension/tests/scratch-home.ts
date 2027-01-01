// Loaded before every test file (`--import`, as `npm test` and `make test` run them): the file runs in a home of its own,
// with the hypervisor's store in it. A test, or a program it starts, that falls back on the live store, by
// `~/.local/share/hypervisor` or by an HV_STORE inherited from the hypervisor's own environment, reaches this one.

import { execFileSync } from "node:child_process";
import { mkdtempSync, realpathSync, rmSync } from "node:fs";
import { registerHooks } from "node:module";
import { tmpdir } from "node:os";
import path from "node:path";

// mx's pi adapter lies outside this package. pi resolves its own packages for an extension wherever the file lies; node does not.
registerHooks({ resolve: (specifier, context, next) => next(specifier, specifier.startsWith("@earendil-works/") ? { ...context, parentURL: import.meta.url } : context) });

// What uv has already fetched stays in reach of the scripts a test starts, which run without the network.
for (const [variable, what] of [["UV_CACHE_DIR", "cache"], ["UV_PYTHON_INSTALL_DIR", "python"]]) process.env[variable] ??= execFileSync("uv", [what, "dir"], { encoding: "utf8" }).trim();
const home = realpathSync(mkdtempSync(path.join(tmpdir(), "hv-test-home-")));
process.env.HOME = home;
process.env.HV_STORE = path.join(home, ".local", "share", "hypervisor");
delete process.env.HV_HOME;
// Which account and base harness the tests' work is placed from.
for (const name of ["CLAUDE_CONFIG_DIR", "CLAUDE_ACCOUNT", "CLAUDE_CODE_OAUTH_TOKEN", "DISPATCH_ACCOUNT", "ANTIGRAVITY_CONVERSATION_ID"]) delete process.env[name];
for (const name of ["XDG_STATE_HOME", "XDG_CONFIG_HOME", "LEAD_DIR"]) delete process.env[name];
process.on("exit", () => rmSync(home, { recursive: true, force: true }));
