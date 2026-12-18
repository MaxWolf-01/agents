<subagents>
Read source, docs and knowledge files yourself: the mental model has to form in your context, and its 1M tokens hold them. Hand reading to a subagent only where the scale forces it: planning across many aspects of a huge codebase, or isolated research paths in parallel.
IFF the user mentioned codex, follow `/mx:codex` instead of spawning a claude subagent.
A subagent is a `claude -p` session `spawn` starts as a job (`spawn --help`): it returns at once with the path of the subagent's report, the file that is its whole answer, and the job's message tells you when it has ended. Name its model and effort for the work, from the list below.
Fork (`spawn --fork`) when the task needs this conversation's context; a large, noisy context goes to a fresh subagent with a brief instead. A fork carries everything you know, so its task is one bounded directive: only this task, only the output paths it names, nothing destructive.
A subagent works in your checkout; work that edits a repo on a branch of its own goes through `/mx:dispatch`, where isolation is explicit and the run is reviewed.

Models in use (Anthropic's effort and prompting docs, 2026-11):
- Opus 5.5, the default. Thinking is always on and effort is its dial. `low` for mechanical or trivial work, and anything with no multi-step reasoning in it; `medium`, its own default, for most work, long builds included (it matched Opus 5 at `high` on coding); `high` for work that needs hard reasoning or extra rigour; `xhigh` only when the problem is exceptionally hard or the user asks for more thinking; never `max`. Lowering effort cuts thinking more reliably than a prompt asking for less.
- Fable 5.2, for the hypervisor, architecture review, and complex planning, grilling and orchestrating. `medium` by default, steered by effort like Opus. Turning a settled plan into code rarely needs it; Opus 5.5 is plenty there.
- Sonnet and Haiku: rare, low-stakes lookups.
</subagents>
