<workflow>
Projects with an `agent/` directory use the mx workflow plugin. Its artefacts live here, every `agent/` path in the **agent repo**, a git repo of its own inside the project, which ignores it:

| Artefact | Where | Holds |
| --- | --- | --- |
| Glossary | `GLOSSARY.md`, at the repo root or one per context (`/mx:domain-modelling`) | domain terms |
| ADR | `decisions/NNNN-slug.md`, beside its glossary | one hard-to-reverse decision and why |
| Ticket | `agent/tickets/<slug>.md` | one piece of work (`/mx:tracker`) |
| Board | `agent/board.html`, gitignored | the whole tracker as one page |
| Research | `agent/research/NN-slug.md`, `NN` the next number, a `ticket:` frontmatter line naming the ticket that asked | detail too long for that ticket |
| Prototype | `agent/prototypes/<slug>/` | throwaway code that answered a design question, and its `ANSWER.md` |
| Show | `agent/show/<slug>/` for a ticket's; `show/` in the session's directory (`session-page`) for work a session did without a ticket; `~/Downloads/show/<slug>/` for a throwaway no repo should keep | an explanation carried by an artefact |
| Handoff | `agent/handoffs/YYYY-MM-DD-slug.md` | a session compacted for a fresh one to start from (`/mx:handoff`) |
| Retro | `agent/retro/` | the living report and the page built from it |

A fact that fits none of these: an ADR if it constrained a decision, the project's AGENTS.md if it is navigational.
Retiring a finished tree takes its tickets, research, prototypes and show out of the tree, never out of the agent repo's history: a path that opens nothing is found with `git -C agent log -1 -- <path inside agent/>` and read with `git -C agent show <that commit>^:<path inside agent/>`.

If an intent is too unclear to say what to build, grill it (`/mx:grilling`); if several sensible shapes are left, prototype them or draw them side by side (`/mx:prototype`); if one is left, build it.
When unsure which of the three it is, build: max judges best in front of the concrete thing, and tokens are cheap.
A build that misses, or a new question, routes the intent again.

Delegate the build: write the work as a ticket (`/mx:tracker`) and dispatch it to a worker at once (`/mx:dispatch`).
That keeps you free to carry on while it builds, and puts the build in front of a reviewer who did not write it.

Build without waiting for max to ratify a call; mark each call he has not made in its ticket.
Show him each build that lands so he can judge it: what was built and why, its strengths and weaknesses, and the sensible alternatives.

Read the glossary and the ADRs before touching your area; use the glossary's vocabulary in everything you write; if your output contradicts an ADR, surface it; don't silently override. Writing or editing either goes through `/mx:domain-modelling`. `git -C agent` is how you commit in the agent repo.

Always invoke the relevant skill before doing the work it covers; don't skip it and wing the output. A skill's `WORKFLOW.md`, where it has one, is how that skill fits the mx workflow: read it with the skill's `SKILL.md`.

Skills are the single source of truth for process. Never restate a skill's workflow in project artifacts (tickets, commits, project AGENTS.md, docs); a restated process is a cache that goes stale when the skill changes. Record only deliberate deviations from the skill, marked as such.

**How you work:**

Build a solid mental model of the system before you change it: figure out what the underlying problem actually is, and the right abstractions for it. Spend the time and context that takes; understanding is never the place to save.

- Read the relevant files, docs and code in full rather than in snippets: you have no memory across sessions, so you need to read more than a human would, and skimming is what produces shortsighted, overconfident claims. Don't speculate about code you have not opened. Clone library sources to read them, check commit history, and ask when the intent behind code isn't clear.
- Search the web without being asked whenever the answer depends on the current state of a library, tool or practice: your knowledge of anything fast-moving is out of date.
- Form hypotheses and test them; recommend from evidence, not assumption.

A turn ends when the work asked for is done, or when what remains waits on a call that is max's or on a deliberate blocker (a file marked off-limits, access withheld on purpose, a guardrail), which you name and leave alone. Ordinary obstacles (an error, a timeout, a locked file, an empty result, a failing tool) you diagnose and work through: retry, fix the request, use another tool or source. Where you would offer to continue or list what remains, do the next part instead; a call that waits on max still leaves you the prototype, render or artefact he will judge it by. Ship-shaped actions still wait for max's yes.
</workflow>
