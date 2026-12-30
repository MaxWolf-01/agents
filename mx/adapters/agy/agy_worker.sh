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
    harness_takes_mode || return 1
    command -v agy > /dev/null || { echo "no agy on PATH"; return 1; }
    agy login --status > /dev/null 2>&1 || { echo "agy is not signed in; \`agy login --no-browser\` signs it in"; return 1; }
}

harness_takes_mode() {
    [ "$mode" = skip ] || {
        echo "a worker on agy runs with its permissions skipped, and this spawn's DISPATCH_PERMISSION_MODE is $mode, not skip"
        return 1
    }
}

harness_env() { :; }

# agy keeps one copy of a plugin and an install replaces it, so a worker loads a copy of its own version's, which no
# later install changes.
harness_mx() {
    local version at copy part
    IFS=$'\t' read -r version at < <(agy plugin list --json 2> /dev/null | jq -r '.[] | select(.name == "mx") | [.version, .path] | @tsv' 2> /dev/null)
    [ -d "${at:-}" ] || { echo "\`agy plugin list --json\` names no mx here; \`agy plugin install <checkout of the agents repo>/mx\` installs it"; return 1; }
    copy=$(dirname "$here")/mx-agy/$version
    if [ ! -d "$copy" ]; then
        mkdir -p "${copy%/*}" && part=$(mktemp -d "$copy.XXXXXX") && cp -r "$at/." "$part" && mv "$part" "$copy" ||
            { echo "could not copy $at to $copy"; return 1; }
    fi
    echo "$copy"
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
    # Pinned in this shell without exporting MODEL_RUNS_LOG into the worker: linking ~/logs into
    # agy_home lets model-runs use its default path for this worker's attempts and any run it starts.
    runs_log=${MODEL_RUNS_LOG:-$HOME/logs/agent/runs.jsonl}
    [ -n "${MODEL_RUNS_LOG:-}" ] || mkdir -p "$HOME/logs"
    # agy puts none of a plugin's commands on PATH, and the hook that writes `Session:` on a commit asks mx which
    # session it is in (dotfiles' git/hooks/claude-session-trailer).
    export MX_ADAPTERS=$view/adapters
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
    # An agent file with no tools list gets agy's chat set (read_file, search_web, ...), no shell and no file writes;
    # the list gives it the file and shell tools and web search, and none of agy's own subagents, messages, tasks or
    # schedules, which mx's own primitives do.
    printf -- '---\nname: dispatch-worker\ndescription: Works one dispatched ticket, unattended.\nmainAgent: true\ntools: [%s]\n---\n%s\n\n%s\n' \
        "read_file, write_file, edit_file, run_command, search_web" \
        "$(cat "$prompt_file")" "$asking_rule" > "$config/agents/dispatch-worker.md"
    jq -n --arg into "$here/$run_id.session" '{session: {PreInvocation: [{type: "command", timeout: 10,
        command: "id=$(jq -r .rootConversationId) && echo \"$id\" > \($into | @sh)"}]}}' > "$config/hooks.json"
    # The lines of the model-runs log before this round's attempts, which say what it ran on.
    log_before=$(wc -l < "$runs_log" 2> /dev/null || echo 0)
}

# agy picks a new conversation's id itself: the hook harness_prepare writes records it as the conversation starts,
# and harness_session reads it off the run once an attempt has ended.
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
    tail -n "+$((log_before + 1))" "$runs_log" 2> /dev/null |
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
