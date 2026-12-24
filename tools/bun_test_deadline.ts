// bun 1.4.5 ignores a `timeout` under bunfig.toml's [test], so the deadline is set from a preload.
import { setDefaultTimeout } from "bun:test";

// Ends a wait that never ends; no test here is held to a speed.
setDefaultTimeout(120_000);
