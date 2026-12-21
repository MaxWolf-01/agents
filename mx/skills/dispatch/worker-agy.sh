# agy's side of a dispatch worker, for a model agy runs (`adapters/runs-on`): the functions worker-claude.sh
# defines, which dispatch-ctl and run-worker.sh call the same way.

# agy's default permission mode runs a command outside its sandbox without asking
# (agent/research/19-agy-1-5-29-measured.md, Permissions), so a worker on agy runs with its
# permissions skipped, which only an isolated host can carry; dispatch-ctl reads `isolated` off
# ~/HOST.md, and the mode from it unless the caller set one.
harness_ready() {
    [ -n "$isolated" ] || {
        echo "~/HOST.md does not say isolated: true, and a worker on agy runs with its permissions skipped"
        return 1
    }
    [ "$mode" = bypassPermissions ] || {
        echo "a worker on agy runs with its permissions skipped, and this spawn's DISPATCH_PERMISSION_MODE is $mode"
        return 1
    }
    command -v agy > /dev/null || { echo "no agy on PATH"; return 1; }
    agy login --status > /dev/null 2>&1 || { echo "agy is not signed in; \`agy login --no-browser\` signs it in"; return 1; }
}

# agy comes from the host's packages, which a spawn does not change.
harness_update() { :; }

harness_version() { agy --version 2> /dev/null | head -1; }

# The worker's own home for agy: every entry of the user's home, linked, so its shell finds
# ~/HOST.md, its git identity and its tools where they are, less ~/.gemini/config, where the user's
# rules, plugins and hooks live, and the GEMINI.md and AGENTS.md beside it. Its config holds the mx
# view as the one plugin and the worker's agent file, whose body is agy's system prompt (agy has no
# flag for one); the conversations and the login are the user's, linked.
harness_prepare() {
    # Pinned before HOME moves, so every attempt's line lands in the one log.
    export MODEL_RUNS_LOG=${MODEL_RUNS_LOG:-$HOME/logs/agent/runs.jsonl}
    agy_home=$here/$run_id.home
    local entry config=$agy_home/.gemini/config
    mkdir -p "$config/plugins" "$config/agents"
    for entry in "$HOME"/* "$HOME"/.[!.]* "$HOME"/..?*; do
        [ -e "$entry" ] || [ -L "$entry" ] || continue
        [ "${entry##*/}" = .gemini ] || ln -s "$entry" "$agy_home/"
    done
    for entry in "$HOME"/.gemini/* "$HOME"/.gemini/.[!.]*; do
        [ -e "$entry" ] || [ -L "$entry" ] || continue
        case ${entry##*/} in
            config | GEMINI.md | AGENTS.md) ;;
            *) ln -s "$entry" "$agy_home/.gemini/" ;;
        esac
    done
    ln -s "$view" "$config/plugins/mx"
    printf -- '---\nname: dispatch-worker\ndescription: Works one dispatched ticket, unattended.\nmainAgent: true\n---\n%s\n\n%s\n' \
        "$(cat "$prompt_file")" "$asking_rule" > "$config/agents/dispatch-worker.md"
    # The lines of the model-runs log before this round's attempts, which say what it ran on.
    log_before=$(wc -l < "$MODEL_RUNS_LOG" 2> /dev/null || echo 0)
}

# agy picks a new conversation's id itself; harness_session reads it off the run.
harness_new_session() { :; }

# The prompt goes on stdin, which model-runs turns into agy's stream-json input.
harness_attempt() { # <unit> start <message-file> | <unit> resume <text>
    local resuming=()
    [ "$2" = start ] || resuming=(--conversation "$session")
    scoped "$1" env HOME="$agy_home" "${logged[@]}" agy --dangerously-skip-permissions --agent dispatch-worker \
        --model "$model" --effort "$effort" "${resuming[@]}" < <(if [ "$2" = start ]; then cat "$3"; else printf '%s\n' "$3"; fi)
}

# This round's model-runs lines of this worker: each attempt's, in the order they ran.
this_rounds_runs() {
    tail -n "+$((log_before + 1))" "$MODEL_RUNS_LOG" 2> /dev/null |
        jq -R -c --arg ticket "$slug" 'fromjson? | select(.site == "worker" and .ticket == $ticket)'
}

# The conversation's id, which model-runs logs off agy's first event: the last this round's attempts
# logged, else the one it resumed.
harness_session() {
    local named
    named=$(this_rounds_runs | jq -r '.session // empty' | tail -1)
    echo "${named:-$session}"
}

# The models this round's attempts answered in, comma-separated, as model-runs logged them: `-` is a
# round no model answered, `?` one where `jq` is missing.
harness_models() {
    local found
    command -v jq > /dev/null || { echo '?'; return; }
    found=$(this_rounds_runs | jq -r '.ran[]?' | sort -u | paste -sd,)
    echo "${found:--}"
}

harness_cleanup() { rm -rf "$agy_home"; }
