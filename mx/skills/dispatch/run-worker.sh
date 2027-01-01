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
#   DISPATCH_HARNESS          the base harness the worker runs on; required. Its
#                             adapter's <harness>_worker.sh is what runs it
#   DISPATCH_PERMISSION_MODE  the worker's permission mode, one `model-runs --permissions` takes
#   DISPATCH_EFFORT           the worker's effort for every attempt; `medium` unless set
#   DISPATCH_KIND, DISPATCH_BECAUSE   what the run is for and why it was started, as `model-runs`
#                             takes them; `make`, and `first` or, in a new conversation whose
#                             worktree holds a handoff, `handoff`, unless set
#   DISPATCH_CPU_WEIGHT       the CPUWeight of each attempt's scope; 100, every worker's
#                             equal share, unless set
#   AGENT_FILE_LIMIT          the largest file anything an attempt runs writes: a size as
#                             `numfmt --from=iec` reads one, or `unlimited`; 50G unless set.
#                             The soft limit alone, so a command raises it for itself
#                             (`ulimit -S -f unlimited`); a session started by hand has the
#                             same variable from the dotfiles' wrapper of its base harness
#   DISPATCH_PLUGIN_DIR       the mx install the worker loads by path, as the skills its
#                             skills/dispatch/worker-skills names; required, and `dispatch-ctl`
#                             resolves it on the host
#   DISPATCH_CONTEXT          the file the worker reads its ticket's context and this round's
#                             message from, which `dispatch-ctl` names; the worker inherits it
#   MODEL_RUNS_LOG            where each attempt's line goes (model-runs, staged beside
#                             this script); its own default unless set
# What differs between base harnesses is in <harness>_worker.sh; this script is what they share.
# A replacement runner (DISPATCH_RUNNER, staged as runner-<slug>) owes dispatch-ctl the same: these
# arguments and that environment; worker-prompt.md from its directory in the worker's system
# prompt, where a worker's whole contract lives; no retry once the worker has committed its report
# or a handoff; <run>.log created beside itself as it starts, then the tmux channel <run> signalled
# (`tmux wait-for -S <run>`), which the spawn waits on; <run>.session beside it, the session id
# alone, from the moment the conversation has one, which a resume reads where the runner died with no status; a worker
# with no $TMUX, a TMUX_TMPDIR of its own and JOB_TMUX_SOCKET, the socket of the pane's tmux server;
# and, as its last act, <run>.status there, one key=value line with `session=`, `report=` and
# `handoff=`, written on TERM too, with exit=stopped.
set -u

message=$1
slug=$2
model=$3
run_id=$4
resume_session=${5:-}
effort=${DISPATCH_EFFORT:-medium}
cpu_weight=${DISPATCH_CPU_WEIGHT:-100}
harness=${DISPATCH_HARNESS:-}

here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
# A run that cannot start says why on its status line, which is what the orchestrator reads.
refuse() {
    printf 'attempts=0 exit=1 report=no handoff=no session=- error=%s\n' "$1" | tee "$here/$run_id.status" >&2
    exit 1
}
prompt_file=$here/worker-prompt.md
# Without it the worker would run on no instructions at all, and silently.
[ -f "$prompt_file" ] || refuse "no worker-prompt.md beside run-worker.sh"
# Every attempt runs through it, so a run nobody logged cannot happen quietly.
model_runs=$here/model-runs
[ -f "$model_runs" ] || refuse "no model-runs beside run-worker.sh"
[ -f "$here/adapters.tar" ] || refuse "no adapters.tar beside run-worker.sh"
[ -n "$harness" ] || refuse "DISPATCH_HARNESS unset, so no base harness to run the worker on"
worker_side=$(tar -xOf "$here/adapters.tar" "adapters/$harness/${harness}_worker.sh" 2> /dev/null) ||
    refuse "no worker of $harness's in adapters.tar beside run-worker.sh"
source /dev/stdin <<< "$worker_side"
# The worker reads no user settings, so the mx plugin reaches it by path or not at all, and without
# it none of the skills its contract names exist.
plugin=${DISPATCH_PLUGIN_DIR:-}
[ -n "$plugin" ] || refuse "DISPATCH_PLUGIN_DIR unset, so no mx plugin to give the worker"
# The asking rule has its home in the session page's rules, and worker-prompt.md names it as
# appended below itself: its section, down to the next heading of its level or above.
rules=$plugin/skills/session-page/RULES.md
asking_rule=$(awk '/^## What the user decides$/ { on = 1; print; next } on && /^#{1,2} / { exit } on' "$rules" 2> /dev/null)
[ -n "$asking_rule" ] ||
    refuse "no '## What the user decides' section in $rules; is this host's mx older than the dispatcher's?"
worker_skills=$plugin/skills/dispatch/worker-skills
[ -f "$worker_skills" ] || refuse "no $worker_skills; is this host's mx older than the dispatcher's?"
# A runaway writer is killed by SIGXFSZ ("File size limit exceeded", exit 153) at this size,
# rather than fill the host's disk. Every attempt inherits it, whatever its base harness.
want=${AGENT_FILE_LIMIT:-50G}
hard=$(ulimit -H -f)
if [ "$want" = unlimited ]; then
    blocks=$hard
elif bytes=$(numfmt --from=iec -- "$want" 2> /dev/null) && [[ $bytes =~ ^[0-9]{4,18}$ ]] && [ "$bytes" -ge 1024 ]; then
    blocks=$((bytes / 1024))
    [ "$hard" = unlimited ] || [ "$blocks" -le "$hard" ] || blocks=$hard
else
    blocks=
fi
[ -n "$blocks" ] && ulimit -S -f "$blocks" 2> /dev/null ||
    refuse "AGENT_FILE_LIMIT='$want' is neither a size of 1K or more (50G, 512M, a byte count) nor 'unlimited'"
# Kept from the worker, so a `dispatch-ctl` it runs lists the host's mx for itself.
unset DISPATCH_PLUGIN_DIR
# Not beside this script, since a socket path over about a hundred bytes is refused.
tmux_dir=$(mktemp -d "${TMUX_TMPDIR:-/tmp}/dispatch-XXXXXX") || refuse "no directory for the worker's own tmux server"
# The install as the worker loads it: every file of it, linked, less the SKILL.md of each skill
# worker-skills does not name, so the worker's listing holds those skills alone while a path into
# any skill's directory still resolves.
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

# A trial's text of one skill's file. The worker is told of neither, so that nothing it writes says which it had.
tried= skill_text=
if [ -s "$here/tried-$slug" ]; then
    tried=$(jq -er '"\(.trial)=\(.side)"' "$here/tried-$slug") &&
        skill_text=$(jq -r 'select(.value and (.changes | startswith("skills/"))).changes' "$here/tried-$slug") ||
        refuse "tried-$slug beside run-worker.sh does not say which side of a trial the run is on"
fi
if [ -n "$skill_text" ]; then
    [ -f "$here/skill-$slug" ] || refuse "no skill-$slug beside run-worker.sh, the text a trial gives $skill_text"
    of=$(dirname "$skill_text")
    if [ -L "$view/$of" ]; then
        rm "$view/$of" && mkdir "$view/$of"
        find "$plugin/$of" -mindepth 1 -maxdepth 1 -exec ln -s {} "$view/$of/" \;
    fi
    ln -sf "$here/skill-$slug" "$view/$skill_text"
fi

# Empty until the run names it, for a harness that picks a new conversation's id itself.
session=${resume_session:-$(harness_new_session)}
[ -z "$session" ] || echo "$session" > "$here/$run_id.session"
# The harness's command line and whatever it needs beside it.
harness_prepare
# Where the worker records what it is doing and why it stopped. Unset outside dispatch, which is
# what makes the instruction to write it conditional rather than a path every session must know.
export DISPATCH_WORKLOG="$here/$run_id.log"
# The run every browser the worker's checks launch is tagged with, so `browsers kill` takes this
# run's and leaves another run's on the same host.
export MX_RUN=$run_id
# A spawned session, whose run ends with its turn, so its long shell calls stay blocking.
export MX_SPAWNED=1
# What the worker has to say about the ticket: its closing comment and the questions its build
# raised, committed in the agent repo, which is a repo of its own at
# `agent` inside this worktree. The orchestrator fetches that branch and imports the report into
# the ticket; this round's report being committed is what says the worker finished.
#
# This round's, not any: a resumed round starts with the round before it already committed there,
# so what the run is measured against is the blob that was there when it started. A crash before
# the worker writes anything then reads as the unfinished run it is.
committed() { git -C agent rev-parse -q --verify "HEAD:show/$slug/$1" 2> /dev/null; }
# Whether <file> is there and another than <blob>: a worker may delete the one it started with.
rewritten() { local now; now=$(committed "$1") && [ "$now" != "$2" ]; } # <file> <blob>
was_reported=$(committed report.md)
reported() { rewritten report.md "$was_reported"; }
# A worker past its context mark commits a handoff instead of a report and stops: finished for this
# round as much as a reported one, and for the orchestrator to resume or hand to a fresh worker.
# This round's, as with the report: a worker that took over from a handoff starts with it there.
was_handed_off=$(committed handoff.md)
handed_off() { rewritten handoff.md "$was_handed_off"; }
because=${DISPATCH_BECAUSE:-$(if [ -z "$resume_session" ] && [ -n "$was_handed_off" ]; then echo handoff; else echo first; fi)}
# Opened with one line from the runner, so a log holding only that line says the worker wrote
# nothing after starting, where a missing file would say it was never told about the log.
version=$(harness_version)
printf '%s runner: started %s on %s at %s effort with %s %s and mx %s (%s)\n' "$(date -u +%FT%TZ)" "$slug" \
    "$model" "$effort" "$harness" "${version:-?}" "$(basename "$plugin")" "$run_id" >> "$DISPATCH_WORKLOG"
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

# Each attempt runs in a systemd scope of its own, <run>-a<attempt>-<runner pid>, stopped when the
# attempt ends: whatever the worker started and left running (a load generator whose shell was
# killed before its `kill` line, a process that detached itself) goes with it. The scope's
# CPUWeight applies only while workers compete for the CPU, and only among this user's workers:
# a worker alone uses every core. OOMPolicy: where the kernel ends one process of it for want of memory, the
# worker goes on; systemd's default ends the whole scope. A host with no user systemd manager runs the attempt as it
# is, and the worklog says those processes outlive it.
if systemd-run --user --scope --quiet --collect -- true 2> /dev/null; then
    scoped() {
        local unit=$1; shift
        systemd-run --user --scope --quiet --collect --expand-environment=no --unit="$unit" --property=CPUWeight="$cpu_weight" --property=OOMPolicy=continue -- "$@"
    }
    unscope() { systemctl --user stop "$1.scope" 2> /dev/null; }
else
    scoped() { shift; "$@"; }
    unscope() { :; }
    printf '%s runner: no user systemd manager here, so what the worker leaves running outlives it\n' \
        "$(date -u +%FT%TZ)" >> "$DISPATCH_WORKLOG"
fi

# `dispatch-ctl stop` sends TERM to this process group: model-runs ends the worker and returns, then
# this runs, and the loop below ends the run instead of retrying it. The status line says
# `exit=stopped` and carries the session id, which is what a later resume needs. INT is the same
# event typed by hand by someone attached to the pane; untrapped it would kill this script before
# the status line, leaving a run that reads as a crash.
stopped=
trap 'stopped=1' TERM INT

# These attempts are for what a base harness's own retries leave: a crashed run, a dropped stream.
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
    logged=(bash "$model_runs" run --site worker --ticket "$slug" --mx "$plugin" --attempt "$attempt"
        --kind "${DISPATCH_KIND:-make}" --because "$because" ${tried:+--tried "$tried"})
    # A conversation that never got an id (cut off before the run named it) starts again.
    if [ "$attempt" -gt 1 ] && [ -n "$session" ]; then
        harness_attempt "$unit" resume "$resume"
    elif [ -n "$resume_session" ]; then
        harness_attempt "$unit" resume "$(cat "$message")"
    else
        harness_attempt "$unit" start "$message"
    fi
    rc=$?
    unscope "$unit"
    because=cut-off
    session=$(harness_session)
    [ -n "$stopped" ] && break
    # The report is the worker's finished signal, so a crash after it is a crash with the work done.
    reported && break
    handed_off && break
    [ "$rc" -eq 0 ] && [ -z "$has_agent_repo" ] && break
    if [ "$rc" -eq 5 ]; then # as `model-runs` says a refused prompt, which another attempt would meet as well
        printf '%s runner: attempt %s was refused before its model ran, and the pane says why\n' \
            "$(date -u +%FT%TZ)" "$attempt" >> "$DISPATCH_WORKLOG"
        break
    fi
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
harness_cleanup
# A server the worker left, where no scope ended it. Its directory stays, for a job that outlives the
# run: with TMUX_TMPDIR gone, tmux takes the default server under /tmp. TMUX_TMPDIR is unset for the kill, since a guard
# around tmux that keeps the default server alive (dotfiles' tmux-guard.sh) reads which one that is off it.
env -u TMUX_TMPDIR tmux -S "$tmux_dir/tmux-$(id -u)/default" kill-server 2> /dev/null
rm -rf "$view"
# Last act: the orchestrator's wait returns on this file, and reads off it whether the worker left
# a report to import.
printf 'attempts=%s exit=%s report=%s handoff=%s session=%s models=%s\n' \
    "$attempt" "$rc" "$(reported && echo yes || echo no)" "$(handed_off && echo yes || echo no)" "${session:--}" "$(harness_models)" \
    > "$here/$run_id.status"
