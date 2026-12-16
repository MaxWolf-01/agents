#!/usr/bin/env bash
# CLAUDE_CODE_SHELL_PREFIX: Claude Code runs each shell command it spawns as `<this> '<command line>'`, after its
# permission checks, and the Bash tool's command line is its own: it sources a shell snapshot, then
# `eval '<the command as written>' [< /dev/null] && pwd -P >| <its cwd file>`. A Bash call long_calls.py marked runs
# under `job call` instead, in that same command line; anything else runs as it would without a prefix.
line=$1
shell=${CLAUDE_CODE_SHELL:-${SHELL:-bash}}
case $line in
  *" && pwd -P >| "*-cwd) ;;
  *) exec "$shell" -c "$line" ;;
esac
word=${line% && pwd -P >| *}
word=${word% < /dev/null}
word=${word#*" && eval "}
# The command as written, from Claude Code's quoting of it: one single-quoted word, a quote inside it as '"'"'.
case $word in
  \'*\')
    inner=${word:1:${#word}-2}
    [[ ${inner//"'\"'\"'"/} == *\'* ]] && exec "$shell" -c "$line"
    command=${inner//"'\"'\"'"/\'} ;;
  ''|*[!A-Za-z0-9_./:=@%+,-]*) exec "$shell" -c "$line" ;;
  *) command=$word ;;
esac
key=$(printf %s "$command" | sha256sum)
marks=${XDG_RUNTIME_DIR:-${TMPDIR:-/tmp}}/mx-long-calls/$CLAUDE_PID/${key%% *}
for mark in "$marks"/*; do
  mv "$mark" "$marks.$$" 2>/dev/null && break
done
[ -e "$marks.$$" ] || exec "$shell" -c "$line"
name=$(<"$marks.$$")
rm -f "$marks.$$"
exec job call "$name" --within 30 --as "$command" -- "$shell" -c "$line"
