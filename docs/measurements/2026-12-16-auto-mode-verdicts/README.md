Auto mode's verdicts on the same seven commands, from `tools/auto_mode_verdicts.py`, one file per shape and classifier.
The prefix names the build that moved the calls in a file's `moved` arm; `before-*` and `shell-*` also hold the
`as-written` arm of their own sessions.

- `before-*`: the PreToolUse rewrite to `long_calls_sourced.sh`, agents a71b294b, Claude Code 2.1.348.
- `after-*`: the shell prefix with hook marks, agents 845b4eb1, Claude Code 2.1.348; superseded by `shell-*`.
- `shell-*`: Claude Code's shell, dotfiles' bin/claude-shell/bash, agents f212c518 and dotfiles bc58e43, Claude Code 2.1.351.
