// How the hypervisor is told a time: in Jarvis's format (Jarvis's src/time.ts), local to max's zone with the zone
// named, so a time either agent shows reads the same to both, whatever zone the machine is set to.

import assert from "node:assert/strict";
import { test } from "node:test";
import { formatLocal, formatLocalFromISO } from "../src/time.ts";

test("a time is told in max's zone, with its weekday and the zone named, on either side of a clock change", () => {
	const zone = process.env.TZ;
	try {
		for (const machine of ["UTC", "America/New_York"]) {
			process.env.TZ = machine;
			// Jarvis's own example, in summer time.
			assert.equal(formatLocal(new Date("2026-08-16T05:00:00Z")), "Sun, 16 Aug 2026, 07:00 CEST", machine);
			assert.equal(formatLocal(new Date("2026-12-11T14:07:00Z")), "Fri, 11 Dec 2026, 15:07 CET", machine);
			// The night the clocks go back: 00:30 UTC is still summer time, 01:30 UTC is winter time.
			assert.equal(formatLocal(new Date("2026-10-25T00:30:00Z")), "Sun, 25 Oct 2026, 02:30 CEST", machine);
			assert.equal(formatLocal(new Date("2026-10-25T01:30:00Z")), "Sun, 25 Oct 2026, 02:30 CET", machine);
		}
	} finally {
		if (zone === undefined) delete process.env.TZ;
		else process.env.TZ = zone;
	}
	assert.equal(formatLocalFromISO("undefined"), "undefined", "a stamp that is no time shows as it came");
});
