---
name: cli
description: "Command lines that agents and programs drive, in any language: `--help` as the documentation, output a program parses (`--plain`, `--json`, its schema in `--help`), and a page per language (Python: tyro, PEP 723 scripts for `uv run`). Use when writing or editing any script or tool that takes command-line arguments, adding or removing a flag included, or making a Python script runnable with `uv run`."
---

# Command lines

A CLI serves humans and programs (LLMs, scripts, pipelines) alike. What follows holds in every language; how a language meets it is on its page:

- Python, with tyro and PEP 723 scripts for `uv run`: [PYTHON.md](PYTHON.md).

A language with no page here takes the rules below as they stand.

## `--help` is the documentation

Every CLI carries a program description with concrete example invocations and a help string on every argument, so nobody running `--help` needs to read the source.

### Scope: the CLI, not the workflow

`--help` describes the tool: what each flag accepts, what it rejects, what the tool does with it. Process (who runs it, in what order, what to do with the output) belongs to the skill or doc that owns the policy; a copy in a help string is the one nobody updates when the policy changes.

```text
BAD:  --notes FILE  JSON notes file. Schema: {...}. Pick each id once, leave a gap when a note is dropped, never renumber.
GOOD: --notes FILE  JSON notes file. Schema: {...}. Ids must be unique.
```

The second half of BAD is a process rule owned by the workflow doc; GOOD keeps what the flag accepts and the constraint the loader enforces. The test: would the sentence still hold for a caller using this tool in a different workflow? If not, it belongs in that workflow's document. Nobody must read the *source* to drive the tool; `--help` need not carry the process around it.

## Machine-consumable output

A CLI emits JSON and leaves other formats to the consumer's `jq` (`@csv`, `@tsv`), rather than building in converters. Its consumers are callers the repo cannot see, so an output flag stays whether or not anything in the tree passes it today.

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
