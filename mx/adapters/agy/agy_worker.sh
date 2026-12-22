# agy's side of a dispatch worker: the functions `claude_worker.sh` says what each is for.

harness_mode() { echo skip; }

# agy's default permission mode runs a command outside its sandbox without asking
# (agent/research/19-agy-1-5-29-measured.md, Permissions), so a worker on agy runs with its
# permissions skipped, which only an isolated host can carry.
harness_ready() {
    [ -n "$isolated" ] || {
        echo "~/HOST.md does not say isolated: true, and a worker on agy runs with its permissions skipped"
        return 1
    }
    [ "$mode" = skip ] || {
        echo "a worker on agy runs with its permissions skipped, and this spawn's DISPATCH_PERMISSION_MODE is $mode, not skip"
        return 1
    }
    command -v agy > /dev/null || { echo "no agy on PATH"; return 1; }
    agy login --status > /dev/null 2>&1 || { echo "agy is not signed in; \`agy login --no-browser\` signs it in"; return 1; }
}

harness_env() { :; }

# agy copies a plugin it installs into its config, whatever its version, so the path never says one.
harness_mx() {
    local at
    at=$(agy plugin list --json 2> /dev/null | jq -r '[.[] | select(.name == "mx")][0].path // empty' 2> /dev/null)
    [ -d "$at" ] || { echo "\`agy plugin list --json\` names no mx here; \`agy plugin install <checkout of the agents repo>/mx\` installs it"; return 1; }
    echo "$at"
}

harness_mx_version() { jq -r '.version // empty' "$1/.antigravity-plugin/plugin.json" 2> /dev/null; }

# agy has no update of a plugin, only another install over it, which takes a directory. Only a new
# version is installed, as a running worker reads the one directory.
harness_update_mx() {
    (
        checkout=$(mktemp -d) && trap 'rm -rf "$checkout"' EXIT
        run timeout 300 git clone -q --depth 1 https://github.com/MaxWolf-01/agents "$checkout" || exit 1
        new=$(harness_mx_version "$checkout/mx")
        [ -n "$new" ] || { echo "the released mx carries no manifest of agy's"; exit 1; }
        had=$(harness_mx) && [ "$(harness_mx_version "$had")" = "$new" ] || run agy plugin install "$checkout/mx"
    )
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

# A resumed conversation too takes its prompt on stdin, which is agy's only way in.
harness_attempt() { # <unit> start <message-file> | <unit> resume <text>
    local resuming=()
    [ "$2" = start ] || resuming=(--resume "$session")
    scoped "$1" env HOME="$agy_home" "${logged[@]}" --permissions skip --agent dispatch-worker \
        --model "$model" --effort "$effort" "${resuming[@]}" --inherit project < <(if [ "$2" = start ]; then cat "$3"; else printf '%s\n' "$3"; fi)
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
