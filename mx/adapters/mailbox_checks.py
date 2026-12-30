"""What the checks of mail between jobs and sessions share: a job's `meta`, a session's record and a message."""

import contextlib
import io
import json
import os
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

import base_harness

DEAD_PID = 2**22 + 1  # past the highest pid Linux assigns
BOOT_A = "boot-aaaa"
BOOT_B = "boot-bbbb"
SESSION = "y6m6w6kymk7k779w"
CONTEXT = "ctx-1111"
SECOND_CONTEXT = "ctx-2222"


def make_meta(
    job_dir: Path,
    *,
    pid: int = DEAD_PID,
    born: str = f"{BOOT_A} 100",
    job_id: str | None = "jobid0001",
    started: str = "2026-12-27T10:00:00+00:00",
    session: str = SESSION,
    agent: dict | None = None,
    only_failure: int = 0,
    call: int = 0,
    label: str = "",
    cmd: str = "make test",
) -> Path:
    job_dir.mkdir(parents=True, exist_ok=True)
    lines = [f"pid={pid}"]
    if born is not None:
        lines.append(f"born={born}")
    if job_id is not None:
        lines.append(f"id={job_id}")
    lines += [
        f"started={started}",
        f"cwd={job_dir}",
        "awake=0",
        "waits=",
        "asks=",
        "tty=0",
        "until_stopped=0",
        f"only_failure={only_failure}",
        f"session={session}",
        f"agent={json.dumps(agent) if agent is not None else ''}",
        "unknown=",
        "origin=",
        f"call={call}",
        f"as={label}",
        f"cmd={cmd}",
    ]
    meta = job_dir / "meta"
    meta.write_text("\n".join(lines) + "\n")
    if job_id is not None:  # as the runner does; an older `job` gave its runs no id
        [name, root] = [job_dir.parent.name, job_dir.parents[1]] if job_dir.name == "prev" else [job_dir.name, job_dir.parent]
        notes_open(root, name, job_id)
    return meta


def notes_open(jobs: Path, name: str, job_id: str) -> None:
    (jobs / ".open").mkdir(exist_ok=True)
    (jobs / ".open" / f"{job_id}.{name}").touch()


@contextlib.contextmanager
def jobs_read(jobs: Path) -> Iterator[set[str]]:
    """The names of the jobs any file or directory of which is looked at or opened meanwhile."""
    found: set[str] = set()

    def note(path: object) -> None:
        with contextlib.suppress(TypeError, ValueError):
            [name, *_] = Path(os.fsdecode(path)).relative_to(jobs).parts or [""]
            found.update({name} - {"", ".open"})

    def noting(call: Callable) -> Callable:
        return lambda path, *args, **how: (note(path), call(path, *args, **how))[1]

    with pytest.MonkeyPatch.context() as mp:
        for name in ("stat", "lstat", "scandir", "listdir", "open"):
            mp.setattr(os, name, noting(getattr(os, name)))
        mp.setattr(io, "open", noting(io.open))
        yield found


def make_record(session_id: str, *contexts: str, given_up_from: str = "", held: dict | None = None, harness: str = "claude") -> dict:
    """Create a session record on disk, plus optional given-up id pointing to it."""
    rec = {
        "id": session_id,
        "code": session_id[:4],
        "names": ["work"],
        "contexts": [{"id": c, "harness": harness, "since": 1000.0, "why": "new"} for c in contexts],
        "origin": None,
        "held": held,
        "machine": {"host": base_harness.host(), "moves": 0},
        "cwd": "/tmp",
        "runs_on": {"model": "", "effort": ""},
        "context": None,
    }
    base_harness.save(rec)
    if given_up_from:
        base_harness.lead(given_up_from, session_id)
        base_harness.give(given_up_from[:4], given_up_from)
    return rec


def msg(
    msg_id: str,
    *,
    about: str = "job:build",
    body: str = "Job build ended with exit 0.",
    subject: str = "Job build ended with exit 0",
    sender: str = "job build",
    at: float = 1000.0,
    wake: bool = True,
) -> dict:
    return {"id": msg_id, "about": about, "from": sender, "subject": subject, "body": body, "at": at, "wake": wake}
