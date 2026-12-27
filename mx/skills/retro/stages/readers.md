## Readers

A reader is a model run of its own that reads what you hand it, so your own context stays free.
Start each with one shell call, its task on one line in single quotes:

    spawn <reader> '<task>' --kind understand --model {{model}} --effort <effort> --short-cache

`<reader>` is a name of letters, digits and dashes, unique in this stage.
The task names the prompt the reader follows, by this prompt's path, `{{run}}/prompts/{{stage}}.md`, and its section, then the files the reader reads and the file it writes.
Readers that need nothing from each other start one after another without a wait between them, and run at once.
Wait on each with `job wait <reader> --deadline 100`, called again until it has ended; it exits 0 once the reader ended and wrote its report.
Each of these is a whole shell call: one with anything chained, piped or appended is refused.

A reader hands back through its report, whose path `spawn` printed: the file it wrote, and what it could not read or settle.
It may read, write and run what you may, but start no reader of its own.
`--short-cache` makes a reader cheaper; leave it off only where this prompt says so.
