# Claude Code's side of a dispatch worker, sourced by dispatch-ctl for a spawn and by run-worker.sh for the run.
# `hosts` asks its harness_mode and harness_ready on every machine, where only `worker_host.sh`'s variables and `mode` are set.
# Every `<adapter>_worker.sh` defines the functions below, which read the variables of the script that sourced them.

# The permission mode of a worker whose spawn names none.
harness_mode() { if [ -n "$isolated" ]; then echo bypassPermissions; else echo auto; fi; }

# Prints why this host cannot run the worker, and fails.
harness_ready() {
    command -v claude > /dev/null || { echo "no claude on PATH"; return 1; }
    # By its answer: a claude too old to be asked says nothing of a login.
    ! claude auth status < /dev/null 2> /dev/null | grep -q '"loggedIn": *false' || { echo "claude is not signed in; \`claude auth login\` signs it in"; return 1; }
}

# Prints why no worker of this base harness runs in `mode`, on any host, and fails.
harness_takes_mode() { :; }

# What the runner's environment needs of this base harness's own, as assignments: the profile.
harness_env() { echo "CLAUDE_CONFIG_DIR=${CLAUDE_CONFIG_DIR:-$HOME/.claude}"; }

# Prints the directory of the mx install a worker loads, named by its version, or why there is none,
# and fails. An update leaves the directory of a version some worker still runs on.
harness_mx() {
    local at
    at=$(claude plugin list --json 2> /dev/null |
        jq -r '[.[] | select(.id == "mx@MaxWolf-01" and .scope == "user")][0].installPath // empty' 2> /dev/null)
    [ -d "$at" ] || { echo "\`claude plugin list --json\` names no user-scope mx@MaxWolf-01 here"; return 1; }
    echo "$at"
}

# A stale claude resolves a model alias to an older model, and hosts running only print-mode workers
# fall behind, so every spawn updates it. Locked per user, as a wave spawns side by side; a failure
# leaves the installed version.
harness_update() {
    ( flock 9; run timeout 300 claude update ) 9>>"$(dirname "$here")/claude-update.lock" >&2 ||
        echo "spawn: claude update failed; $name runs on the claude this host has" >&2
}

harness_version() { claude --version 2> /dev/null | cut -d' ' -f1; }

# What the worker inherits from this host: the project's own settings and AGENTS.md or CLAUDE.md,
# and the mx plugin its contract names skills from, which brings the plugin's hooks along. Not the
# user's settings, CLAUDE.md or output style, written for a human at a terminal in a conversation
# this worker is not in (worker-prompt.md stands in for them), nor their hooks and other plugins,
# nor an MCP server, the host's connectors and the project's `.mcp.json` alike, nor auto memory.
# The plugin is a view (run-worker.sh) because nothing of Claude Code's narrows a plugin's skills:
# `skillOverrides` skips plugin skills, a manifest's `skills` adds to the `skills/` scan, and a
# `Skill(...)` deny rule blocks a call but leaves the skill listed.
harness_prepare() {
    common=(
        --permissions "${DISPATCH_PERMISSION_MODE:-auto}"
        --model "$model"
        --effort "$effort"
        --inherit project
        --plugin "$view"
        --unwaited
        --append-system-prompt "$(cat "$prompt_file")

The Read tool reads a whole file in one call with \`allow_large: true\`.

$asking_rule"
    )
    # Print mode kills its own subagents after 600s unless this ceiling is lifted, which silently
    # truncates the code review that closes a worker's contract.
    export CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS=0
    # The models this round's turns of the session transcript answered in: a resumed session's
    # transcript opens with the rounds before it.
    transcript_before=$(transcript | wc -l)
}

# A new conversation's id, chosen here.
harness_new_session() { cat /proc/sys/kernel/random/uuid; }

# By id, never --continue: --continue means the newest conversation in this directory, which stops
# being this worker's the moment anything else runs claude here (someone attaching to try something).
harness_attempt() { # <unit> start <message-file> | <unit> resume <text>
    if [ "$2" = start ]; then
        scoped "$1" "${logged[@]}" "${common[@]}" --session "$session" < "$3"
    else
        scoped "$1" "${logged[@]}" "${common[@]}" --resume "$session" --prompt "$3"
    fi
}

# The session id the run ended on, which it began with.
harness_session() { echo "$session"; }

# The models this round's turns of the session transcript answered in, comma-separated: <model> is
# an alias the host's claude resolves, so what ran is read off the run, not the command line. `-`
# is a round no model answered, `?` one whose transcript or `jq` is missing. `<synthetic>` marks
# messages claude wrote itself (an API error).
transcript() { cat "${CLAUDE_CONFIG_DIR:-$HOME/.claude}"/projects/*/"$session".jsonl 2> /dev/null; }
harness_models() {
    local found
    command -v jq > /dev/null && transcript > /dev/null || { echo '?'; return; }
    found=$(transcript | tail -n "+$((transcript_before + 1))" |
        jq -r 'select(.type == "assistant") | .message.model // empty' |
        grep -vx '<synthetic>' | sort -u | paste -sd,)
    echo "${found:--}"
}

harness_cleanup() { :; }
