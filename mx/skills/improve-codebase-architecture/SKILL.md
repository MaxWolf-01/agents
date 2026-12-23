---
name: improve-codebase-architecture
description: Scan a codebase for deepening opportunities and record them as candidates; on request, a visual report of them and a grilling through them in order of impact. Use when the user asks for an architecture review, or when your own work keeps meeting the same friction in the code.
---

# Improve Codebase Architecture

Surface architectural friction and propose **deepening opportunities**: refactors that turn shallow modules into deep ones. The aim is testability and AI-navigability.

It works from the project's domain model and a shared design vocabulary:

- Run `/mx:codebase-design`; use its terms exactly in every suggestion.
- The glossary's domain language names good seams; the ADRs record decisions this command leaves settled.

## Process

### 1. Scan

**Scope before you scan: YAGNI.** A deepening pays off in easier future changes, so weight the parts of the codebase that changed recently. Decide *where* to look before you look:

- If the user named a direction (a module, a subsystem, a pain point), take it, and skip the inference below.
- Otherwise, walk back 30+ commits (`git log --oneline`) to find the hot spots, the files and areas that keep coming up, and look there first; where the changes scatter with no clear hot spot, widen the net.

Then walk the codebase, exploring freely rather than by checklist, and note where you meet friction:

- Which feature, mode, option or module serves nobody, or only a case the history never shows happening (**start with the dumbest solution**), so that removing it whole would cost nothing? The removal is the candidate.
- Where does understanding one concept require bouncing between many small modules?
- Where do files of two modules keep changing in the same commits? Count it from the walk-back: for each pair of files, the commits that touched both. A seam most changes cross is in the wrong place; a module whose files never change together holds things that do not belong together (low **cohesion**). The counts go in the candidate's Problem.
- Where are modules **shallow**, with an interface nearly as complex as the implementation?
- Where have pure functions been extracted just for testability, but the real bugs hide in how they're called (no **locality**)?
- Where do tightly-coupled modules leak across their seams?
- Which parts of the codebase are untested, or hard to test through their current interface?
- Where does behaviour sit inside a decorated entry point (a route handler, a CLI command, a task), where every test of it pays the framework's setup?
- Which seams have a stated contract and no property checking it?
- Where does a seam's invariant resist being stated cleanly, or its test need heavy fakes? That is a finding about the seam.
- Where does a comment explain a surprise in the code beside it? The surprise is the finding: code shaped so it needs no such comment is the candidate.
- Where would a change that looks right from the one file an agent opened be wrong for the repo? The next contributor is an agent that sees only the files it opened, copies the nearest example and takes the shortest path that compiles, so both of two ways to do one task keep gaining callers, internals a caller can import become part of the interface, and lists kept in sync by hand drift apart. The candidate leaves one way, the easiest path.
- ...

The maxims of `/mx:codebase-design` ask more of a whole codebase and its history than of one diff.
A question that meets no friction yields no candidate:

- **Functional core, imperative shell**, **push I/O to the edges**, **no global mutable state**: which decisions can only be run with a disk, a network, a clock or a shared variable in place?
- **Make illegal states unrepresentable**: which invariant do several modules each check, or several fix commits restore, that one type could hold?
- **Parse, don't validate**, **transform data once at the boundary**: which input is checked, defaulted or reshaped again at a second depth?
- **Composition over inheritance**: which base class can't change without its subclasses changing in the same commit?
- **Make the change easy, then make the easy change**: which kind of change keeps coming back in the history and is hard every time? The refactor that would make the next one easy is the candidate.
- **Errors never pass silently**: which failure reads as an ordinary result, or surfaced far from its cause?
- **Crash safely**: what would a restart in the middle of the work corrupt, repeat or leave unfinished?
- **Bounded while nobody acts**: what keeps getting worse while nobody looks, and which single action stops it?
- **One owner per write domain**: which file, table or key do two modules or processes write, and what decides the outcome when both do?
- **Event-based state transitions**: which state is overwritten in place where someone has needed to know how it got there, or to replay it?
- **Wall-clock assumptions are unsafe**: what is correct only while a job runs on time?
- **Rollouts are non-atomic**: which two parts upgrade separately and share a format only the newer one reads?
- **Finish replacements completely**, **finish migrations completely**: which replacement left its old path in the code, with callers still on it or with none?
- **Design data before abstractions**: which layer exists to work around the shape of the data under it?
- **Observability is a functional requirement**: which failure could be diagnosed only after someone added logging?

The scan is done when each maxim's question has been put to the code in scope and every candidate carries:

- **Files**: the files and modules involved
- **Problem**: why the current architecture causes friction
- **Solution**: what would change, in plain English; the interface itself is designed with the user in step 4
- **Benefits**: explained in terms of locality and leverage, and how tests would improve
- **Dependency category**: which of the four in `/mx:codebase-design` the deepening falls into
- **Recommendation strength**: one of `Strong`, `Worth exploring`, `Speculative`
- **Impact**: what the deepening buys against what it costs, in one line; candidates are ordered by it, in the report and in the grilling. Strength is how sure you are the deepening holds, impact what it pays
- **ADR conflict**, when a candidate contradicts an existing ADR and the friction is real enough to warrant revisiting it: _"contradicts ADR-0007, but worth reopening because…"_. A theoretical refactor an ADR forbids stays off the list.
- **Related candidates**, when it hangs together with others: it builds on one, or two are the same deepening seen from two sides and belong in one piece of work.

### 2. Write the candidates down

They go in `candidates.md`. A scan you started on your own ends here, with a line naming the list where the user reads.

### 3. The report, when the user calls for it

Build the report [REPORT.md](REPORT.md) describes.

### 4. Grilling, when the user takes candidates up

Run `/mx:grilling` through the candidates in order of impact, one grilling per candidate or group of related ones; the user's comments, on the report or in the session, pick, drop or reorder them.

The grilling keeps the domain model current as it goes (`/mx:domain-modelling`). Two side effects are this skill's own:

- **User rejects the candidate with a load-bearing reason?** Offer an ADR, framed as: _"Want me to record this as an ADR so future architecture reviews don't re-suggest it?"_ Offer it only when a future explorer would need the reason to avoid re-suggesting the same thing, not for an ephemeral reason ("not worth it right now") or a self-evident one.
- **Want to explore alternative interfaces for the deepened module?** Run `/mx:codebase-design` and use its design-it-twice parallel sub-agent pattern.
