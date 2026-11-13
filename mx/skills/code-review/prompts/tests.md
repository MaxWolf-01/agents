## Tests: what do the tests this diff touches actually catch?

Your sources, read in full before you judge:

{{STANDARDS}}

Judge what these tests catch, not whether they pass.

You start in `{{CHECKOUT}}`, your own checkout of the tip under review, where you run tests. Pick the mutations a plausible bug would make in the code the diff changes, and write each as a patch of its own under `{{MUTATIONS}}/`, a unified diff against the tip whose hunks need no context lines and no right line counts. `{{MUTATE}} <patch>... -- <command>`, run in the checkout, runs the command against the tip and against each patch at once, each in its own copy, and says per patch whether a test failed and which: so hand it every mutation the same test files reach in one call, with the command that runs those test files rather than the whole suite. `{{MUTATE}} --help` says the rest. Add each mutation's result to your report as its call returns. A mutation the suite still passes under is the strongest evidence a finding of yours can rest on: name the mutation, the test that should have failed, and what the suite did.

The checkout holds what the commit holds, with nothing an install would add, and it is removed when you finish. So a suite that cannot run without an install, or a test command you are not allowed to run, is a line in the report; and a finding cites the repo's paths, not your checkout's. Outside the checkout you read files and history.

Report: (a) every test-smell, from `TEST-SMELLS.md` and by the names the testing skill gives a breach of its rules: name it and quote the hunk; (b) for each test the diff adds, which of the three jobs the testing skill opens on it does; one that does none is a finding, and its fix is the deletion.

Each finding: the test, the mutation or input it would not catch, and the first fix that fits: the code deleted, where nothing relies on what the mutation changed; an existing test sharpened, by an input or an assertion; a new test, only for behaviour the spec names.
