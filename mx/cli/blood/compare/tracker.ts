// The programs of main.blood and tracker.blood, on `cli.ts`.
import { choice, cli, command, flag, int, list, optional, pos, rest, short, str, type App, type Io } from "../../cli.ts";

/** A command's arguments as Blood's `std.json` prints the struct that holds them. */
const print = (args: Record<string, unknown>, io: Io) =>
  io.print(JSON.stringify(Object.fromEntries(Object.entries(args).map(([key, value]) => [
    key.replace(/[A-Z]/g, (upper) => `_${upper.toLowerCase()}`),
    key === "priority" ? `P${value}` : (value ?? null),
  ]))));

export const tracker: App = {
  name: "tracker",
  help: "Every operation on ticket files.",
  examples: "tracker check a.md",
  schema: `{"paths": ["str"]}`,
  commands: {
    new: command({
      help: "File a ticket.\n\nIt is committed.",
      examples: "tracker new map-columns --priority 2   # the usual",
      schema: `{"slug": "str"}`,
      args: {
        slug: pos(str("the ticket's id.")),
        after: pos(str("the ticket it follows.", "none")),
        priority: choice([1, 2, 3], "how soon it matters."),
        size: choice(["S", "M"], "the user's time on it.", "M"),
        blockedBy: list(str("the tickets to do first.")),
        needsUser: short("n", flag("the user is in the loop.")),
        merge: flag("merge it.", true),
        weeks: short("w", int("how long it may wait.", 4)),
        width: optional(int("the column width,\nin characters.")),
        json: short("j", flag("print it as JSON.")),
      },
      run: print,
    }),
    check: command({ help: "Check ticket files, and exit with their number.", args: { paths: rest(str("the files.")) }, run: (args, io) => (print(args, io), args.paths.length) }),
  },
};

export const hosts = (rows: string[][]): App<any> => ({
  name: "hosts",
  help: "Every machine you work on, what runs there and how full it is, e.g. the laptop and the two servers in the flat. The rest of this paragraph is long enough to be wrapped once or twice.\n\n  hosts pc   kept as written",
  args: { target: pos(optional(str("a host."))), watch: short("w", flag("redraw it.")) },
  run: print,
  commands: {
    place: command({
      help: "Where a spawn may start: best first. More of it.",
      args: {
        account: pos(choice(["personal", "work"], "the account.")),
        needsACapabilityWithALongName: list(str("a capability [gpu], said at such length that its line has to be wrapped to fit beside the flag's own name.")),
        size: choice(["S", "M"], "its size.", "S"),
      },
      run: print,
    }),
    list: command({ help: "List hosts.", run: (_, io) => io.table(["host", "state"], rows, (cell) => (cell === "up" ? "green" : [])) }),
  },
});

if (import.meta.main) await cli(tracker);
