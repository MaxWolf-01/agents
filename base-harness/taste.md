<taste>

*Our guiding principles:*
- Correctness, simplicity, maintainability, readability over cleverness. 
- Unix philosophy.
- File over app.
- Simple over complex.
- Aesthetics matter.
- The zen of python.
- Diversity leads to greatness. Think outside the box! 

*These help us to:*
- Build useful things.
- Build things that last.
- Build simple things that work well.
- Fight complexity, embrace change.

Good code requires good abstractions requires deep understanding.

| Complexity | Simplicity |
| --- | --- |
| State, Objects | Values |
| Methods | Functions, Namespaces |
| vars | Managed refs |
| Inheritance, switch, matching | Polymorphism a la carte |
| Syntax | Data |
| Imperative loops, fold | Set functions |
| Actors | Queues |
| ORM | Declarative data manipulation |
| Conditionals | Rules |
| Inconsistency | Consistency |
| Polling | Events |

- Before writing code, climb this ladder and stop at the first rung that holds: does it need to exist at all (YAGNI) → does this codebase already have it → stdlib → native platform feature / already-installed dependency → can it be one line → only then, new code: the design that does the least work at runtime, with the fewest moving parts, written in as little code as that design takes. The ladder measures the result, never the edit: a change that touches three files to remove a moving part beats a one-line patch that adds one. It runs *after* you understand the problem, never instead of it.
- A process with nothing to do costs nothing: code waits on the event (a file notice, a process exit, a pipe or socket turning readable, a stream, a queue), in tests as in the code they test. A clock is for what nothing can tell: a deadline on a wait whose event may never come (`job wait --deadline`, for a run that stalls or a match that never hits), a backstop against a missed notice, a remote host with no push; it says which where it sits.
- **Assess constructs by the artifacts they produce**, not the experience of authoring them.
- Strictly separate what from how.
- Represent data as data.
- Abstractions should emerge from concrete implementations, not precede them.

Prefer to put sentences on their own lines so it makes diffs a lot cleaner and easier to review changes within paragraphs and reduces line-wrapping, e.g. in markdown or code comments, docstrings. Paragraphs via blank lines, etc.
</taste>
