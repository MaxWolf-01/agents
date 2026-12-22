# Resources

Third-party texts the workflow draws on, each copied from its source, whose authors keep their rights in it.
What mx took from whom is in [its README](../mx/README.md#where-mx-took-its-ideas-from).

## Reading list, December 2026

Everything read for a rethink of how mx's agents work and coordinate.

### Kept here

- [How the Claude Code team thinks about verification](anthropic-how-the-claude-code-team-thinks-about-verification.md) (Addy Osmani, Anthropic, 2026-11-16): run the change end to end first, and keep a check where the change cannot edit it.
- [Evidence from scaling agents at Anthropic](anthropic-evidence-from-scaling-agents.md) (Zhengdong Wang and others, Anthropic, 2026-12-15): how much faster a larger team of agents finishes, over 14 tasks, and what slows one down.
- [Towards self-driving codebases](cursor-towards-self-driving-codebases.md) (Wilson Lin, Cursor, 2026-02-05): which ways of organising thousands of agents on one repo failed, and which held.
- [How Anthropic runs large-scale code migrations with Claude Code](anthropic-large-scale-code-migrations.md) (Anthropic, 2026-07-16): six steps for porting a codebase, fixing the loop that wrote the code rather than the code.
- [Lessons from building Claude Code: How we use skills](anthropic-how-we-use-skills.md) (Thariq Shihipar, Anthropic, 2026-06-03): the kinds of skill Anthropic uses, and how to write one.
- [Finding bugs with Claude and property-based testing](anthropic-property-based-testing.md) (Muhammad Maaz and others, Anthropic, 2026-01-14): an agent infers properties of code and tests them; its code is [agentic-pbt](https://github.com/mmaaz-git/agentic-pbt).
- [Engineering for Breathing Room, RFC 0020](earendil-rfc-0020-engineering-for-breathing-room.md) (Earendil, 2026-04-14) and [its slides](earendil-rfc-0020-slides.md) (Armin Ronacher), which add code examples: ten principles for systems that fail controllably.

### Linked only

- [Finding faster quantum algorithms with agents and formal verification](https://deepmind.google/blog/finding-faster-quantum-algorithms-with-agents-and-formal-verification/) (Google DeepMind, 2026-11-23): independent agent teams share only results a proof checker has accepted.
- [deslop-please](https://github.com/deterministic-machines/deslop-please): a linter for sloppy code, after Ousterhout's *A Philosophy of Software Design*.
- [Pace layers](https://en.wikipedia.org/wiki/Pace_layers): Stewart Brand's account of systems whose layers change at different rates.

### Posts

Read as screenshots, so they carry no links; quotation marks hold the author's words.

- yenwod, 2026-11-21: "It still puzzles me that telling LLMs to do this improves their code quality so much", on a post by Jussi that calls "functional core, imperative shell" and "push I/O to the edges" "obviously true incontrovertible maxims about good software design".
- Doug Colkitt, in the same thread: "Agents are very very good at hill climbing to their next immediate objective … and pretty bad at maintaining an awareness of coherent larger scale structure."
- Yaron Minsky, 2026-11-17: "it's pretty broadly agreed that agents aren't great at software design. But they're still good at getting tasks done. So, maybe software design doesn't matter?"
- kepano, 2026-11-24: "It's almost impossible to make auteur software if your process is driven by metrics … metrics will always drive you towards an optimal middle, rather than the edges."
- Victor Taelin, 2026-10-05, on OptChat: sub-agents inherit one shared, summarised history, so a spawned agent "doesn't need to read anything again".
- Archie Sengupta, 2026-11-23: research by wide web search, four sub-agents debating, and a small experiment for every hypothesis.
- Matt Pocock, 2026-11-21 and 22, on rating an agent's sentences one at a time: "single is FAR better than multi … reading 3 options and choosing the best is far harder for your brain than just giving fast vibes-based feedback".
- Matt Pocock, 2026-11-21: "Good ADRs are good, actually", with an ADR titled as its decision, "A Thumbnail Diagram is not a Diagram".
- Steve Ruiz, 2026-11-21: "Look at the last week of bugfixes. If we were to start this project over from scratch, what architecture decisions or feature adjustments would totally obviate those problems?"
- Eero Alvar: the release of LearnHarness 0.7.0.
