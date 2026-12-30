---
name: writing-for-agents
description: "Writing documents for agents. Use when creating or editing any document agents consume: skills, AGENTS.md/CLAUDE.md, tickets, ADRs, reusable prompts, or docs agents build from, including README.md"
---

When the document is a skill, also read [`SKILL-MECHANICS.md`](SKILL-MECHANICS.md) for frontmatter, invocation choice and router skills.

## Context pointers

A **context pointer** is a reference in the agent's context that names material outside it and encodes the condition for reaching it: a skill's description, or a line in `AGENTS.md` naming a doc. The pointer's _wording_, not its target, decides when the agent reaches the material, and how reliably. A must-have target behind a weakly worded pointer is a variance bug: sharpen the wording first, and inline the material only if that fails.

An always-loaded pointer is pruned harder than the body:

- **Front-load the leading word**: the pointer is where it triggers.
- **One trigger per branch**, a **branch** being a distinct case the document handles. Synonyms that rename one branch collapse into one trigger.
- **Cut identity the body already carries.**

## The two loads

Every document and pointer you add spends one of two budgets:

- **Context load**: the tokens and attention always-loaded material (an `AGENTS.md` line, a skill description) costs the agent on every turn, whether or not it fires.
- **Cognitive load**: what the human must hold, which documents exist and when to reach for each. It is the price of human agency: spend it where human judgement matters and remove it where it does not.

Material behind a pointer costs context load only for the pointer's line; material with no pointer at all rides entirely on cognitive load.

## Information hierarchy

A document mixes **steps**, the ordered actions the agent performs, and **reference**, the definitions, rules and facts it consults on demand.
Where each piece sits is the core decision, on a ladder ranked by how immediately the agent needs it:

1. **In-file step**: what the agent does, in order; the primary tier.
2. **In-file reference**: consulted on demand. A flat peer-set (every rule of a review on one rung) is a fine arrangement, not a smell.
3. **Disclosed reference**: in a separate file behind a context pointer, loaded only when the pointer fires.

**Progressive disclosure** moves material down the ladder, behind a pointer.
Branching is the cleanest test: inline what every branch needs, and disclose what only some branches reach, since reference that should be disclosed buries the steps and makes attending to them a coin-flip.
Push too much down and you hide material the agent needs.

**Co-location** decides what sits beside a piece: keep a concept's definition, rules and caveats under one heading, so reading one part brings its neighbours.

**Sprawl** is a document too long even when every line is live and unique: disclose reference behind pointers, and split by branch or sequence so each path carries only what it needs.

## Steps and completion criteria

Every step ends on a **completion criterion**, the condition that tells the agent the step is done. Two properties make it a lever:

- **Clarity**: can the agent tell done from not-done? A vague bound ("understanding reached") invites **premature completion**, pulled by the steps still visible ahead. **Sharpen the bound first.** Only if it is irreducibly fuzzy _and_ you have observed the rush, hide the later steps behind a real context boundary (a hand-off or a subagent dispatch); an inline call leaves them in context.
- **Demand**: how much it requires. "Every modified model accounted for" forces thorough work where "produce a change list" does not. It binds reference as well as steps: "every rule applied" gives an all-reference document its exhaustiveness bar.

## Questions over answers

A capable agent answers well once it asks the right thing, so what a skill has to bring is the **question**: the one an expert asks here and the agent would not.
Leave its answer to the agent, the case at hand and the sources a pointer leads to; an answer earns its line only where it is a fact or a ruling the agent cannot reach.
"Which questions does the reader open this page with?" changes every page; a list of sections fits the page it was written for.

## When to split

Splitting one document into two spends one of the two loads, so the cut has to earn it:

- **By sequence**: where the steps still ahead tempt the agent to rush the current one. Merging sequences invites that rush.
- **By invocation**: skill-specific; see [`SKILL-MECHANICS.md`](SKILL-MECHANICS.md).

## Leading words

A **leading word** is a compact concept from the model's pretraining that the agent thinks with while running the document (_lesson_, _fog of war_, _tracer bullets_).
Repeated as a token, never as a sentence, it anchors a region of behaviour in the fewest tokens.
Reach for an existing word first: a coined one recruits no priors, so you pay for its definition.

It anchors twice.
In the body it anchors _execution_: the agent reaches for the same behaviour wherever the word appears.
In a pointer it anchors _invocation_: when the same word runs through your prompts, your docs and your codebase, the agent reaches the material more reliably.

Hunt for passages a leading word can collapse into a single token:

- "fast, deterministic, low-overhead" → _tight_ (a _tight_ loop).
- "a loop you believe in" → _red_: a fuzzy gate becomes a binary observable state (the loop goes _red_ on the bug, or it doesn't).

Test a word for what else it primes: _branches_ in a planning skill made git-aware models create git branches, and became _modes_.
A harness's own names (its spawn tool, an agent-type name) say nothing new to the harness that owns them and mis-prime every other: describe the shape of the step instead ("spawn three subagents in parallel", "hand this to a fresh context"), and name a mechanism only where the neutral form demonstrably misfires, in one place.

**Negation**, steering by prohibition, makes the forbidden behaviour _more_ available, so state the target behaviour ("write one-line comments") and the banned one goes unspoken.
A prohibition earns its place only as a hard guardrail you cannot phrase positively, paired with the positive target.

## Pruning

- Keep each meaning in a **single source of truth**, so changing the behaviour is a one-place edit. **Duplication** costs maintenance and tokens, and lifts a meaning's prominence past its real rank.
- The **environment** is a source of truth too (`package.json` scripts, config files, the directory layout, `--help` output), and a document that restates it is a **cache**, worth its load only when the lookup is expensive. Write down what the agent cannot find by looking: the unwritten convention, the reason behind a choice, the gotcha no config confesses.
- Check every line for **relevance**: does it still bear on what the document does? **Sediment** is the stale layers that settle because adding feels safe and removing feels risky.
- Hunt **no-ops** sentence by sentence: an instruction the model already obeys by default. The test is whether it changes behaviour against the model's default, and running the document settles a disagreement about it. A leading word too weak to beat the default (_be thorough_) is a no-op too; the fix is a criterion that names what thorough covers ("every caller read"), since a louder intensifier makes current models over-apply it.

### The test a sentence passes to stay

Ask what each sentence obliges, forbids or tells the reader.
It stays if that is something the reader could not find by looking and would not do unprompted: a gotcha the environment does not confess, a tool's contract, a decision and its reason, a quality bar, a judgment a capable model gets wrong here.
A sentence with nothing of the kind goes whole.
A sentence with something keeps it and loses the rest: the method its goal already implies, restated context, a lead-in announcing what follows, an example that only repeats its rule.
Three things read like explanation and stay: a reason that decides a case the rule does not list, an example that marks a boundary (a hit beside a miss), and the steps of a sequence where only one order is safe (a merge, a release, a destructive command).
Past that, a document gets shorter only by losing something it obliges, forbids or tells: a decision about behaviour, made as above.

Examples from mx's own skills:

- **Gone whole**: grilling's "A fresh session reads the ticket top-down", since any agent does it. The clause after it, that the session claims a child ticket per `/mx:tracker`, stayed: a contract the agent could not guess.
- **Rewritten down to its rule**: show's "A subagent works from a prompt: the artifact, its output path, and the sources on disk to read; it runs at medium effort, since its work is a render-and-fix loop that its own render checks" became "A subagent's prompt names the artifact, its output path, and the sources on disk to read; it runs at medium effort, since its own render checks its work".
- **A reason kept, a mechanism dropped**: show pins each script a page loads by its hash, because "every page an agent opens is served from one local origin together with every agent directory, so a script changed at its CDN could read them all and send them off", which decides cases the rule does not name. "The browser refuses a file whose hash does not match", which only says what `integrity` does, went.
