---
name: testing
description: "Use when writing or changing tests, deciding what a piece of work should test or which checks a change has to pass, or when another skill routes testing here: the job a test does, the seam it enters at, the oracle its expectations come from, inputs that can discriminate a bug."
---

# Testing

A test earns its place by one of three jobs:

1. **It holds a behaviour the user relies on**, at a seam the next agent will touch, so that agent's change cannot break it unnoticed. It states the behaviour through the interface callers use, never the bytes or the internals (a private method, a call count or order, a side channel such as the database): a test that fails on a refactor that kept the behaviour is an **Implementation-Coupled Test**.
2. **It is the regression test for a bug that reached the user or a live run.** A bug a reviewer only imagined earns no test.
3. **It states an invariant of a seam**, as a property test, where stating it is how the seam gets clear.

A test doing none of them is deleted. A new test is seen red before it is kept: run before the code that makes it pass, or, where that code came first, run once with it broken on purpose. A test that flakes is fixed or deleted the day it flakes.

Test names carry the domain's words, as the project's `GLOSSARY.md` has them.

## Two kinds of run

**The fast suite** is `make test`: it touches nothing outside the checkout and its own scratch directory: no browser, desktop, network or sleeps.
Its tests are calls: a call holds what the code decides, from what a command prints for what it read to what is refused and in which words. A new one starts no process.
The suite runs on every change, and the three jobs live in it. A test in it that starts one of those is a **Full Path in the Fast Suite**.

**Full-path checks** drive the real thing end to end: a browser on the page, tmux, the real desktop, the paid API, the VPN. They stay out of `make test`, behind a target of their own (`make test-full-path`), and run deliberately on a host that has what they drive: before a release, and on a change that reaches their path. A change reaches the full-path checks in the test files that exercise what it touched.
That a command's parts are joined, so that it runs by its path, hands the decision what it read and does what the decision says, is one full-path check per command.

The tools a check starts come from the dev shell of the repo's `flake.nix`, which `run-checks` runs it in. A test that needs what no flake brings (a GPU, kvm, a login) says so by a mark, `@pytest.mark.needs("gpu")`, in the words `hosts place` takes. A skip inside the test keeps it from ever reaching a machine that has it.
`run-checks <command>` runs a command on a commit on a machine that offers what `--needs` names.
Where that machine lacks what a marked test needs, it sends the test to one that has it, and it fails naming any test no machine takes (`run-checks --help`). That is how a check this host cannot run gets run.

In either, a test waits on an event (the ready line on a process's output, a socket accepting, a process exit, a signal, a selector in the page) or on a stand-in clock run forward (the page's, a seam the code takes).
A deadline only bounds the wait, and its failure says what was waited for.
A test that sleeps or polls real time is a **Clock-Waiting Test**.

Both run contained (`/mx:project-setup`): nothing a run starts outlives it, and a test that ends with a process it started still running fails, naming it. A command under test that starts background work has its test wait for that work, end it, or stand in for it.

## Coverage

Where the project measures it (`make coverage`), a change reaches its review with every line and every branch the fast suite can run, run. A line no clean, fast test reaches is a finding about the code: the time, network, disk or process it reaches for is passed in, however large that refactor is. An exclusion is for a line the measurement cannot see, and names the test that holds it.

## The seam

A **seam** is where a test enters the system: a function, a module's public API, an endpoint, the browser. Where nothing names one for the work in hand, propose the highest seam that still reaches the behaviour, confirm it before writing, and write it into the ticket's Testing seams. Fewer seams across a codebase is better. A test at a seam nobody agreed (a unit test past a module's interface, a browser test for logic a function call would settle, a second seam for behaviour one already covers) is an **Unagreed Seam**. `/mx:codebase-design` holds the vocabulary for arguing about where one belongs.

Logic inside a decorated entry point (a route handler, a CLI command, a scheduled task) is testable directly or through the framework's test client, but every test of it pays that setup. Put the logic in a plain function the entry point calls, and test that; left inside, it is an **Untestable Entry Point**.

Mock what the module does not own: the network, the clock, randomness, an external service. A test that mocks the module's own collaborators is testing the mock, a **Mocked Collaborator**.

## The oracle

Every expected value comes from outside the implementation: a sentence of the ticket, a worked example, a known-good literal, an independent simpler computation, or a property that must hold whatever the input. An expectation recomputed the way the code computes it agrees with the code by construction, including when both are wrong, a **Tautological Expectation**: a loop in the test mirroring the one under test, a golden file regenerated from the current output, a value read back through the function that wrote it.

## Property tests

A slice writes one where a generator over the seam's inputs beats hand-picked examples. An invariant the code already asserts is a property with its oracle written, and a generator over its inputs turns it into a test.

The repertoire, by name and not as its boundary: property and metamorphic tests, model-based tests (a small reference model as the oracle), differential tests against the previous version, deterministic simulation (time and I/O behind an interface, every run from one seed), mutation to see a test fail. Reach for the lightest one that can falsify the claim.

An invariant that cannot be stated cleanly, or whose test needs heavy fakes, is a sign the seam is wrong: a finding for `/mx:improve-codebase-architecture`, not a reason for more test code. A ticket's Properties are prose the reviewer checks each diff against, and turn into checks only by this route.

## The inputs

Choose inputs that can tell the bug from the fix. An input symmetric in the dimension under test (a palindrome for a reversal, four identical streams for a four-stream feature, an empty collection for an ordering rule) passes whether or not the code works, an **Indiscriminate Input**.

Generate structure rather than raw randomness: draw whole valid values of the domain (a note, an order, a request), so the generator explores the space the code meets. Raw random input almost always lands on the rejection path, and a run that always rejects proves the validator, not the feature: **Rejection-Path Generation**.

## The suite already there

Extend it: its fixtures, helpers, naming and seams.
