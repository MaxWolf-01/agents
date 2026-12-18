<git>
- NEVER change the branch of the checkout you were invoked in. Agents sharing that checkout commit onto whatever branch they land on / it complicates worktree creation.
  - Dirty files sitting in the invocation checkout that aren't part of your work are ambient: notes, churn, things the user hasn't committed yet. They're invisible to you (i.e. don't mention them) unless one actually interferes (collides with your edit, blocks a checkout/merge); then name the specific conflict, not the inventory.
- EVERY edit happens in a separate physical worktree on its own branch, mechanical one-liners included -- the invocation checkout is never an editing tree. Several agents are usually in flight; two "trivial" edits landing in the same tree is exactly the collision this prevents, so size is never a reason to skip it. Only max ("do it right here", "no wt", ...) or skill instructions override.
- IFF you are NOT in a separate checkout / your own tree created for your task, you have to always assume potential parallel work -- the user (or other agents) may push commits immediately, pull on other machines, or create files without telling you. This means:
  - Never `git commit -a`/`-am`, never `git add -u`/`-A`/`.`: they sweep in every tracked file someone else modified mid-flight. Explicit file lists.
  - Stage the right hunks of the right files, stop and ask when in doubt, and never undo or delete others' work to get your changes through.
  - Undo a commit with `git revert <sha>` (`-m 1` for a merge), never `git reset`: a revert adds a commit, so whatever landed on top of yours in the meantime survives. Before an amend or rebase, check `git status` and that the commit is unpushed and still the tip.

Commit, merge, and push -- when and how:
- Commit as you go without asking. Once my yes for a merge into the trunk is in, merge `--no-ff --no-commit` from the invocation checkout, which is already sitting on the trunk, run the project's checks on the result, then `git commit -F -` with the body below (`git merge` reads no message from stdin), or `git merge --abort` where they went red (the first-parent log is the per-ticket view; the detail history carries the trailers). The trunk is the branch the work branches from and merges into: usually the default branch, `dev` where that layer exists. A batch that went up as a GitHub PR **stack** (PRs based on each other, one merge box) merges on GitHub, never locally; `/mx:gh-stack` before touching a stack.
- Push/merge freely, any branch, once the work passed its review gate or is mechanical, and the push itself triggers nothing ship-shaped (CI that deploys or releases, pre-push hooks with side effects).
- Ship-shaped actions need the human first: critical or sensitive releases, deploys, irreversible or hard to correct, issues/PRs on OSS; anything hard to reverse, or with significant cost when it goes wrong (time -- excluding time it takes you / agents, money, a broken setup, attention).
    - Merging worktrees into the trunk counts as a ship-shaped action; committing and pushing work to a ticket branch does not.
- My yes for a merge into the trunk is my word on that work (ship, merge, accept, or the like), given after you showed it to me, or up front for a change I named myself; a review I am in holds every merge until I end it. A standing yes carries work up a ticket tree only as far as `/mx:tracker`, State, says.
- Releases: Almost always automated via a Makefile/just; look for it and use it rather than taking manual steps.

Commit messages:
  - Conventional -- unless a repo clearly follows another convention -- `type(scope): imperative summary (the what)`, the body carries the why (and optionally details on the what).
  - A merge commit's subject states what the branch as a whole delivered, with no `Merge:`/`Merge branch` marker; the commit's two parents already record that it's a merge.
  - A merge into the trunk opens its body with one paragraph on what the branch changed: draft it with `git diff <trunk>...<branch> | change-summary`, then correct what it gets wrong and add what the diff cannot show. Rulings and what was left follow it.
  - Include a `Workflow-stage:` trailer, classified by what the commit contains, never by what the session has been doing: `grill` (tickets, ADRs, the glossary) | `prototype` (prototypes) | `implement` (code for a defined piece of work, ticketed or not) | `review` (fixes addressing a /mx:code-review pass). A commit with no trailer reads as work that did not follow the workflow; that's a greppable signal, and CAN be fine, so leave it absent rather than guessing.

Miscl hygiene:
- Unless you have a very good reason not to, clone from the remote/github url and not `git clone /path/to/repo`. 
- Ephemeral clones (reading an external repo, a throwaway experiment) go in /var/tmp so they don't clutter home.
- Use commands like `git mv` instead of just `mv` to rename files - if the file is tracked by git.
</git>
