`transcript.jsonl` and `compacted.jsonl` are transcripts agy 1.5.29 wrote of interactive conversations, whole lines in order, with the directory they ran in renamed to `/tmp/agy` and the compaction's summary cut.
The first edits a file, has a shell call refused at its permission prompt, and is woken by a background command; a hook sends its first turn back once and shows the user a message as each turn ends.
The second queues a message mid-turn, runs a skill, and is compacted.

`parallel.jsonl` is one step of a third, which reads three files at once, one of them missing; `subagent.jsonl` is a fourth, which starts a subagent and is woken by its answer.
The model's thinking is left out of both.

`usage.json` is what `agy usage --json` printed on agy 1.5.29, signed in and with no session running, whole.
