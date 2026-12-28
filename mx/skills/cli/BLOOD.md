# Blood CLIs: the same library, compiled

`mx/cli/blood/tool` in the [agents repo](https://github.com/MaxWolf-01/agents) is `cli.ts` in [Blood](https://github.com/anomalyco/blood): the same flags, help, errors, tables, exit statuses and zsh completion, in a program that starts in under a millisecond.
`mx/cli/blood.full.ts` holds the two to the same behaviour, so a change to one is a change to both.

A struct is a command: each field is a flag, its doc comment the help, its type what it takes.
An enum of such structs is a program with subcommands.

```blood
namespace tickets

@derive(tool.Value)
pub enum Size { S, M }

/// List the tickets.
///
/// The first sentence is what `tickets --help` shows beside the command.
@derive(tool.Args)
@tool.Args(examples: "tickets list --size S --blocked-by map-columns", schema: "[{\"slug\": \"str\", \"size\": \"S|M\"}]")
pub struct List {
    /// the directory they are in.
    @tool.Args(pos: true)
    dir: str = "tickets"               // [DIR]
    /// only this size.
    size: Option<Size>                 // --size {S,M}
    /// only what this ticket blocks.
    blocked_by: Vec<str>               // --blocked-by STR, repeatable
    /// how many at most.
    @tool.Args(short: "n")
    limit: u64 = 20                    // -n, --limit INT
    /// print JSON.
    json: bool                         // --json, --no-json
}

/// Operations on ticket files.
@derive(tool.Args)
pub enum Tickets { List(List) }

pub fn main() -> u8 needs { std.sys.Env, std.sys.Stdio, std.sys.Tty } fails { std.sys.IoError } {
    tool.main<Tickets>("tickets") { args, io =>
        match args {
            .List(a) => io.print(io.table(["slug", "size"], [["map-columns", "S"]], { cell, _ => if cell == "S" { "32" } else { "" } }))?,
        }
        0
    }?
}
```

- A field with no default is required, except a `bool`, an `Option` and a `Vec`; a positional `Vec` takes every positional left.
- A default that is no literal is written as it would be typed: `@tool.Args(default: "S")`.
- `@tool.Value(word: "1")` on a variant is how it is typed, where that is not its name.
- A type of your own implements `tool.Value`, and fails with `tool.Unread { expected: "expected a port" }`.
- A program with one command derives `tool.Args` on its struct and passes that to `tool.main`; the variant marked `@tool.Args(own: true)` runs when no subcommand is named.
- The closure's value is the exit status.
- `io.table` returns the text, where `cli.ts` prints it; a cell's colour is an ANSI code, `"32"` for green.

## What differs from `cli.ts`

- Commands nest to any depth.
- `i64` and `u64` hold 64 bits and refuse what does not fit; `u64` refuses a negative number.
- A missing help line, two fields on one `short` letter, and a `json` field without a `schema` do not compile.

## The compiler

Blood is in pre-alpha, and a release can compile a program into one that gives a wrong result without an error.
`mx/cli/blood/compiler.nix` pins the release the comparison passed on, and a tool is built with that one.

Three shapes give wrong results on 0.0.25 though `blood check` accepts them, so write each another way:

- an argument read beside one that changes it in the same call: `length(v, add(mut v))` ([#917](https://github.com/anomalyco/blood/issues/917));
- `?` on a `Result` inside `try`, in a function that returns a `Result` ([#5452](https://github.com/anomalyco/blood/issues/5452));
- `v[i]` beside an operand that can fail: `v[i] + f()?` ([#3996](https://github.com/anomalyco/blood/issues/3996)).

`blood guide` is the language's manual.

## Setting up another repo

With Nix, the agents repo is an input at a commit, and the build copies the library in as a member of the workspace:

```nix
# { stdenvNoCC, callPackage, agents }:  agents is the repo's source; workspace.blood says Workspace { members: ["tickets", "tool"] }
nativeBuildInputs = [ (callPackage "${agents}/mx/cli/blood/compiler.nix" { }) ];
buildPhase = ''
  export HOME=$TMPDIR
  cp -r ${agents}/mx/cli/blood/tool .
  blood check
  blood build tickets.main -o tickets.out
'';
```

Outside Nix, `package.blood` names the commit, and `blood pkg lock` fetches it:

```blood
Package {
    name: "tickets"
    entry: "tickets.main"
    deps: [Dep {
        name: "tool"
        source: .Git { url: "https://github.com/MaxWolf-01/agents.git", rev: "<commit>", path: "mx/cli/blood/tool" }
        caps: [.Env, .Stdio, .Tty]
    }]
}
```
