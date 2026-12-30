"""Start an interactive session in a tmux window of its repo, on the model `pick-model` gives its work: `sessions start`."""

import json
import re
import subprocess
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from base_harness import Opening, Tmux, interactive, starts

PICK_MODEL = Path(__file__).resolve().parents[1] / "skills" / "pick-model" / "pick_model.py"


class NotStarted(Exception):
    """Why no session was started."""


@dataclass(frozen=True)
class Place:
    """Where the work goes, by `pick-model`."""

    model: str
    effort: str
    account: str
    says: str


def start(name: str, directory: Path, prompt: str, place: Place, by: str, tmux: Tmux) -> list[str]:
    """Open the window, and say where and on what the session runs. `by` is the id of the session that starts it, if one does."""
    window, where = slug(name), directory.expanduser().resolve()
    group = slug(repo(where).name)
    if not window or not group:
        raise NotStarted(f'"{name if group else where}" leaves no tmux name: give letters or digits')
    if not where.is_dir():
        raise NotStarted(f"{directory} is no directory")
    if "#" in str(where):
        raise NotStarted(f"{where}: tmux reads the # in it as a format")
    runs = tmux("has-session", "-t", f"={group}").returncode == 0
    if runs and window in tmux("list-windows", "-t", f"={group}", "-F", "#{window_name}").stdout.splitlines():
        raise NotStarted(f"{group}:{window} exists already: give the new one another name")
    opening = interactive(window, where, prompt, place.model, place.effort, place.account)
    at = ["-n", window, "-c", str(where), "-P", "-F", "#{pane_id} #{pane_pid}"]
    opened = tmux(*(["new-window", "-d", "-t", f"={group}:"] if runs else ["new-session", "-d", "-s", group]), *at, *command(opening))
    if opened.returncode:
        raise NotStarted(f"tmux: {opened.stderr.strip()}")
    pane, pid = opened.stdout.split()
    if by:
        starts(int(pid), by)
    return [f"Started {group}:{window} in {where}. Step in with: tmux switch-client -t {pane}", place.says, *filter(None, [opening.warning])]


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
