## Tests: what do the tests this diff touches actually catch?

Your sources, read in full before you judge:

{{STANDARDS}}

Judge what these tests catch, not whether they pass.

You start in `{{CHECKOUT}}`, your own checkout of the tip under review. Run there the test files the diff touches and those that reach the code it changes, not the whole suite, and read each test against the diff and what the work was asked for: the behaviour it holds, and the case of the changed code it never exercises. The code under test stays as committed in every run; mutating it is the retro's work, not this review's. Where a finding claims a bug, show it: write in your checkout the test that goes red on the committed code, run it, and put the command and its failure in the report. The test commands you may run are {{RUNNERS}}, a `*` standing for any arguments, each a shell call of its own with nothing joined to it by `;`, `&&` or `|`: a Python suite with no install runs as `uv run --with pytest pytest <files>`, with a `--with` for each package it imports.

The checkout holds what the commit holds, plus links to the `node_modules` the reviewed worktree has installed, and it is removed when you finish. A suite that still cannot run, or a test command you are not allowed to run, is a line in the report naming the command and what it said. A finding cites the repo's paths, not your checkout's. Outside the checkout you read files and history.

Report: (a) every test-smell, from `TEST-SMELLS.md` and by the names the testing skill gives a breach of its rules: name it and quote the hunk; (b) for each test the diff adds, which of the three jobs the testing skill opens on it does; one that does none is a finding, and its fix is the deletion.

Each finding: the test, the bug or input it would not catch, and the first fix that fits: the code deleted, where no behaviour the spec names relies on it; an existing test sharpened, by an input or an assertion; a new test, only for behaviour the spec names.
