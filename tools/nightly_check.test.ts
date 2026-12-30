import { expect, test } from "bun:test";
import { alreadyOn, brief, slugOf, verdict } from "./nightly_check.ts";

const FAILED = `ERROR quoted.test - from a test's own output
==== .test.log
ERROR quoted.test - from a test's own output
==== what failed
pytest failed with exit 1, its output from line 1 of .test.log:
ERROR tests/a.py::test_a[x - y] - 1 is not 2
ERROR view.test::rail - gave up waiting
make: *** [Makefile:215: test-full-path] Error 1
`;
const errors = ["ERROR tests/a.py::test_a - 1 is not 2", "ERROR view.test::rail - gave up waiting"];
const ticket = (status: string, failed: string[], slug = slugOf("0123456789")) => ({
  slug, status, text: brief({ commit: "0123456789", before: undefined, host: "h", night: "2026-12-30", log: "l", errors: failed }),
});

test("a failed run names the checks that its last part names, and none that a check's own output does", () => {
  expect(verdict(2, FAILED)).toEqual({ is: "failed", errors: ["ERROR tests/a.py::test_a[x - y] - 1 is not 2", "ERROR view.test::rail - gave up waiting"] });
});

test("a run that failed before any check, or at its limit, is a failure that says so", () => {
  expect(verdict(2, "npm ci\nnpm error network\n")).toEqual({ is: "failed", errors: ["ERROR make test-full-path - exited 2 before a check failed: npm error network"] });
  expect(verdict(124, FAILED)).toMatchObject({ errors: [expect.any(String), expect.any(String), "ERROR make test-full-path - still running at its limit"] });
});

test("a machine out of reach, or one that could make no tree, says nothing of the commit", () => {
  expect(verdict(255, "ssh: connect to host h port 22: No route to host\n")).toEqual({ is: "lost", why: "the line dropped: ssh: connect to host h port 22: No route to host" });
  expect(verdict(75, "another run is under way there\n")).toMatchObject({ is: "lost" });
});

test("a failure goes to the unfinished ticket that names all its checks, whatever reason they gave then", () => {
  const again = ["ERROR view.test::rail - another reason"];
  expect(alreadyOn([ticket("claimed", errors)], again)).toBe(slugOf("0123456789"));
  expect(alreadyOn([ticket("done", errors)], again)).toBeUndefined();
  expect(alreadyOn([ticket("open", errors, "another-ticket")], again)).toBeUndefined();
  expect(alreadyOn([ticket("open", errors)], [...again, "ERROR new.test - red"])).toBeUndefined();
});
