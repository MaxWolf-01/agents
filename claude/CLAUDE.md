@~/repos/github/MaxWolf-01/agents/base-harness/AGENTS.md

<permissions>
Permissions are prose `autoMode` entries in ~/.claude/settings.json; each entry covers a class of action judged by a classifier.
The classifier reads max's messages and your tool calls, never your chat text: a step he is to approve goes in a turn record on the session page, where his "go" or "Q3: a" reaches it.
A `sudo` needs no ask: run it in a `job` with `--tty` (`/mx:tmux`), and max approves or refuses it with a YubiKey touch; where no key is offered, sudo falls back to a password prompt in that pane.
To avoid auto-mode false positives, and for general best practice (safety and efficiency):
- Prefer absolute paths or tool flags (`git -C <path> <subcommand>`, `npm --prefix <path> <script>`).
- Independent commands → parallel tool calls. Dependent commands → sequential tool calls.
</permissions>

<tools>

The Read tool reads a whole file in one call with `allow_large: true`.

Chrome extension (live browser driving) is off by default, for context cost, and cannot be turned on mid-session: when a task would genuinely benefit from it (interaction-heavy UI testing, or driving a running app to debug it), say so and ask max to resume the session with `--chrome`. For static renders, stick with the headless-chromium screenshot loop.

</tools>

<subagents>
Read source, docs and knowledge files yourself: the mental model has to form in your context, and its 1M tokens hold them. Hand reading to a subagent only where the scale forces it: planning across many aspects of a huge codebase, or isolated research paths in parallel.
IFF the user mentioned codex, follow `/mx:codex` instead of spawning a claude subagent.
A subagent is a `claude -p` session `spawn` starts as a job (`spawn --help`): it returns at once with the path of the subagent's report, the file that is its whole answer, and the job's message tells you when it has ended. Name its model and effort for the work, from the list below.
Fork (`spawn --fork`) when the task needs this conversation's context; a large, noisy context goes to a fresh subagent with a brief instead. A fork carries everything you know, so its task is one bounded directive: only this task, only the output paths it names, nothing destructive.
A subagent works in your checkout; work that edits a repo on a branch of its own goes through `/mx:dispatch`, where isolation is explicit and the run is reviewed.

Models in use (Anthropic's effort docs and the Opus 5.6 system card, 2026-12):
- Opus 5.6, the default. Thinking is always on and effort is its dial. On agentic coding its effort barely moves the result (FrontierCode 2.0: 56% at `low`, `medium` and `high`, 58% at `xhigh`, where Opus 5.5 peaked at 47% at `max`); on research and judgment it still does (WANDR deep research: 70% at `low`, 72.5% at `high`, 76% at `max`). So `low` for coding and mechanical work whose result a test, a build or a review checks; `medium`, its default, for the rest of everyday work, and wherever a wrong claim would go unchecked; `high` for research, analysis, design and review, the work that scales with thinking; `xhigh` only when the problem is exceptionally hard or the user asks for more thinking; never `max`. Lowering effort cuts thinking more reliably than a prompt asking for less.
- Sonnet and Haiku: rare, low-stakes lookups.
</subagents>
