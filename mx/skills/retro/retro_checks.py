"""What the checks of the retro's scripts build: the period's start, a session's transcript entry by
entry, a ticket, git run as max, and the wait for what a check started."""

import json
import os
import re
import subprocess
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

from history import InMemory

SINCE = datetime(2026, 10, 5, tzinfo=UTC)
FIRST = datetime(2026, 10, 12, 2, tzinfo=UTC)


def eventually(check: Callable[[], bool], seconds: float = 120) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(0.1)
    return check()


class Transcript:
    """One session's transcript, entry by entry; written under a profile's projects directory where one is given."""

    def __init__(self, projects: Path | None, cwd: str, start: datetime, entrypoint: str = "cli") -> None:
        self.sid, self.cwd, self.at, self.entrypoint = str(uuid.uuid4()), cwd, start, entrypoint
        self.path = projects and projects / re.sub(r"[^A-Za-z0-9]", "-", cwd) / f"{self.sid}.jsonl"  # Claude Code's project name
        self.entries: list[dict] = []
        self.last: str | None = None

    def add(self, entry: dict, parent: str | None = "last") -> "Transcript":
        self.at += timedelta(minutes=1)
        me = str(uuid.uuid4())
        self.entries.append({"parentUuid": self.last if parent == "last" else parent, "isSidechain": False,
                             "uuid": me, "timestamp": self.at.isoformat().replace("+00:00", "Z"),
                             "entrypoint": self.entrypoint, "cwd": self.cwd, "sessionId": self.sid,
                             "version": "2.1.300", **entry})
        self.last = me
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text("".join(json.dumps(e, separators=(",", ":")) + "\n" for e in self.entries))  # compact, as Claude Code writes it
        return self

    def says(self, text: str, parent: str | None = "last") -> "Transcript":
        return self.add({"type": "user", "message": {"role": "user", "content": text}, "origin": {"kind": "human"}}, parent)

    def answers(self, text: str) -> "Transcript":
        return self.add({"type": "assistant", "message": {"model": "claude-opus-5-5", "role": "assistant",
                                                          "content": [{"type": "text", "text": text}]}})

    def calls(self, tool: str, inputs: dict, result: str, error: bool = False, denial: str | None = None,
              decision: dict | None = None) -> "Transcript":
        tid = f"toolu_{uuid.uuid4().hex[:12]}"
        self.add({"type": "assistant", "message": {"model": "claude-opus-5-5", "role": "assistant",
                                                   "content": [{"type": "tool_use", "id": tid, "name": tool, "input": inputs}]}})
        return self.add({"type": "user", "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": tid, "content": result, "is_error": error}]},
            **({"toolDenialKind": denial} if denial else {}), **({"permissionDecision": decision} if decision else {})})


IDENTITY = {"GIT_AUTHOR_NAME": "max", "GIT_AUTHOR_EMAIL": "max@example.org", "GIT_COMMITTER_NAME": "max",
            "GIT_COMMITTER_EMAIL": "max@example.org", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}


def git(repo: Path, *args: str) -> str:
    """What git prints, run in `repo` as max."""
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True, env={**os.environ, **IDENTITY}).stdout


def ticket(status: str, repos: tuple[str, ...] = ()) -> str:
    listed = f"repos: [{', '.join(repos)}]\n" if repos else ""
    return f"---\nstatus: {status}\npriority: 2\n{listed}---\n\n# A ticket\n"


def at(when: datetime) -> int:
    return int(when.timestamp())


def checked_out(repo: InMemory, where: Path) -> Path:
    git(repo.write(where), "reset", "-q", "--hard")
    return where


def last_logged(tmp_path: Path, repo: str = "agents") -> str:
    """The message of the run log's last line, after its time and run."""
    return (tmp_path / f"data/{repo}/runs.log").read_text().splitlines()[-1].split(" ", 2)[2]


SLOW_SUITE = ("## Findings\n\n### F1 The suite is slow\n\n- **State**: {state}\n"
              "- **History**: first seen 2026-10-05{history}\n")

# What each stage writes, keyed by the stage its prompt's first line names. It records its
# command line, one argument per line, the order the stages ran in, and what the run directory
# held when it started. Before synthesis writes, it runs $STUB_BEFORE_SYNTHESIS.
# The stage $STUB_FAILS_AT names exits 1 instead, writing nothing, as a model run that errored does.
# Synthesis writes $STUB_REPORT under the report's title, $STUB_TAKE_UPS as its take-ups, and a line of its changes
# for each open comment. With $STUB_HANG set it starts a child
# and waits on it instead, recording both pids, and takes a second to end on TERM, as a model run
# ending its work does; the child ends only by its own TERM. With $STUB_READER set, read-fresh starts
# a reader: one that records what it sees and reports (looks), or one that hangs, which the stage
# waits on (waited on) or leaves running (left). Run as `claude auto-mode config`, as
# collect runs it, it prints a config.
STUB = r"""#!/usr/bin/env bash
[ "$1" = auto-mode ] && { echo '{"allow": []}'; exit 0; }
prompt=$(cat)
if [[ $prompt = hang:* ]]; then sleep 300 & echo "$$ $!" > "$STUB_LOG/reader.tmp" && mv "$STUB_LOG/reader.tmp" "$STUB_LOG/reader.pids"; wait; fi
if [[ $prompt = look:* ]]; then ls -A "$HOME" > "$STUB_LOG/reader-saw"; ls "$HOME/agents/mx" >> "$STUB_LOG/reader-saw"; pwd >> "$STUB_LOG/reader-saw"
    echo looked > "$(sed -n 's/^Your report goes to \(.*\)\.$/\1/p' <<< "$prompt")"; echo '{"type": "result", "subtype": "success"}'; exit; fi
case "$prompt" in "### 1"*)  # read-messages, whose models sort the user's messages; every one is a plain question here
    jq -nc --argjson n "$(grep -c '^### [0-9]' <<< "$prompt")" '{type: "result", subtype: "success", result: ({m: [range($n) | {n: (. + 1), does: ["asks"], level: "none", mood: "neutral", steer: "none", again: false}]} | tojson)}'
    exit 0;; esac
stage=$(head -1 <<< "$prompt" | sed 's/.*: //')
printf '%s\n' "$@" > "$STUB_LOG/$stage.argv"
env > "$STUB_LOG/$stage.env"
echo "$stage" >> "$STUB_LOG/order"
find . -path ./prompts -prune -o -type f -print | sort > "$STUB_LOG/$stage.seen"
if [ -n "${STUB_HANG:-}" ]; then trap "sleep 1; exit 143" TERM; sleep 300 & echo "$$ $!" > "$STUB_LOG/$stage.pids.tmp" && mv "$STUB_LOG/$stage.pids.tmp" "$STUB_LOG/$stage.pids"; wait; fi
if [ "$stage" = "read fresh" ] && [ "${STUB_READER:-}" = looks ]; then
    spawn looks "look: read" --kind understand --model opus --effort low && job wait looks --deadline 300 || exit
elif [ "$stage" = "read fresh" ] && [ -n "${STUB_READER:-}" ]; then
    spawn left "hang: read" --kind understand --model opus --effort low || exit
    until [ -e "$STUB_LOG/reader.pids" ]; do sleep 0.05; done
    [ "$STUB_READER" = left ] || job wait left
fi
[ "$stage" = "${STUB_FAILS_AT:-}" ] && { echo "API Error: overloaded"; exit 1; }
case $stage in
    "read fresh") mkdir -p notes && echo "notes" > notes/git.md && for b in $(jq -r '.[].name' batches.json); do echo notes > "notes/$b.md"; done ;;
    "follow up") echo "follow-up" > follow-up.md && echo "again" > again.md ;;
    "go deep") mkdir -p deep && for f in leading-words permissions; do echo "deep" > "deep/$f.md"; done ;;
    "lens pass") mkdir -p lens-pass && for f in architecture bloat tests footguns escaped-defects; do echo "lens" > "lens-pass/$f.md"; done ;;
    "how the user prompts") echo "## Findings and candidates" > prompting/patterns.md ;;
    synthesize) eval "${STUB_BEFORE_SYNTHESIS:-}"; printf '# Workflow retro: %s\n\n%s\n' "$(basename "$PWD")" "${STUB_REPORT:-}" > report.md && echo "- F1 sharpened: seen again $(basename "$PWD")" > changes.md && printf '%s\n' "${STUB_TAKE_UPS:-[]}" > take-ups.json && { grep -o '^- C[0-9]*' previous/comments.md 2>/dev/null | sed 's/$/ read as context/' >> changes.md; true; } ;;
esac
# the end of a turn, as claude reports it
echo '{"type": "result", "subtype": "success"}'
"""
