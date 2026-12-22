
This is my coding agent setup (mainly claude code).
`mx` is a plugin for skills, commands, etc. `claude/` is the global `~/.claude` config, symlinked live, so edits apply everywhere. `base-harness/AGENTS.md` is the text every base harness gets: `claude/CLAUDE.md` imports it, pi loads it as `~/.pi/agent/AGENTS.md`, symlinked, and `agy/AGENTS.md` includes it, with `agy/answering.md` including the output style `claude/output-styles/max.md` beside it. `base-harness/MODELS.md` is the model guide, which `claude/CLAUDE.md` and `agy/models.md` include and pi finds by its path in the core; its table is written from `mx/skills/pick-model/kinds.toml`. `mx/adapters/install <base harness>` puts all of it, the status line and the plugin in place, and dotfiles' `./setup` calls it. `base-harness/PERMISSIONS.md` is a draft no base harness loads: the rules in force are `autoMode` in `claude/settings.json` and the git block of `base-harness/AGENTS.md`. A line only one base harness needs goes in that base harness's own file (`claude/CLAUDE.md`; `agy/AGENTS.md`; pi's `~/.pi/agent/APPEND_SYSTEM.md`). The rest of my regular setup is in ~/.dotfiles, which will occasionaly be referenced here (./zsh/aliases ./zsh/functions bin/ ./setup interact with my agent setup)

Audiences: `mx/README.md` is for humans learning the workflow and may restate what the skills say; agents learn the flow from intent to merge and where each artefact lives from the workflow block of `base-harness/AGENTS.md`, and the skills stay the home of the process. `PRINCIPLES.md` is for agents changing the workflow or its harness.

Dispatched workers never load `claude/CLAUDE.md`; `mx/skills/dispatch/worker-prompt.md` stands in for it and copies the workflow, style, tools and taste blocks of `base-harness/AGENTS.md`, adapted to a worker, and `spawn` gives those blocks to every subagent. An edit to one of those blocks is checked against the copy.

@PRINCIPLES.md

# Releasing mx

Every machine installs `mx` from the marketplace, and `claude plugin update` is version-gated: it re-copies only when `mx/.claude-plugin/plugin.json` carries a version it doesn't have yet. So shipping skill edits is `make release-patch` (bump, changelog, commit, annotated tag `mx-vX.Y.Z`; `release-minor|major` when the number should say more) then `git push --follow-tags`, since a plain push leaves the tag behind; a pre-push hook (`~/.dotfiles/git/hooks/mx-plugin-update-pre-push`) updates the plugin in every base harness on this machine (`mx/adapters/install plugin`); a worker host pulls its own version when dispatch sets a run up. Unpushed and untagged edits exist nowhere: no version, no install. A merge max approved carries its release: once it is on master, cut the release without asking.

# Resources

Some resources that might be useful to consult when brainstorming architectural / design decisions around the workflow etc.
- ./resources
- ALWAYS consult the "writing for agents" skill when updating anything here / anywhere agents might read it / meant primarily for agent consumption, including skills, docs, ...


# Related Porjects

Always first read readme & AGENTS.md (or CLAUDE.md) of any repo youre working with / consulting.

**Memex cli** /home/max/repos/github/MaxWolf-01/memex
