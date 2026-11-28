// A `node --test` reporter for an agent reading the output: each failing test's error in full, then
// a line naming it, `ERROR <file>:<line> <test> - <reason>`, and the run's counts last. A test that
// fails only because a subtest did gets no line of its own, and is not counted among the failures.
import { relative } from "node:path";
import { inspect } from "node:util";

const flat = (text) => String(text).replace(/\s+/g, " ").trim();

export default async function* agentReporter(source) {
  let failed = 0;
  for await (const { type, data } of source) {
    if (type === "test:fail" && data.details.type !== "suite" && data.details.error.failureType !== "subtestsFailed") {
      const error = data.details.error.cause ?? data.details.error;
      failed++;
      yield `${inspect(error)}\nERROR ${relative(process.cwd(), data.file)}:${data.line} ${data.name} - ${flat(error.message ?? error)}\n`;
    }
    if (type === "test:summary" && data.file === undefined) {
      const { passed, skipped, todo, cancelled } = data.counts;
      const others = Object.entries({ skipped, todo, cancelled }).filter(([, n]) => n).map(([k, n]) => `, ${n} ${k}`).join("");
      yield `${failed} failed, ${passed} passed${others} in ${(data.duration_ms / 1000).toFixed(1)}s\n`;
    }
  }
}
