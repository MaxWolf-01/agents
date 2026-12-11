// Loaded before every test file (`--import`, as `npm test` and `make test` run them): the file runs in a home of its own,
// with the hypervisor's store in it. A test, or a program it starts, that falls back on the live store, by
// `~/.local/share/hypervisor` or by an HV_STORE inherited from the hypervisor's own environment, reaches this one.

import { mkdtempSync, realpathSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";

const home = realpathSync(mkdtempSync(path.join(tmpdir(), "hv-test-home-")));
process.env.HOME = home;
process.env.HV_STORE = path.join(home, ".local", "share", "hypervisor");
delete process.env.HV_HOME;
process.on("exit", () => rmSync(home, { recursive: true, force: true }));
