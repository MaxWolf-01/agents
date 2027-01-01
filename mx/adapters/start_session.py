"""Start an interactive session in a tmux window of its repo, on this machine or another, on the model `pick-model` gives its work:
`sessions start`."""

import json
import re
import shlex
import subprocess
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from base_harness import Opening, Tmux, began, called, host, interactive, off, records, starts
from other_machines import LOST, Run, over_ssh, sessions_on

PICK_MODEL = Path(__file__).resolve().parents[1] / "skills" / "pick-model" / "pick_model.py"
NOT_THERE = 3  # what `sessions start` exits with for NotThere
CODE_WAIT = 15  # seconds a start waits for the session's first prompt, which a dialog can hold for as long as nobody answers it


class NotStarted(Exception):
    """Why no session was started."""


class NotThere(NotStarted):
    """The machine does not answer, or lacks the directory, so that another may take the session."""


@dataclass(frozen=True)
class Place:
    """Where the work goes, by `pick-model`."""

    model: str
    effort: str
    account: str
    says: str


def start(name: str, directory: Path, prompt: str, place: Place, by: str, tmux: Tmux, brought_up: Callable[[Path], str],
          first_prompted: Callable[[int, float], dict | None]) -> list[str]:
    """Open the window, wait until the session can be written to, and say where and on what it runs and what its code is. `by` is the id of
    the session that starts it, if one does. `brought_up` brings its checkout up to date first, and says what kept it from that.
    `first_prompted` waits for the record of the session in a process."""
    window, where = slug(name), existing(directory)
    group = slug(repo(where).name)
    if not window or not group:
        raise NotStarted(f'"{name if group else where}" leaves no tmux name: give letters or digits')
    if "#" in str(where):
        raise NotStarted(f"{where}: tmux reads the # in it as a format")
    runs = tmux("has-session", "-t", f"={group}").returncode == 0
    if runs and window in tmux("list-windows", "-t", f"={group}", "-F", "#{window_name}").stdout.splitlines():
        raise NotStarted(f"{group}:{window} exists already: give the new one another name")
    behind = brought_up(where)
    opening = interactive(window, where, prompt, place.model, place.effort, place.account)
    at = ["-n", window, "-c", str(where), "-P", "-F", "#{pane_id} #{pane_pid}"]
    opened = tmux(*(["new-window", "-d", "-t", f"={group}:"] if runs else ["new-session", "-d", "-s", group]), *at, *command(opening))
    if opened.returncode:
        raise NotStarted(f"tmux: {opened.stderr.strip()}")
    pane, pid = opened.stdout.split()
    starts(int(pid), name, by)
    record = None if off() else first_prompted(int(pid), CODE_WAIT)
    if not record and began(int(pid)) is None:
        raise NotStarted(f"{opening.argv[0]} ended as it started, and its window {group}:{window} closed")
    return [f"Started {group}:{window} on {host()} in {where}. Step in from the hub, or there with: tmux switch-client -t {pane}",
            reached_by(record) if record else without_code(name, opening.warning), place.says, *([behind] if behind else [])]


def reached_by(record: dict) -> str:
    return f"It is session {called(record)}: `sessions tell --to {record['code']}` reaches it."


def without_code(name: str, warning: str) -> str:
    """Why the session has no code, and how to reach it all the same."""
    if off():
        return " ".join(filter(None, [f"It has no code, since {records() / 'off'} stops mx's records on this machine.", warning]))
    return (f"It has no code yet, since mx heard of no first prompt within {CODE_WAIT} s. {warning or 'Its window shows what holds it.'} "
            f"From its first prompt on, `sessions tell --to {shlex.quote(name)}` reaches it.")


def existing(directory: Path) -> Path:
    if not (where := directory.expanduser().resolve()).is_dir():
        raise NotThere(f"{directory} is no directory on {host()}")
    return where


def start_on(name: str, ssh: str, words: Sequence[str], prompt: str, run: Run = over_ssh) -> str:
    """What `sessions start` with these words says on the machine `name`, reached at `ssh`."""
    there = sessions_on(ssh, ["start", *words], prompt, run)
    if not there.reached:
        raise NotThere(f"{name} does not answer: {(there.err.strip().splitlines() or ['it said nothing'])[-1]}")
    if there.code == LOST:
        raise NotStarted(f"the line to {name} was lost, so the session may have started there: look for it in the hub")
    if there.code:
        raise (NotThere if there.code == NOT_THERE else NotStarted)(there.err.strip().removeprefix("nothing started: ") or f"{name} started nothing, and did not say why")
    return there.out.strip()


def reached_at(name: str, machines: Sequence[Mapping]) -> str:
    """The ssh destination of a machine that runs the user's sessions."""
    of = {one["name"]: one.get("ssh") for one in machines if one.get("sessions")}
    if not of.get(name):
        raise NotStarted(f"{name} is no machine that sessions start on; there is {', '.join(of) or host()}")
    return of[name]


def command(opening: Opening) -> list[str]:
    """What the window runs: the session itself, so that the pane's process is the session's. tmux starts a window in an
    environment of its own, and its `-e` cannot unset a variable of that one."""
    unset = [word for name, value in opening.env.items() if value is None for word in ("-u", name)]
    return ["env", *unset, *(f"{name}={value}" for name, value in opening.env.items() if value is not None), *opening.argv]


def slug(text: str) -> str:
    """`text` as a tmux name."""
    return re.sub(r"^[-_]+|-+$", "", re.sub(r"[^A-Za-z0-9_-]+", "-", text))


def repo(directory: Path) -> Path:
    """The main worktree of the repo a directory lies in; the directory itself outside one."""
    for at in (directory, *directory.parents):
        if (git := at / ".git").is_dir():
            return at
        if git.is_file():
            linked = re.search(r"^gitdir: (.*)/\.git/worktrees/[^/]+/?$", git.read_text(), re.M)
            return (at / linked[1]).resolve() if linked else at
    return directory


def picked(kind: str, model: str, effort: str, account: str, wrote: str) -> Place:
    """Where a piece of work goes."""
    given = [f"--{flag}={value}" for flag, value in (("model", model), ("account", account), ("wrote", wrote)) if value]
    done = subprocess.run([PICK_MODEL, kind, "--runs=window", *given, "--json"], capture_output=True, text=True, check=False)
    if not done.stdout:
        raise NotStarted(done.stderr.strip())
    return placed_by(json.loads(done.stdout), effort)


def placed_by(pick: dict, effort: str) -> Place:
    """The place an answer of `pick-model --json` names, at `effort` where one is given."""
    of = {standing: [name for name, one in pick["readings"].items() if one["standing"] == standing] for standing in ("full", "unread")}
    if wait := pick["wait"]:
        until = datetime.fromisoformat(wait["until"]).astimezone()
        raise NotStarted(f"nothing started: {' and '.join(of['full'])} full, and the work waits until {until:%a %d %b %H:%M}, in {wait['hours']} h")
    if not pick["model"]:
        raise NotStarted(f"nothing started: {pick['why']}")
    effort = effort or pick["effort"]
    unread = [f"What {name} has left could not be read: {pick['readings'][name]['why']}." for name in of["unread"]]
    says = f"{pick['model']} at {effort} effort on {pick['subscription']}, held by: {pick['held']}; {pick['why']}."
    return Place(pick["model"], effort, pick["account"] or "", "\n".join([says, *unread]))
