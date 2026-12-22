#!/usr/bin/env bash
# Run one dispatch worker in this pane, resuming it after a crash or an early stop, then leave a
# status line.
# Usage: run-worker.sh <message-file> <slug> <model> <run> [session-id]
#   message-file  the ticket message, or resume guidance; sent on the first attempt only
#   slug          the ticket this worker holds: its report is agent/show/<slug>/report.md, and
#                 a handoff it writes instead agent/show/<slug>/handoff.md, committed in the
#                 agent repo this pane's worktree holds at `agent`
#   run           id of this run, unique; names <run>.{status,log,session} beside this script, and
#                 <run>.plugin, the worker's view of the mx install, there while the run lasts
#   session-id    resume this conversation instead of starting a new one
# TERM (from `dispatch-ctl stop`) and INT (a Ctrl-C in the pane) end the run: the status line then
# reads `exit=stopped`.
# Env:
#   DISPATCH_PERMISSION_MODE  claude --permission-mode for every attempt; `auto` unless the
#                             worker host isolates workers itself (then `bypassPermissions`)
#   DISPATCH_EFFORT           claude --effort for every attempt; `medium` unless set
#   DISPATCH_CPU_WEIGHT       the CPUWeight of each attempt's scope; 100, every worker's
#                             equal share, unless set
#   DISPATCH_PLUGIN_DIR       the mx install the worker loads by --plugin-dir, as the skills its
#                             skills/dispatch/worker-skills names; required, and `dispatch-ctl`
#                             resolves it on the host
#   DISPATCH_CONTEXT          the file the worker reads its ticket's context and this round's
#                             message from, which `dispatch-ctl` names; the worker inherits it
#   MODEL_RUNS_LOG            where each attempt's line goes (model-runs, staged beside
#                             this script); its own default unless set
# A replacement runner (DISPATCH_RUNNER, staged as runner-<slug>) owes dispatch-ctl the same: these
# arguments and that environment; worker-prompt.md from its directory in the worker's system
# prompt, where a worker's whole contract lives; no retry once the worker has committed its report
# or a handoff; <run>.log created beside itself as it starts, then the tmux channel <run> signalled
# (`tmux wait-for -S <run>`), which the spawn waits on; <run>.session beside it, the session id
# alone, before the worker starts, which a resume reads where the runner died with no status; a worker
# with no $TMUX, a TMUX_TMPDIR of its own and JOB_TMUX_SOCKET, the socket of the pane's tmux server;
# and, as its last act, <run>.status there, one key=value line with `session=`, `report=` and
# `handoff=`, written on TERM too, with exit=stopped.
set -u

message=$1
slug=$2
model=$3
run_id=$4
resume_session=${5:-}
permission_mode=${DISPATCH_PERMISSION_MODE:-auto}
effort=${DISPATCH_EFFORT:-medium}
cpu_weight=${DISPATCH_CPU_WEIGHT:-100}

here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
prompt_file=$here/worker-prompt.md
if [ ! -f "$prompt_file" ]; then
    # Without it the worker would run on no instructions at all, and silently.
    printf 'attempts=0 exit=1 report=no handoff=no session=- error=%s\n' \
        "no worker-prompt.md beside run-worker.sh" | tee "$here/$run_id.status" >&2
    exit 1
fi
# Every attempt runs through it, so a run nobody logged cannot happen quietly.
model_runs=$here/model-runs
if [ ! -f "$model_runs" ]; then
    printf 'attempts=0 exit=1 report=no handoff=no session=- error=%s\n' \
        "no model-runs beside run-worker.sh" | tee "$here/$run_id.status" >&2
    exit 1
fi
# The worker reads no user settings, so the mx plugin reaches it by path or not at all, and without
# it none of the skills its contract names exist.
plugin=${DISPATCH_PLUGIN_DIR:-}
if [ -z "$plugin" ]; then
    printf 'attempts=0 exit=1 report=no handoff=no session=- error=%s\n' \
        "DISPATCH_PLUGIN_DIR unset, so no mx plugin to give the worker" | tee "$here/$run_id.status" >&2
    exit 1
fi
# The asking rule has its home in the session page's rules, and worker-prompt.md names it as
# appended below itself: its section, down to the next heading of its level or above.
rules=$plugin/skills/session-page/RULES.md
asking_rule=$(awk '/^## What the user decides$/ { on = 1; print; next } on && /^#{1,2} / { exit } on' "$rules" 2> /dev/null)
if [ -z "$asking_rule" ]; then
    printf 'attempts=0 exit=1 report=no handoff=no session=- error=%s\n' \
        "no '## What the user decides' section in $rules; is this host's mx older than the dispatcher's?" | tee "$here/$run_id.status" >&2
    exit 1
fi
worker_skills=$plugin/skills/dispatch/worker-skills
if [ ! -f "$worker_skills" ]; then
    printf 'attempts=0 exit=1 report=no handoff=no session=- error=%s\n' \
        "no $worker_skills; is this host's mx older than the dispatcher's?" | tee "$here/$run_id.status" >&2
    exit 1
fi
# Kept from the worker, so a `dispatch-ctl` it runs lists the host's mx for itself.
unset DISPATCH_PLUGIN_DIR
# Not beside this script, since a socket path over about a hundred bytes is refused.
if ! tmux_dir=$(mktemp -d "${TMUX_TMPDIR:-/tmp}/dispatch-XXXXXX"); then
    printf 'attempts=0 exit=1 report=no handoff=no session=- error=%s\n' \
        "no directory for the worker's own tmux server" | tee "$here/$run_id.status" >&2
    exit 1
fi
# The install as the worker loads it: every file of it, linked, less the SKILL.md of each skill
# worker-skills does not name, so the worker's listing holds those skills alone while a path into
# any skill's directory still resolves. Claude Code can narrow a plugin's skills no other way:
# `skillOverrides` skips plugin skills, a manifest's `skills` adds to the `skills/` scan, and a
# `Skill(...)` deny rule blocks a call but leaves the skill listed.
view=$here/$run_id.plugin
mkdir -p "$view/skills"
find "$plugin" -mindepth 1 -maxdepth 1 ! -name skills -exec ln -s {} "$view/" \;
for skill in "$plugin"/skills/*/; do
    skill=${skill%/} name=${skill##*/}
    if grep -qx "$name" "$worker_skills"; then
        ln -s "$skill" "$view/skills/$name"
    else
        mkdir "$view/skills/$name"
        find "$skill" -mindepth 1 -maxdepth 1 ! -name SKILL.md -exec ln -s {} "$view/skills/$name/" \;
    fi
done

# By id, never --continue: --continue means the newest conversation in this
# directory, which stops being this worker's the moment anything else runs
# claude here (someone attaching to try something).
session=${resume_session:-$(cat /proc/sys/kernel/random/uuid)}
echo "$session" > "$here/$run_id.session"
# Print mode kills its own subagents after 600s unless this ceiling is lifted, which silently
# truncates the code review that closes a worker's contract.
export CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS=0
# Where the worker records what it is doing and why it stopped. Unset outside dispatch, which is
# what makes the instruction to write it conditional rather than a path every session must know.
export DISPATCH_WORKLOG="$here/$run_id.log"
# The run every browser the worker's checks launch is tagged with, so `browsers kill` takes this
# run's and leaves another run's on the same host.
export MX_RUN=$run_id
# What the worker has to say about the ticket: its closing comment and the questions its build
# raised, committed in the agent repo, which is a repo of its own at
# `agent` inside this worktree. The orchestrator fetches that branch and imports the report into
# the ticket; this round's report being committed is what says the worker finished.
#
# This round's, not any: a resumed round starts with the round before it already committed there,
# so what the run is measured against is the blob that was there when it started. A crash before
# the worker writes anything then reads as the unfinished run it is.
was_reported=$(git -C agent rev-parse -q --verify "HEAD:show/$slug/report.md" 2> /dev/null)
reported() { [ "$(git -C agent rev-parse -q --verify "HEAD:show/$slug/report.md" 2> /dev/null)" != "$was_reported" ]; }
# A worker past its context mark commits a handoff instead of a report and stops: finished for this
# round as much as a reported one, and for the orchestrator to resume or hand to a fresh worker.
# This round's, as with the report: a worker that took over from a handoff starts with it there.
was_handed_off=$(git -C agent rev-parse -q --verify "HEAD:show/$slug/handoff.md" 2> /dev/null)
handed_off() { [ "$(git -C agent rev-parse -q --verify "HEAD:show/$slug/handoff.md" 2> /dev/null)" != "$was_handed_off" ]; }
# The models this round's turns of the session transcript answered in, comma-separated: <model> is
# an alias the host's claude resolves, so what ran is read off the run, not the command line. `-`
# is a round no model answered, `?` one whose transcript or `jq` is missing. This round's, as with
# the report: a resumed session's transcript opens with the rounds before it. `<synthetic>` marks
# messages claude wrote itself (an API error).
transcript() { cat "${CLAUDE_CONFIG_DIR:-$HOME/.claude}"/projects/*/"$session".jsonl 2> /dev/null; }
transcript_before=$(transcript | wc -l)
models() {
    local found
    command -v jq > /dev/null && transcript > /dev/null || { echo '?'; return; }
    found=$(transcript | tail -n "+$((transcript_before + 1))" |
        jq -r 'select(.type == "assistant") | .message.model // empty' |
        grep -vx '<synthetic>' | sort -u | paste -sd,)
    echo "${found:--}"
}
# Opened with one line from the runner, so a log holding only that line says the worker wrote
# nothing after starting, where a missing file would say it was never told about the log.
claude_version=$(claude --version 2> /dev/null | cut -d' ' -f1)
printf '%s runner: started %s on %s at %s effort with claude %s and mx %s (%s)\n' "$(date -u +%FT%TZ)" "$slug" \
    "$model" "$effort" "${claude_version:-?}" "$(basename "$plugin")" "$run_id" >> "$DISPATCH_WORKLOG"
if [ -n "${TMUX:-}" ]; then
    tmux wait-for -S "$run_id"
    # Where `job` starts the worker's jobs, for the user to find and attach to.
    export JOB_TMUX_SOCKET=${TMUX%%,*}
fi
# The worker's own tmux commands go to a server of its own, so that a `kill-server` ends no other
# worker: $TMUX beats TMUX_TMPDIR, and unset alone it leaves tmux the host's default server.
export TMUX_TMPDIR=$tmux_dir
unset TMUX TMUX_PANE
# Said once, here: without that repo the worker has nowhere to commit a report, so every attempt
# would end in `report=no` with nothing saying why.
has_agent_repo=1
git -C agent rev-parse --git-dir > /dev/null 2>&1 || {
    has_agent_repo=
    printf '%s runner: no agent repo at %s/agent, so no report of this run can be committed\n' \
        "$(date -u +%FT%TZ)" "$PWD" >> "$DISPATCH_WORKLOG"
}

# What the worker inherits from this host: the project's own settings and AGENTS.md or CLAUDE.md,
# and the mx plugin its contract names skills from, which brings the plugin's hooks along. Not the
# user's settings, CLAUDE.md or output style, written for a human at a terminal in a conversation
# this worker is not in (worker-prompt.md stands in for them), nor their hooks and other plugins,
# nor an MCP server, the host's connectors and the project's `.mcp.json` alike, nor auto memory.
common=(
    -p
    --permission-mode "$permission_mode"
    --model "$model"
    --effort "$effort"
    --setting-sources project
    --strict-mcp-config
    --plugin-dir "$view"
    --settings '{"autoMemoryEnabled": false}'
    --append-system-prompt "$(cat "$prompt_file")

$asking_rule"
)

# Each attempt runs in a systemd scope of its own, <run>-a<attempt>-<runner pid>, stopped when the
# attempt ends: whatever the worker started and left running (a load generator whose shell was
# killed before its `kill` line, a process that detached itself) goes with it. The scope's
# CPUWeight applies only while workers compete for the CPU, and only among this user's workers:
# a worker alone uses every core. A host with no user systemd manager runs the attempt as it is,
# and the worklog says those processes outlive it.
if systemd-run --user --scope --quiet --collect -- true 2> /dev/null; then
    scoped() {
        local unit=$1; shift
        systemd-run --user --scope --quiet --collect --unit="$unit" --property=CPUWeight="$cpu_weight" -- "$@"
    }
    unscope() { systemctl --user stop "$1.scope" 2> /dev/null; }
else
    scoped() { shift; "$@"; }
    unscope() { :; }
    printf '%s runner: no user systemd manager here, so what the worker leaves running outlives it\n' \
        "$(date -u +%FT%TZ)" >> "$DISPATCH_WORKLOG"
fi

# `dispatch-ctl stop` sends TERM to this process group: claude dies with it and returns, then
# this runs, and the loop below ends the run instead of retrying it. The status line says
# `exit=stopped` and carries the session id, which is what a later resume needs. INT is the same
# event typed by hand by someone attached to the pane; untrapped it would kill this script before
# the status line, leaving a run that reads as a crash.
stopped=
trap 'stopped=1' TERM INT

# claude -p already retries a transient API error internally (~13 requests over ~13 min) before
# exiting nonzero, so these attempts are for what survives that: a crashed run, a dropped stream.
# They are also for an early stop: a clean exit before this round's report, which is a worker that
# ended its turn to wait on something it started, since in print mode the turn's end is the run's.
# The ticket's own status cannot say this: it stays `claimed` until the orchestrator imports the
# report. A worker stopped on a blocker exits the same way, which the runner cannot tell from the
# outside, so it resumes one clean exit and takes a second as the worker's own stop. A worktree with
# no agent repo can never report, so there a clean exit ends the run.
max_attempts=3
early_stop="Your session ended before this round's report was committed, so the run stopped before it finished. If you ended your turn to wait on something you started, the opening of your instructions says how to wait on it within the turn: do that and carry on to the report. If you stopped on a blocker the worklog records, stop again."
resume=continue
early_stopped=
for attempt in $(seq 1 $max_attempts); do
    unit=$run_id-a$attempt-$$
    logged=(bash "$model_runs" run --site worker --ticket "$slug" --attempt "$attempt" --)
    if [ "$attempt" -gt 1 ]; then
        scoped "$unit" "${logged[@]}" claude "${common[@]}" --resume "$session" "$resume"
    elif [ -n "$resume_session" ]; then
        scoped "$unit" "${logged[@]}" claude "${common[@]}" --resume "$session" "$(cat "$message")"
    else
        scoped "$unit" "${logged[@]}" claude "${common[@]}" --session-id "$session" < "$message"
    fi
    rc=$?
    unscope "$unit"
    [ -n "$stopped" ] && break
    # The report is the worker's finished signal, so a crash after it is a crash with the work done.
    reported && break
    handed_off && break
    [ "$rc" -eq 0 ] && [ -z "$has_agent_repo" ] && break
    if [ "$rc" -eq 0 ] && [ -n "$early_stopped" ]; then
        printf '%s runner: attempt %s exited 0 with no report again, taken as the worker'"'"'s own stop\n' \
            "$(date -u +%FT%TZ)" "$attempt" >> "$DISPATCH_WORKLOG"
        break
    fi
    if [ "$rc" -eq 0 ]; then kind="an early stop" resume=$early_stop backoff=0 early_stopped=1
    else kind="a crash" resume=continue backoff=$((attempt * 30)); fi
    if [ "$attempt" -eq "$max_attempts" ]; then
        printf '%s runner: attempt %s exited %s with no report, %s, and was the last\n' \
            "$(date -u +%FT%TZ)" "$attempt" "$rc" "$kind" >> "$DISPATCH_WORKLOG"
        break
    fi

    printf '%s runner: attempt %s exited %s with no report, %s; resuming in %ss\n' \
        "$(date -u +%FT%TZ)" "$attempt" "$rc" "$kind" "$backoff" | tee -a "$DISPATCH_WORKLOG"
    sleep "$backoff"
    # A TERM that lands here ends the sleep, and must end the run too.
    [ -n "$stopped" ] && break
done

[ -n "$stopped" ] && rc=stopped
# A server the worker left, where no scope ended it. Its directory stays, for a job that outlives the
# run: with TMUX_TMPDIR gone, tmux takes the default server under /tmp. TMUX_TMPDIR is unset for the kill, since a guard
# around tmux that keeps the default server alive (dotfiles' tmux-guard.sh) reads which one that is off it.
env -u TMUX_TMPDIR tmux -S "$tmux_dir/tmux-$(id -u)/default" kill-server 2> /dev/null
rm -rf "$view"
# Last act: the orchestrator's wait returns on this file, and reads off it whether the worker left
# a report to import.
printf 'attempts=%s exit=%s report=%s handoff=%s session=%s models=%s\n' \
    "$attempt" "$rc" "$(reported && echo yes || echo no)" "$(handed_off && echo yes || echo no)" "$session" "$(models)" \
    > "$here/$run_id.status"
