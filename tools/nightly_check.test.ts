import { expect, test } from "bun:test";
import { brief, slugOf, sorted, verdict } from "./nightly_check.ts";

const A = "ERROR tests/a.py::test_a - 1 is not 2";
const RAIL = "ERROR view.test::rail - gave up waiting";
const FAILED = `ERROR quoted.test - from a test's own output
==== .test.log
ERROR quoted.test - from a test's own output
==== what failed
pytest failed with exit 1, its output from line 1 of .test.log:
${A}
${RAIL}
make: *** [Makefile:215: test-full-path] Error 1
`;
const TICKET = slugOf("0123456789");
const ticket = (failed: string[], status = "open", slug = TICKET) => ({ slug, status, text: brief({ commit: "0123456789", host: "h", date: "2026-12-30", log: "l", errors: failed }) });
const errorsOf = (status: number, output: string) => (verdict(status, output) as { errors: string[] }).errors;

test("a failed run names the checks that its last part names, and none that a check's own output does", () => {
  expect(verdict(2, FAILED)).toEqual({ is: "failed", ran: true, errors: [A, RAIL] });
});

test("a run that failed before any check is a failure of a commit no check has judged", () => {
  expect(verdict(2, "npm ci\nnpm error network\n")).toEqual({ is: "failed", ran: false, errors: ["ERROR make test-full-path, before any check - exited 2: npm error network"] });
});

test.each([124, 137])("a run ended at its limit, by exit %i, says so beside what had failed, and is lost where no check had started", (status) => {
  expect(errorsOf(status, FAILED)).toEqual([A, RAIL, expect.stringContaining("at its limit")]);
  expect(verdict(status, "room: make test-full-path waits for room\n")).toMatchObject({ is: "lost" });
});

test("a machine out of reach may answer the next night, and one that refuses the login or can make no tree is broken", () => {
  expect(verdict(255, "ssh: connect to host h port 22: No route to host\n")).toEqual({ is: "lost", why: "ssh: connect to host h port 22: No route to host" });
  expect(verdict(76, "another run is under way there\n")).toMatchObject({ is: "lost" });
  expect(verdict(255, "agent@h: Permission denied (publickey).\n")).toMatchObject({ is: "broken" });
  expect(verdict(75, "fatal: No space left on device\n")).toMatchObject({ is: "broken" });
});

test("a failure is on the unfinished ticket that names its check, whatever reason it gave then, and only the others need a new one", () => {
  const again = "ERROR view.test::rail - another reason";
  const other = "ERROR new.test - red";
  expect(sorted([ticket([A, RAIL], "claimed")], [again, other])).toEqual({ known: [TICKET], fresh: [other] });
  expect(sorted([ticket([RAIL], "done"), ticket([RAIL], "open", "another-ticket")], [again])).toEqual({ known: [], fresh: [again] });
});

test("two failures that name no check are one only where they say the same", () => {
  const [stage, limit] = ["ERROR bun - exited 1 without naming a failing test", errorsOf(124, FAILED).at(-1)!];
  const early = errorsOf(2, "npm error network\n");
  expect(sorted([ticket([stage, ...early])], [stage, "ERROR bun - exited 139 without naming a failing test", limit]).fresh).toEqual(["ERROR bun - exited 139 without naming a failing test", limit]);
});
