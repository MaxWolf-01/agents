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

from base_harness import Opening, Tmux, host, interactive, starts

PICK_MODEL = Path(__file__).resolve().parents[1] / "skills" / "pick-model" / "pick_model.py"
THERE = Path(__file__).resolve().parents[1] / "job" / "there.sh"
MARK = "job answers\n"  # what there.sh prints on both outputs before the command's own
SSH = ["ssh", "-T", "-a", "-oBatchMode=yes", "-oConnectTimeout=5", "-oStrictHostKeyChecking=accept-new", "-oServerAliveInterval=15", "-oServerAliveCountMax=2"]
LOST = 255  # ssh's own exit code, as for a line that broke
NOT_THERE = 3  # what `sessions start` exits with for NotThere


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


def start(name: str, directory: Path, prompt: str, place: Place, by: str, tmux: Tmux, brought_up: Callable[[Path], str]) -> list[str]:
    """Open the window, and say where and on what the session runs. `by` is the id of the session that starts it, if one does.
    `brought_up` brings its checkout up to date first, and says what kept it from that."""
    window, where = slug(name), there(directory)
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
    if by:
        starts(int(pid), by)
    return [f"Started {group}:{window} on {host()} in {where}. Step in from the hub, or there with: tmux switch-client -t {pane}", place.says,
            *filter(None, [behind, opening.warning])]


def there(directory: Path) -> Path:
    if not (where := directory.expanduser().resolve()).is_dir():
        raise NotThere(f"{directory} is no directory on {host()}")
    return where


def elsewhere(name: str, ssh: str, words: Sequence[str], prompt: str, run: Callable[..., subprocess.CompletedProcess] = subprocess.run) -> str:
    """What `sessions start` with these words says on the machine `name`, reached at `ssh`. It runs in the login shell there, for the PATH
    and the tmux server of the user's own terminals."""
    script = THERE.read_text() + """exec "$SHELL" -lc 'exec "$0" "$@"' "$(dirname "$(readlink -f "$job")")/sessions" start "$@\""""
    done = run([*SSH, ssh, shlex.join(["bash", "-c", script, "sessions", *words])], input=prompt, capture_output=True, text=True, check=False)
    _, reached, said = done.stderr.partition(MARK)
    if not reached:
        raise NotThere(f"{name} does not answer: {(done.stderr.strip().splitlines() or ['it said nothing'])[-1]}")
    if done.returncode == LOST:
        raise NotStarted(f"the line to {name} was lost, so the session may have started there: look for it in the hub")
    if done.returncode:
        raise (NotThere if done.returncode == NOT_THERE else NotStarted)(said.strip().removeprefix("nothing started: ") or f"{name} started nothing, and did not say why")
    return done.stdout.partition(MARK)[2].strip()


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
