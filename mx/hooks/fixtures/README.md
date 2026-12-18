`agy-transcript.jsonl` and `agy-compacted.jsonl` are the transcripts agy 1.5.29 wrote of two interactive conversations, whole lines in order, with the directory they ran in renamed to `/tmp/agy` and the compaction's summary cut.
The first edits a file, has a shell call refused at its permission prompt, and is woken by a background command; a hook sends its first turn back once and shows the user a message as each turn ends.
The second queues a message mid-turn, runs a skill, and is compacted.
