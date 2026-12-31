
This is my coding agent setup (mainly claude code).
`mx` is a plugin for skills, commands, etc. `claude/` is the global `~/.claude` config, symlinked live, so edits apply everywhere. `base-harness/AGENTS.md` is the text every base harness gets: `claude/CLAUDE.md` imports it, pi loads it as `~/.pi/agent/AGENTS.md`, symlinked, and `agy/AGENTS.md` includes it, with `agy/answering.md` including the output style `claude/output-styles/max.md` beside it. `base-harness/PERMISSIONS.md`, max's permission policy, reaches each the same way: imported by `claude/CLAUDE.md`, included by `agy/permissions.md`, and linked as pi's `APPEND_SYSTEM.md`; with it interactive sessions run with nothing else judging their calls. `base-harness/MODELS.md` is the model guide, which every base harness finds by its path in that text; its table is written from `mx/skills/pick-model/kinds.toml`. pi has no hooks of mx's and takes no plugin: `mx/adapters/pi/job.ts`, an extension linked into `~/.pi/agent/extensions/`, runs its shell calls under `job` and gives it what waits in its mailbox (`inbox.ts` beside it). `mx/adapters/install <base harness>` puts all of it, the status line and the plugin in place, and dotfiles' `./setup` calls it. A line only one base harness needs goes in that base harness's own file (`claude/CLAUDE.md`; `agy/tools.md`). The rest of my regular setup is in ~/.dotfiles, which will occasionaly be referenced here (./zsh/aliases ./zsh/functions bin/ ./setup interact with my agent setup)

`mx/bin/` holds the commands agents call, `mx/services/` what only a timer or a service runs, and the root `bin/` what only max's machines need, outside the plugin.
`mx/hub/` is what `mx/bin/container-hub` is made of: modules in the order `mx/test_hub_modules.py` holds, each importing only from those above it.
`mx/unfinished/` is where a program under `mx/` puts what a crash must not lose, instead of files of its own: `unfinished --help` for work, `mx-state --help` for state, `unfinished.py` from Python, `unfinished.ts` from TypeScript (ADR 0009).
`mx/hub/page/` is the hub tab's script and `mx/diffview/page/` diffview's. Their modules take values and return values, held by bun tests that call them; `main.ts` and `mount.ts` alone touch the document, and a decision made there can only be tested in a browser.
`mx/job/` is what `mx/bin/job` asks other machines with; `job` alone, copied to a host without mx, answers for that host.
`mx/landscape/` draws the hub's landscape page, as a command the hub runs in a process of its own.
A script under `mx/` takes what it needs of a machine as an option, a variable or a config file, never from the dotfiles.

`mx/cli/` is our TypeScript CLI library (`/mx:cli`, TYPESCRIPT.md), and the repo's root is its package: other repos pin a commit of this repo, so a change to what `package.json` exports reaches them at their next bump. A script under `mx/` imports it by relative path, since the marketplace installs `mx/` alone, with no `package.json` or `node_modules`; for the same reason the library imports nothing but what bun has built in.
`mx/cli/blood/` is the same library in Blood (`/mx:cli`, BLOOD.md), which `mx/cli/blood.full.ts` holds to `cli.ts`.

Audiences: `mx/README.md` is for humans learning the workflow and may restate what the skills say; agents learn the flow from intent to merge and where each artefact lives from the workflow block of `base-harness/AGENTS.md`, and the skills stay the home of the process. `PRINCIPLES.md` is for agents changing the workflow or its harness.

Dispatched workers never load `claude/CLAUDE.md`; `mx/skills/dispatch/worker-prompt.md` stands in for it and copies the workflow, style, tools and taste blocks of `base-harness/AGENTS.md`, adapted to a worker, and `spawn` gives those blocks to every subagent its caller does not hold (`spawn --help`). An edit to one of those blocks is checked against the copy.

@PRINCIPLES.md

# Releasing mx

Every machine installs `mx` from the marketplace, and `claude plugin update` is version-gated: it re-copies only when `mx/.claude-plugin/plugin.json` carries a version it doesn't have yet. So shipping skill edits is `make release-patch` (bump, changelog, commit, annotated tag `mx-vX.Y.Z`; `release-minor|major` when the number should say more) then `git push --follow-tags`, since a plain push leaves the tag behind; a pre-push hook (`~/.dotfiles/git/hooks/mx-plugin-update-pre-push`) updates the plugin in every base harness on this machine (`mx/adapters/install plugin`); a worker host pulls its own version when dispatch sets a run up. Unpushed and untagged edits exist nowhere: no version, no install. A merge max approved carries its release: once it is on master, cut the release without asking. A build that landed as a Show cuts none, and goes out with the next release an approved merge carries.

# Resources

Some resources that might be useful to consult when brainstorming architectural / design decisions around the workflow etc.
- ./resources
- ALWAYS consult the "writing for agents" skill when updating anything here / anywhere agents might read it / meant primarily for agent consumption, including skills, docs, ...


# Related Porjects

Always first read readme & AGENTS.md (or CLAUDE.md) of any repo youre working with / consulting.

**Memex cli** /home/max/repos/github/MaxWolf-01/memex
