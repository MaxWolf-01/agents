#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# ///
"""Hooks: a session hears that it may hand off and where its context stands, and a /clear finds the handoff it wrote.

`start` runs on SessionStart where the context lacks its line: a new session, a /clear and a compaction. It tells a session
that a container hub shows, in a project with an agent repo, that it may hand off at any time.

`checkpoint` runs on PostToolBatch and UserPromptSubmit: it reads the session's context size off
the last assistant message in the transcript (the tokens the last request sent as its prompt) and,
the first time it stands past the first mark, asks the model to judge whether to hand off, asks again at the second, and
at the third has it do so. The marks are the base harness's (MARKS in its adapter); $MX_CONTEXT_MARK, in tokens, sets the
first in their place, with the others a quarter and a half of it further on. A context that has fallen
back under a mark said (a compaction) hears that mark again on its way back up. A dispatched
worker (DISPATCH_WORKLOG set) hears the first alone, in the note its contract acts on, since no user reads it. A print-mode session and a
subagent's tool batches hear nothing.

`ended <pid>` runs on SessionEnd with reason clear and `started <pid>` on SessionStart with source
clear, in the same Claude Code process, and under Antigravity, which has no event for a `/clear`, at
every turn's end and every start: the first records the session id that just ended under that
process's pid, the second reads it back and looks for a handoff that session
wrote in the agent repo of the working directory (`tracker root` finds it). With one there, the
fresh session is handed the handoff skill's pickup line, which names `pickup.py` by its absolute
path; with none, and a page of the session that ended, the line that has `pickup.py` go on from that page; else nothing.
<pid> is the hook shell's $PPID, which is the Claude Code process. Antigravity leaves a record behind as it
exits, so there its start time follows the pid, which a later process may be given.
pi names the session that a `/new` left itself, and its extension runs `after <session>` at the first prompt after it.

State is under $XDG_STATE_HOME/mx (~/.local/state/mx): checkpoints/<session id> holds the highest
mark said, clear/<pid> the id of the session that /clear ended, and hooks.jsonl one line per run
of any of them, with what it decided and why, so a hook that never ran reads differently
from one that ran and stayed silent.
"""

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / "session-page"), str(Path(__file__).resolve().parents[2] / "adapters")]

from base_harness import Event, context_tokens, home, marks, on_the_hub, print_mode, read, state  # noqa: E402
from session_dir import left_alone, pages_directory, session_directory  # noqa: E402

TRACKER = Path(__file__).resolve().parents[1] / "tracker" / "tracker.py"
PICKUP = Path(__file__).resolve().parent / "pickup.py"
MAY = ("This session can go on in a fresh context whenever you judge it worth it (the mx handoff skill): sooner, where a piece of work is "
       "done, its state is in files and what comes next needs little of what you hold; later, where many ends have to be tied together.")


def log(mode: str, session: str | None, **entry: object) -> None:
    state().mkdir(parents=True, exist_ok=True)
    with (state() / "hooks.jsonl").open("a") as f:
        f.write(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "hook": mode, "session_id": session, **entry}) + "\n")


def figure(tokens: int) -> str:
    return f"{tokens // 1000}k"


def checkpoint(event: Event) -> None:
    session = event.session
    if event.subagent:
        return log("checkpoint", session, decision="skip", why="subagent", agent_id=event.subagent)
    # A worker runs in print mode too, so it is told apart first.
    worker = bool(os.environ.get("DISPATCH_WORKLOG"))
    if not worker and print_mode():
        return log("checkpoint", session, decision="skip", why="unattended session")
    tokens = context_tokens(event.transcript)
    if tokens is None:
        return log("checkpoint", session, decision="quiet", why="no assistant message in the transcript")
    to_hear = marks_of(event.transcript, worker)
    seen = told_file(session)
    try:
        told = int(seen.read_text())
    except (OSError, ValueError):
        told = 0  # never told, or a record no reading can trust: the marks are unsaid again
    now, mark = heard(tokens, told, to_hear)
    if now != told:
        seen.parent.mkdir(parents=True, exist_ok=True)
        seen.write_text(str(now))
    if mark is None:
        return log("checkpoint", session, decision="quiet", tokens=tokens, told=now)
    event.answer(context=note(tokens, mark, to_hear, worker))
    log("checkpoint", session, decision="said", tokens=tokens, mark=mark, **({"worker": True} if worker else {}))


def told_file(session: str) -> Path:
    """Holds the highest mark the session was told of, 0 or no file for none."""
    return state() / "checkpoints" / session


def marks_of(transcript: Path, worker: bool) -> list[int]:
    mark = int(os.environ.get("MX_CONTEXT_MARK") or 0)
    of = [mark, mark * 5 // 4, mark * 3 // 2] if mark else [*marks(transcript)]
    return of[:1] if worker else of


def heard(tokens: int, told: int, marks: list[int]) -> tuple[int, int | None]:
    """For a session told of the mark `told` (0 for none) whose context stands at `tokens`: the mark to record as
    told, and the mark to tell it of now, or None. A context back under a mark already said (a compaction) has the
    marks above it unsaid again."""
    if tokens < told:
        told = max([m for m in marks if m <= tokens], default=0)
    mark = max([m for m in marks if told < m <= tokens], default=None)
    return mark or told, mark


def note(tokens: int, mark: int, marks: list[int], worker: bool) -> str:
    if worker:
        return (f"Context checkpoint: this worker's context stands at {figure(tokens)} tokens, past its mark "
                f"({figure(mark)}). What a worker does at its mark is in your contract, under \"Handing off\".")
    stands = f"Context checkpoint: this session's context stands at {figure(tokens)} tokens"
    first, again, due = marks
    if mark == first:
        return (f"{stands}. Judge whether to hand off (the mx handoff skill): soon, where the work in hand is done or stands in files; "
                f"go on, where it needs what you hold tied together. You are asked again at {figure(again)}; at {figure(due)} it is due.")
    if mark == again:
        return f"{stands}. Judge again whether to hand off (the mx handoff skill) or go on; at {figure(due)} it is due."
    return (f"{stands}, and its hand-off is due. Write the handoff as soon as possible, or bring the one you wrote up to date, as the mx handoff skill "
            "says, and end this turn.")


def start(event: Event) -> None:
    if why := left_alone() or ("" if on_the_hub() and hub_runs() else "no container hub"):
        return log("start", event.session, decision="skip", why=why)
    if session_directory(event.cwd, event.session) is None:
        return log("start", event.session, decision="quiet", why="no agent repo", cwd=str(event.cwd))
    event.answer(context=MAY)
    log("start", event.session, decision="said")


def hub_runs() -> bool:
    """Whether a container hub listens on this host, on the socket `container-hub --help` names."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as hub:
        hub.settimeout(1)
        try:
            hub.connect(os.path.expanduser(os.environ.get("CONTAINER_HUB_SOCKET") or "~/.local/state/container-hub/hub.sock"))
        except OSError:
            return False
    return True


def ended(event: Event, pid: str) -> None:
    record = state() / "clear" / pid
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text(event.session)
    log("ended", event.session, decision="recorded", pid=pid)


def handoffs_of(cwd: Path) -> Path | None:
    """The agent repo's handoffs directory for the project at cwd, through the one command that
    finds the agent repo; None outside any project, with the command's own words on stderr."""
    done = subprocess.run([str(TRACKER), "root"], cwd=cwd, capture_output=True, text=True)
    if done.returncode != 0:
        print(f"checkpoint.py: no agent repo found from {cwd}: {done.stderr.strip()}", file=sys.stderr)
        return None
    return Path(done.stdout.strip()).parent / "handoffs"


def frontmatter(text: str) -> set[str]:
    """The lines of a handoff's frontmatter."""
    return {line.strip() for line in text.split("---", 2)[1].splitlines()} if text.startswith("---") and text.count("---") >= 2 else set()


def continuation_of(text: str, session: str) -> bool:
    """Whether the frontmatter of a handoff's text names `session`, and is not one of the older handoffs that said they
    were a fork's, another session's to pick up."""
    return f"session: {session}" in (lines := frontmatter(text)) and "purpose: fork" not in lines


def goes_on_here(text: str) -> bool:
    """Whether a handoff says that the session which wrote it goes on from it, so that the container hub hands off with nobody asked."""
    return "goes-on: here" in frontmatter(text)


def continuation(handoffs: Path, session: str) -> Path | None:
    """The handoff `session` wrote last of those in the directory `handoffs`."""
    written = [p for p in handoffs.glob("*.md") if continuation_of(p.read_text(errors="replace"), session)]
    return max(written, key=lambda p: p.stat().st_mtime).resolve() if written else None


def started(event: Event, pid: str) -> None:
    record = state() / "clear" / pid
    if not record.exists():
        return log("started", event.session, decision="quiet", why="no session recorded for this pid", pid=pid)
    session = record.read_text().strip()
    record.unlink()
    after(event, session, "started")


def after(event: Event, session: str, mode: str = "after") -> None:
    """Hand the fresh session the continuation that `session`, which it was cleared from, wrote last, else its page."""
    if (handoffs := handoffs_of(event.cwd)) is None:
        return log(mode, event.session, decision="quiet", why="no agent repo", cwd=str(event.cwd), ended=session)
    latest = continuation(handoffs, session)
    if not (says := goes_on(session, latest)):
        return log(mode, event.session, decision="quiet", why="no handoff or page of the ended session", ended=session)
    event.answer(context=says)
    log(mode, event.session, decision="said", ended=session, **({"handoff": str(latest)} if latest else {"why": "no handoff of the ended session"}))


def goes_on(session: str, latest: Path | None) -> str:
    """What the fresh context is told of the one before it, `session`, and the handoff that one wrote last; empty where it
    left nothing to go on from."""
    if latest:  # the pickup line, as /mx:handoff gives it to the user to type
        return (f"Continue from {latest}: first run `{PICKUP} {latest}`, which prints the handoff in full, retires it "
                f"and links the session pages.")
    if not (pages_directory(home(), session) / "turns").is_dir():
        return ""
    return (f"The user cleared the context before this one, {session}, which wrote no handoff; the session goes on. First run "
            f"`{PICKUP} --after {session}`, which links the session pages and prints what that context left open.")


def main() -> None:
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    of = sys.argv[2] if len(sys.argv) > 2 else ""
    event = read(json.load(sys.stdin))
    if mode == "checkpoint":
        checkpoint(event)
    elif mode == "start":
        start(event)
    elif mode in ("ended", "started", "after") and of:
        {"ended": ended, "started": started, "after": after}[mode](event, of)
    else:
        sys.exit(f"checkpoint.py: takes start, checkpoint, ended <pid>, started <pid> or after <session>, not {sys.argv[1:]!r}")


if __name__ == "__main__":
    main()
