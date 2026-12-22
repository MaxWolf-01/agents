# The test-smell baseline

Test smells the reviewer reading the tests can name: the tests reviewer, or the read reviewer where no tests reviewer runs. The list only names: a test wrong in a way no entry covers is a finding too. The two rules that shape a smell in [`SMELLS.md`](SMELLS.md) shape these as well.

A breach of a rule of `/mx:testing` is a smell under the name that skill gives it in bold, and its fix is the rule. The smells below are the ones that skill does not state, each *what it is* → *how to fix*:

- **Assertion-Free Test**: the test drives the code and asserts nothing beyond "it did not raise", so every behaviour passes. → assert the observable result. A deliberate smoke test says so in its name and stays one.
- **Redundant Example**: a new example test that no change to the code could fail differently from one already there: the same path with different data, a parametrised case that varies an input the assertion does not depend on. A test that catches nothing new is code maintained for nothing. → delete it, or replace the whole set with one property over the generated space.
- **Weakened Test**: the diff loosens what was already pinned: an assertion relaxed to a looser matcher, a case deleted, a test marked skip or xfail, a tolerance widened, a strict comparison turned into a membership check. → restore the assertion; a behaviour that genuinely changed says so in the ticket, and the test moves with it.
- **Order-Dependent Test**: the test passes only in the suite's usual order, because it leaks or consumes global state (a shared session fixture it mutates, an event loop it closes, a module-level cache, a file at a fixed path). It reads as a flake, and under mutation it scores kills the mutation did not cause. → give each test the state it needs and leave the state it found.
- **Oversized Snapshot**: a snapshot or golden assertion over a large output where one field carries the meaning, so any unrelated change fails it and nobody reads the diff. → assert the field; keep snapshots for output whose whole shape is the contract.
