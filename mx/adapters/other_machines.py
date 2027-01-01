"""Run `sessions` on the user's other machines, and ask them for a session that no copy here holds yet."""

import json
import shlex
import subprocess
import tempfile
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from base_harness import copied_homes, host, machine_of, newness
from link import MARK, SSH, THERE

ALIVE = ["-oServerAliveInterval=15", "-oServerAliveCountMax=2"]  # so that a line that breaks ends the wait
LOST = 255  # ssh's own exit code, as for a line that broke
WITHIN = 20  # seconds a machine has to say whether it has a session, past which it counts as one that does not answer

Run = Callable[[list[str], str], tuple[int, str, str]]


@dataclass(frozen=True)
class Answer:
    """What `sessions` there came to; `reached` is False where it never ran, and `err` is then what ssh said."""

    reached: bool
    code: int
    out: str
    err: str


def sessions_on(ssh: str, words: Sequence[str], given: str, run: Run) -> Answer:
    """`sessions` with these words on the machine reached at `ssh`. It runs in the login shell there, for the PATH and the tmux server
    of the user's own terminals."""
    mark = MARK.decode() + "\n"
    # The mark again, past what the login shell says of its own.
    script = THERE.read_text() + f"""exec "$SHELL" -lc 'echo {MARK.decode()} >&2; echo {MARK.decode()}; exec "$0" "$@"' "$(dirname "$(readlink -f "$job")")/sessions" "$@\""""
    code, out, err = run([*SSH, *ALIVE, ssh, shlex.join(["bash", "-c", script, "sessions", *words])], given)
    _, reached, said = err.rpartition(mark)
    return Answer(bool(reached), code, out.rpartition(mark)[2], said)


def over_ssh(argv: list[str], given: str, within: float | None = None) -> tuple[int, str, str]:  # pragma: no cover: starts ssh; test_start_session_full_path.py holds it
    with tempfile.TemporaryFile("w+") as out, tempfile.TemporaryFile("w+") as err:  # no pipes: a proxy that ssh started can hold one open after ssh is gone
        try:
            code = subprocess.run(argv, input=given, stdout=out, stderr=err, text=True, timeout=within, check=False).returncode
        except subprocess.TimeoutExpired:
            code = LOST
        out.seek(0)
        err.seek(0)
        return code, out.read(), err.read()


def asked_within(argv: list[str], given: str) -> tuple[int, str, str]:  # pragma: no cover: starts ssh; test_start_session_full_path.py holds it
    return over_ssh(argv, given, WITHIN)


def that_may_hold(machines: Sequence[Mapping]) -> dict[str, str]:
    """Every login whose sessions are read here, by where ssh reaches it, with its machine's name: each one a copy is kept of, and each
    machine of the list (`hosts --help`) that runs the user's sessions, which may have no copy yet."""
    copied = {machine_of(home): home.parent.name for home in copied_homes()}
    listed = {one["ssh"]: one["name"] for one in machines if one.get("sessions") and one.get("ssh")}
    known = {name for at, name in copied.items() if at.partition("@")[0] == Path.home().name}
    return {at: name for at, name in (copied | {at: name for at, name in listed.items() if name not in known}).items() if name != host()}


def asked(which: str, machines: Sequence[Mapping], run: Run = asked_within) -> tuple[list[dict], list[str]]:
    """The sessions that `which` names on the other machines, each once and with `at`, the login that has it; and the names of the
    machines that did not say. Waits for every machine, since two may have given one code."""
    logins = that_may_hold(machines)
    with ThreadPoolExecutor(max_workers=len(logins) or 1) as pool:
        answers = dict(zip(logins, pool.map(lambda at: read(sessions_on(at, ["records", "--here", which], "", run)), logins), strict=True))
    found = [record for answer in answers.values() for record in answer or []]
    newest = {record["id"]: record for record in sorted(found, key=newness)}
    return [*newest.values()], [*dict.fromkeys(logins[at] for at, answer in answers.items() if answer is None)]


def read(answer: Answer) -> list[dict] | None:
    """The records in an answer; None where it is none, as of an mx that knows no `--here`."""
    try:
        said = json.loads(answer.out) if answer.reached and answer.code == 0 else {}
        [place] = said["places"]
        return [record | {"at": f"{place['user']}@{place['host']}"} for record in said["sessions"]]
    except (ValueError, KeyError, TypeError):
        return None
