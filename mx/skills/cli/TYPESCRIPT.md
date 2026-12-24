# TypeScript CLIs: our own library on bun

`@maxwolf-01/agents/cli` is one file, `mx/cli/cli.ts` in the [agents repo](https://github.com/MaxWolf-01/agents), whose root is the package.
A command's arguments are one object of fields, and everything else comes from it: the handler's typed argument, each flag's name, `--help`, `--plain` and `--zsh-completion`.

```ts
#!/usr/bin/env bun
import { choice, cli, command, flag, int, list, optional, pos, short, str } from "@maxwolf-01/agents/cli";

await cli({
  name: "tickets",
  help: "Operations on ticket files.",
  commands: {
    list: command({
      help: "List the tickets.\n\nThe first sentence is what `tickets --help` shows beside the command.",
      examples: `
        tickets list --size S --blocked-by map-columns
        tickets list --json | jq '.[].slug'`,
      schema: `[{"slug": "str", "size": "S|M"}]`,
      args: {
        dir: pos(str("the directory they are in.", "tickets")), // [DIR]
        size: optional(choice(["S", "M"], "only this size.")), // --size {S,M}
        blockedBy: list(str("only what this ticket blocks.")), // --blocked-by STR, repeatable
        limit: short("n", int("how many at most.", 20)), // -n, --limit INT
        json: flag("print JSON."), // --json, --no-json
      },
      run: (args, io) => {
        const tickets = find(args);
        if (args.json) return io.print(JSON.stringify(tickets));
        io.table(["slug", "size"], tickets.map((t) => [t.slug, t.size]));
      },
    }),
  },
});
```

- A field with no default is required; `optional(…)` makes it `undefined` when left out, and `rest(…)` takes every positional left.
- A program with one command puts `args` and `run` beside `name`, with no `commands`.
- The handler returns the exit status, 0 when it returns nothing; a command line that cannot be read exits 2.
- `io` writes to stdout alone, so a handler's own error goes through `console.error`.
- Print through `io`: `io.table` is aligned for a person and TSV when plain, and `io.paint` colours nothing when plain.
- A type of your own is `custom("PORT", (raw) => …)`, whose thrown message says what was expected.

## What differs from other parsers

- A list takes one value per flag: `--blocked-by a --blocked-by b`.
- A value that starts with `-` and is no number is attached: `--title=--json`, `--title=-n`.
- A flag given twice is refused, unless it is a list.
- Commands are one level deep.
- Two fields given the same `short` letter are not refused; the later one answers to it.
- A command with a `json` field and no `schema` is a type error only when written through `command(…)` or `cli(…)`; a helper typed `Command<any>` escapes it.

## In the mx plugin

A script under `mx/` imports the library by relative path (`../cli/cli.ts`) and needs no install: an installed plugin is a copy of `mx/` alone.

## Setting up another repo

Pin the agents repo by full commit, and commit `package.json` and `bun.lock`:

```json
{
  "private": true,
  "dependencies": { "@maxwolf-01/agents": "github:MaxWolf-01/agents#<commit>" },
  "devDependencies": { "@types/bun": "<version>", "bun": "<version>", "typescript": "<version>" }
}
```

The three versions are those of the agents repo's own `package.json` at that commit, which the checker below is tested with.

`bun install` runs once per checkout, before the first script, so it belongs in the repo's setup target.
On a host with no bun, `npm install` brings bun as the devDependency above, at `node_modules/.bin/bun`, and `package-lock.json` is the lockfile.

**A script has no way around the install.**
With a `bun.lock` and nothing installed it fails and names `bun install`, unless bun's cache on that machine already holds the commit.
With no `bun.lock` and no `node_modules` it does run, and downloads the whole agents repo again on every run.
With no `package.json` above it, bun runs whatever npm publishes under the imported name.
A script that has to run where nobody installs therefore imports nothing outside its own repo.

## Type-checking scripts with no extension

`tsc` skips a file named `bin/tickets`, in silence.
The agents repo's checker reads it, along with the project's `.ts` files, and errors come back at the script's own line:

```json
{ "extends": "@maxwolf-01/agents/tsconfig.json", "include": ["bin"] }
```

```sh
bun node_modules/@maxwolf-01/agents/tools/typecheck_scripts   # in make check
```
