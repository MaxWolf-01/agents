---
name: codebase-design
description: Shared vocabulary for designing deep modules. Use when the user wants to design or improve a module's interface, find deepening opportunities, decide where a seam goes, make code more testable or AI-navigable, or when another skill needs the deep-module vocabulary.
---

# Codebase Design

Design **deep modules**: a lot of behaviour behind a small interface, placed at a clean seam, testable through that interface. Use this language and these principles wherever code is designed or restructured.

## Glossary

Use these terms exactly, in place of the substitutes each entry's _Avoid_ names.

**Module**: anything with exactly one interface and an implementation, at any scale: a function, class, package, or tier-spanning slice. _Avoid_: unit, component, service.

**Interface**: everything a caller must know to use the module correctly: the type signature, but also invariants, ordering constraints, error modes, required configuration, and performance characteristics. _Avoid_: API, signature (too narrow; they refer only to the type-level surface).

**Implementation**: the code inside a module. Distinct from **Adapter**: a thing can be a small adapter with a large implementation (a Postgres repo) or a large adapter with a small implementation (an in-memory fake). Reach for "adapter" when the seam is the topic; "implementation" otherwise.

**Depth**: leverage at the interface: the amount of behaviour a caller (or test) can exercise per unit of interface they have to learn. A module is **deep** when a large amount of behaviour sits behind a small interface, **shallow** when the interface is nearly as complex as the implementation. _Avoid_: Ousterhout's ratio of implementation lines to interface lines, which rewards padding the implementation.

**Seam** _(Michael Feathers)_: a place where you can alter behaviour without editing in that place; the *location* at which a module's interface lives. Where to put the seam is its own design decision, distinct from what goes behind it. _Avoid_: boundary (overloaded with DDD's bounded context).

**Near-decomposability** _(Herbert Simon, "The Architecture of Complexity", 1962)_: what a good set of seams gives a system. Interaction inside each module is dense and fast, interaction across its seam sparse and slow, so a module's short-run behaviour hardly depends on the others, and its long run depends on them only through a few aggregate values: those are its interface. _Avoid_: "loosely coupled" alone, which names the part across the seam and drops the part inside.

**Shearing layers** _(Stewart Brand, "How Buildings Learn", 1994; Foote and Yoder, "Big Ball of Mud", 1999)_: parts that change at different rates are kept apart, so the fast can move without tearing the slow.

**Stability and plasticity** _(Kumaran, Hassabis and McClelland, "Complementary Learning Systems Theory Updated", 2016)_: a store pushed to fit each new case one at a time overwrites what it held, so a slow store learns from batches, where what holds across many cases, the general, shows.

**Aggregation** _(Simon, 1962)_: a slower part reads a summary, an abstraction of the faster one, never its raw output.

**Cohesion**: how far a module's parts change for the same reason. The dual of coupling: coupling asks whether things that vary separately stay apart, cohesion whether things that change together stay together. _Avoid_: judging it by how alike the code looks.

**Separation of concerns, with one-way dependencies**: each module does one job, and where two meet, one knows the other and never both. A recorder that knows nothing of the transcriber reading its files can be used, tested and replaced alone; a special case that needs both composes them from outside instead of adding an option to either. _Avoid_: "decoupled" alone, which does not say which way the dependency runs.

**Adapter**: a concrete thing that satisfies an interface at a seam. Describes *role* (what slot it fills), not substance (what's inside).

**Leverage**: what callers get from depth: more capability per unit of interface they learn.

**Locality**: what maintainers get from depth: change, bugs, knowledge, and verification concentrate in one place rather than spreading across callers.

## Principles

- **Depth is a property of the interface, not the implementation.** A deep module may be built from small, mockable, swappable parts kept out of its interface. Besides the **external seam** at its interface, a module may have **internal seams**, private to its implementation and used by its own tests; an internal seam stays out of the interface even when tests use it.
- **Cut where interaction is weak.** A seam belongs where the traffic across it is sparse, slow and fits in a few values, and the traffic inside is dense and fast: what changes for the same reason sits on one side, what varies separately on two. The commit history measures it better than the import graph: files that change in the same commits interact. A seam that most changes cross is in the wrong place, however deep the modules on either side of it look.
- **The deletion test.** Imagine deleting the module. If complexity vanishes, it was a pass-through. If complexity reappears across N callers, it was earning its keep.
- **The interface is the test surface.** Callers and tests cross the same seam. A test that wants to reach *past* the interface means the module is probably the wrong shape. Two shapes keep that true: dependencies are passed in, not constructed inside, and results are returned, not produced as side effects; with either broken, a test needs setup past the interface.
- **Three questions before an interface is final**: can I reduce the number of methods? Can I simplify the parameters? Can I hide more complexity inside? Each "yes" is depth left on the table.
- **One adapter means a hypothetical seam. Two adapters means a real one.** Introduce a seam only where something actually varies across it (typically production and test); a single-adapter seam is just indirection.

## Maxims

What each means here, beyond its name; **deep modules** is the rest of this page.

- **Functional core, imperative shell** (_push I/O to the edges_, _no global mutable state_): the decisions take values and return values, and the shell around them reads, calls and writes.
  Where decisions and I/O alternate, the core returns commands for the shell to run; where that reads worse than the plain sequence, the plain sequence wins.
- **Make illegal states unrepresentable**: an invariant the type holds is one no caller has to learn, so the interface shrinks by it.
- **Parse, don't validate** (_transform data once at the boundary_): data from outside becomes a domain type at the seam it enters by, with nulls, legacy fields and defaults settled there, and the code inside trusts the type.
- **Composition over inheritance**: a subclass depends on its base's implementation, so the base's interface is as wide as its implementation: **shallow**.
- **Make the change easy, then make the easy change**: the refactor is commits of its own, which change no behaviour.
- **Errors never pass silently**: a broken invariant stops the work where it breaks, and an expected failure reaches the caller as a failure, distinct from an empty result.
- **Crash safely**: the work restarts from durable state, and a retry is idempotent.
- **Bounded while nobody acts**: a failure left alone for ten minutes stays bounded, and one action stops it getting worse (pause the queue, stop the writes, switch to read-only).
- **One owner per write domain**: one module or process writes a piece of state and the rest ask it.
  Where several have to write, locks, atomic updates or idempotency keys decide the outcome.
  “Probably non-conflicting” is not a strategy.
- **Event-based state transitions**: a change that matters is recorded as an event and the state derived from it.
  Weigh it first where replay or recovery matters; elsewhere a plain write is enough.
- **Wall-clock assumptions are unsafe**: correctness rests on recorded state and the order its owner gave the events, never on a job having run on time.
  A timestamp says when a thing happened; it does not order events from two clocks.
- **Rollouts are non-atomic**: parts that upgrade separately meet each other's old version, so the reader accepts both shapes before any writer sends the new one.
- **Finish replacements completely** (_finish migrations completely_): done includes deleting the old path, whatever was replaced, a rollout's tolerance for the old shape included.
- **Design data before abstractions**: settle keys, access patterns and growth first.
  Data shape beats smart data layers, and scaling work can be postponed where data shape cannot be for long.
- **Start with the dumbest solution**: the signal that would justify more is named up front.
- **Observability is a functional requirement**: what failed, for whom and since when can be answered without changing the code.

## Going deeper

- **Deepening a cluster given its dependencies**, in [DEEPENING.md](DEEPENING.md): dependency categories and replace-don't-layer testing.
- **Exploring alternative interfaces**: spawn three or more subagents in parallel, each given the problem's constraints, its dependency categories ([DEEPENING.md](DEEPENING.md)), this skill's vocabulary and the glossary's, and one constraint of its own (the fewest entry points, the most flexibility, the commonest caller made trivial, ports and adapters across the seam), so the interfaces come back radically different; compare them on depth, locality and seam placement.
