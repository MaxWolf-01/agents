// How the hypervisor is told a time: in Jarvis's format (Jarvis's src/time.ts), local to max's zone with the zone
// named, so a time either agent shows reads the same to both, whatever zone the machine is set to.

import assert from "node:assert/strict";
import { test } from "node:test";
import { formatLocal, formatLocalFromISO, formatSpan } from "../src/time.ts";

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

test("a span is told in max's zone, with no more of its end than differs from its start", () => {
	const span = (first: string, last = first) => formatSpan(new Date(first), new Date(last));
	assert.equal(span("2026-12-28T13:25:10Z"), "12-28 14:25");
	assert.equal(span("2026-12-28T13:25:10Z", "2026-12-28T13:25:50Z"), "12-28 14:25");
	assert.equal(span("2026-08-16T12:25:00Z", "2026-08-16T14:35:00Z"), "08-16 14:25-16:35");
	assert.equal(span("2026-12-25T22:50:00Z", "2026-12-25T23:10:00Z"), "12-25 23:50 - 12-26 00:10", "midnight is his, not UTC's");
	assert.equal(span("2026-12-31T22:50:00Z", "2026-12-31T23:10:00Z"), "2026-12-31 23:50 - 2027-01-01 00:10");
	assert.equal(span("2026-12-28T13:25:00Z", "2027-12-28T13:25:00Z"), "2026-12-28 14:25 - 2027-12-28 14:25");
});
