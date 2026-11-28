// A `node --test` reporter for an agent reading the output: what the test files print, each failure's
// error in full, then a line naming it, `ERROR <file>:<line> <test> - <reason>`, and the run's counts
// last. A test that fails only because a subtest did, or that its parent cancelled, gets no line of its
// own and is not counted: the failure that caused it has the line. A file that dies before its tests
// run fails as one test whose error says only "test failed"; its reason is the last error the file
// printed to stderr.
import { relative } from "node:path";
import { inspect } from "node:util";

const flat = (text) => String(text).replace(/\s+/g, " ").trim();
const SECONDARY = new Set(["subtestsFailed", "cancelledByParent"]);

export default async function* agentReporter(source) {
  let failed = 0;
  const lastError = new Map();
  for await (const { type, data } of source) {
    if (type === "test:stdout" || type === "test:stderr") {
      yield data.message;
      const error = data.message.match(/^\s*(\w*Error\b.*)/m);
      if (type === "test:stderr" && error) lastError.set(relative(process.cwd(), data.file), error[1]);
    }
    if (type === "test:fail" && !SECONDARY.has(data.details.error.failureType)) {
      const file = relative(process.cwd(), data.file);
      const error = data.details.error.cause ?? data.details.error;
      failed++;
      yield `${inspect(error)}\nERROR ${file}:${data.line} ${data.name} - ${flat(error.message ?? lastError.get(file) ?? error)}\n`;
    }
    if (type === "test:summary" && data.file === undefined) {
      const { passed, skipped, todo } = data.counts;
      const others = Object.entries({ skipped, todo }).filter(([, n]) => n).map(([k, n]) => `, ${n} ${k}`).join("");
      yield `${failed} failed, ${passed} passed${others} in ${(data.duration_ms / 1000).toFixed(1)}s\n`;
    }
  }
}
