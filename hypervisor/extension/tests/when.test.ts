// How the hypervisor is told a time: in the zone of the machine it runs on, which max lives in, with the weekday and
// the offset, so it can set what it was told against his calendar.

import assert from "node:assert/strict";
import { test } from "node:test";
import { stamp } from "../src/when.ts";

test("a time is told locally, with its weekday and UTC offset", () => {
	const at = Date.parse("2026-12-11T14:07:00Z");
	for (const [zone, told] of [
		["Europe/Vienna", "Fri 2026-12-11 15:07 +01:00"],
		["Asia/Kathmandu", "Fri 2026-12-11 19:52 +05:45"],
		["America/St_Johns", "Fri 2026-12-11 10:37 -03:30"],
		["Pacific/Kiritimati", "Sat 2026-12-12 04:07 +14:00"],
	]) {
		process.env.TZ = zone;
		assert.equal(stamp(at), told, zone);
	}
	assert.equal(stamp(Date.parse("undefined")), "an unknown time");
});
