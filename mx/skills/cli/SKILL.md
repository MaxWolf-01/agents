---
name: cli
description: "Command lines that people, agents and programs drive: `--help` as the documentation, output styled for a person and plain or JSON for a program. Use when writing or editing a script or tool that takes command-line arguments, in any language, adding or removing a flag included."
---

# Command lines

A CLI is a small program that does one thing and composes with others through text, so it serves people and programs (LLMs, scripts, pipelines) alike.

A new command-line tool is written in one of two languages, each with a CLI library of our own, and the two libraries behave alike:

- **Blood, where no agent's work waits on the tool**: [BLOOD.md](BLOOD.md).
  A wrong answer or a broken build of it stops the user at most, as with a recorder of the machine's load.
- **TypeScript on bun, for the rest**: [TYPESCRIPT.md](TYPESCRIPT.md).
  That is everything under `mx/`, and whatever a hook, a skill or a dispatched run calls.

Python, for a script that is Python already or sits in a Python project: [PYTHON.md](PYTHON.md).

## `--help` is the documentation

Every CLI carries a program description with concrete example invocations and a help string on every argument, so nobody running `--help` needs to read the source.

### Scope: the CLI, not the workflow

`--help` describes the tool: what each flag accepts, what it rejects, what the tool does with it. Process (who runs it, in what order, what to do with the output) belongs to the skill or doc that owns the policy; a copy in a help string is the one nobody updates when the policy changes.

```text
BAD:  --notes FILE  JSON notes file. Schema: {...}. Pick each id once, leave a gap when a note is dropped, never renumber.
GOOD: --notes FILE  JSON notes file. Schema: {...}. Ids must be unique.
```

The test: would the sentence still hold for a caller using this tool in a different workflow? If not, it belongs in that workflow's document.

## Output

A CLI emits JSON and leaves other formats to the consumer's `jq` (`@csv`, `@tsv`), rather than building in converters. Its consumers are callers the repo cannot see, so an output flag stays whether or not anything in the tree passes it today.

### Each answer leads to the next

An answer holds what its reader needs to go on, and says how to get the rest: HATEOAS, REST's rule that a response carries the links to what can be done next, held for a command line.

- **What decides the reader's next step is in the answer**: what is still to come, what was left out and how much of it, what was not done and why.
- **The rest is one command away, and the answer names it**, filled in for this case: `job log build`, where "see the log" leaves the reader to find out how.
- **It speaks of the caller's things**, a job, a ticket, a session, so that nobody has to know which file, process or host lies behind them to act on them.

The test: would the reader do something else for knowing this fact? If not, it stays behind the command that shows it.

```text
BAD:  Job build is still running, 50 min after it started.
GOOD: Job build is still running, 50 min after it started. `job log build` shows its output. The next reminder comes 4 h after it started, at 22:05.
```

### Default output: for a person

A command's default output is styled for a person at a terminal: one accent colour plus dim secondary text, status words in a small fixed palette, columns aligned to the terminal's width, a summary line, and errors that name the fix. It turns plain when stdout is not a terminal, under `--plain`, and when `NO_COLOR` is set.

### `--plain`: terse, undecorated text

Compact text (TSV, plain prose) with no progress bars, unicode boxes, color codes or other decoration, for a consumer that wants readable text without the chrome. `--plain` covers every output path: tables, progress indicators, summaries.

### `--json`: structured data

A command that lists, queries or returns structured data gets a `--json` flag. Under `--json`, stdout carries valid JSON; errors and warnings still go to stderr.

### JSON schemas in `--help`

A command with `--json` documents the JSON's schema in its program description, so a consumer knows the shape without trial and error:

```text
List available resources.

JSON schema (--json):

    [{"id": "str", "name": "str", "status": "available|reserved", "region": "str"}]

Examples:

    tool list --json | jq '.[] | select(.status == "available")'
    tool list --plain --region us-east
```
