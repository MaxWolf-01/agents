#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# ///
"""Hooks: a session hears where its context stands, and a /clear finds the handoff it wrote.

`checkpoint` runs on PostToolBatch and UserPromptSubmit: it reads the session's context size off
the last assistant message in the transcript (the tokens the last request sent as its prompt) and,
the first time it stands past a mark, says so to the model, once per mark, naming the mark by its
place (the first, the second, ...) and its figure. The marks are MX_CONTEXT_CHECKPOINTS,
comma-separated token counts, two of them unless set. A context that has fallen
back under a mark said (a compaction) hears that mark again on its way back up. A dispatched
worker (DISPATCH_WORKLOG set) has one mark of its own, MX_WORKER_CHECKPOINT,
and hears the note its contract acts on, since no user reads it. A print-mode session and a
subagent's tool batches hear nothing.

`ended <pid>` runs on SessionEnd with reason clear and `started <pid>` on SessionStart with source
clear, in the same Claude Code process, and under Antigravity, which has no event for a `/clear`, at
every turn's end and every start: the first records the session id that just ended under that
process's pid, the second reads it back and looks for a handoff that session
wrote in the agent repo of the working directory (`tracker root` finds it). With one there, the
fresh session is handed the handoff skill's pickup line, which names `pickup.py` by its absolute
path; with none, or nothing recorded, nothing.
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
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "adapters"))

from base_harness import Event, context_tokens, print_mode, read, state  # noqa: E402

TRACKER = Path(__file__).resolve().parents[1] / "tracker" / "tracker.py"
PICKUP = Path(__file__).resolve().parent / "pickup.py"
ORDINALS = ("first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth")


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
    marks = marks_of(worker)
    tokens = context_tokens(event.transcript)
    if tokens is None:
        return log("checkpoint", session, decision="quiet", why="no assistant message in the transcript")
    seen = state() / "checkpoints" / session
    try:
        told = int(seen.read_text())
    except (OSError, ValueError):
        told = 0  # never told, or a record no reading can trust: the marks are unsaid again
    now, mark = heard(tokens, told, marks)
    if now != told:
        seen.parent.mkdir(parents=True, exist_ok=True)
        seen.write_text(str(now))
    if mark is None:
        return log("checkpoint", session, decision="quiet", tokens=tokens, told=now)
    event.answer(context=note(tokens, mark, marks, worker))
    log("checkpoint", session, decision="said", tokens=tokens, mark=mark, **({"worker": True} if worker else {}))


def marks_of(worker: bool) -> list[int]:
    if worker:
        return [int(os.environ.get("MX_WORKER_CHECKPOINT", "400000"))]
    return [int(m) for m in os.environ.get("MX_CONTEXT_CHECKPOINTS", "500000,600000").split(",") if m.strip()]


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
    at = marks.index(mark)
    place = ORDINALS[at] if at < len(ORDINALS) else f"{at + 1}th"
    return (f"Context checkpoint: this session's context stands at {figure(tokens)} tokens, past the "
            f"{place} of {len(marks)} marks ({figure(mark)}; the marks are {', '.join(map(figure, marks))}). What a session does at "
            f"each mark is in the mx handoff skill.")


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


def continuation_of(text: str, session: str) -> bool:
    """Whether the frontmatter of a handoff's text names `session`, and is not one of the older handoffs that said they
    were a fork's, another session's to pick up."""
    if not text.startswith("---") or text.count("---") < 2:
        return False
    lines = {line.strip() for line in text.split("---", 2)[1].splitlines()}
    return f"session: {session}" in lines and "purpose: fork" not in lines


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
    """Hand the fresh session the continuation that `session`, which it was cleared from, wrote last."""
    cwd = event.cwd
    handoffs = handoffs_of(cwd)
    if handoffs is None or not handoffs.is_dir():
        return log(mode, event.session, decision="quiet", why="no handoffs directory", cwd=str(cwd), ended=session)
    if (latest := continuation(handoffs, session)) is None:
        return log(mode, event.session, decision="quiet", why="no handoff of the ended session", ended=session)
    # the pickup line, as /mx:handoff gives it to the user to type
    event.answer(context=f"Continue from {latest}: first run `{PICKUP} {latest}`, which prints the handoff in full, retires it "
                 f"and links the session pages.")
    log(mode, event.session, decision="said", handoff=str(latest), ended=session)


def main() -> None:
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    of = sys.argv[2] if len(sys.argv) > 2 else ""
    event = read(json.load(sys.stdin))
    if mode == "checkpoint":
        checkpoint(event)
    elif mode in ("ended", "started", "after") and of:
        {"ended": ended, "started": started, "after": after}[mode](event, of)
    else:
        sys.exit(f"checkpoint.py: takes checkpoint, ended <pid>, started <pid> or after <session>, not {sys.argv[1:]!r}")


if __name__ == "__main__":
    main()
