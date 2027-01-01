"""Starting a session: a new tmux window running its base harness, up to its registration, and the form that asks for one."""

import json
import os
import re
import select
import shlex
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Callable, Collection, NamedTuple

from ..hub_state import Kept, UNITS, key_path, read_json, write_json
from .facts import REGISTRY, RUNNING, Sources, account_of
from ..pages import agent_of, expanded
from .panes import Panes, tmux_env, unformatted


WINDOWS = "hub"
"""The tmux session the windows the hub starts sessions in go to, made where there is none."""
CHOICES = ("model", "effort", "mode")
"""What a start offers beside the base harness's own default for each, and a resume restores."""
MODEL_NAME = re.compile(r"[A-Za-z0-9._\[\]-]+")
PROJECTS_READ = 400  # the newest transcripts read for the directories they ran in

BUSY = "a start, resume, fork or release is under way; try again once it is done"
"""Why `starting` refuses."""

COLOURS = ("blue", "violet", "cyan", "rose", "olive")
"""The colours of the profiles where none is declared, in turn: those the hub tab draws."""


class Settings(NamedTuple):
    """What a base harness is started with."""

    adapter: object
    account: str
    picked: dict[str, str]
    """Each of CHOICES, empty for the base harness's own default."""


class Starts:
    """The windows the hub starts base harnesses in, each until its session registers."""

    ENV_WAIT = 20 * 60
    """Seconds a start waits for the window's shell to load the project's environment: a backstop, since nothing tells the
    hub of a hook that hangs while its shell runs. A `use nix` that builds what it pulls can take minutes."""
    START_QUEUE = 10
    """Seconds a start waits for `starting`, which the starts and resumes hold only while they talk to tmux: a start submitted
    right behind another goes ahead once that one waits on its window."""

    def __init__(self, kept: Kept, sources: Sources, panes: Panes, *, front_end, clock, start_wait: float,
                 machines: Callable[[], list[dict]], peers: Collection[str]):
        self.kept, self.sources, self.panes, self.front_end, self.clock = kept, sources, panes, front_end, clock
        self.start_wait = start_wait
        self.machines, self.peers = machines, peers
        """The machines list (`hosts --help`), as it is now, and the other hosts a start can go to through this hub."""
        self.starting = threading.Lock()  # one at a time: two resumes of one session would both find it not running
        self.launched: dict[str, tuple[str, int]] = {}
        """The tmux pane each session was last started or resumed in by the hub, with the pid of the shell it runs, where
        its base harness had not registered it within start_wait."""
        self.loading: set[str] = set()
        """The sessions whose window's shell is loading the project's environment, or whose base harness is to register it, which
        `starting` is released for."""

    def start_form(self) -> dict:
        """What the form that starts a session offers (--help, GET /api/start)."""
        last = read_json(self.kept.state / "last-start.json")
        kept = read_json(self.kept.state / "project-starts.json")
        starts = {path: self.with_harness(picked) for path, picked in kept.items() if isinstance(picked, dict)} if isinstance(kept, dict) else {}
        shown, hidden = self.profiles()
        projects = self.recent_projects()
        listed = {p["path"] for p in projects}
        # a project started here whose session has written no transcript yet
        projects += [{"path": path, "agent": bool(agent_of(Path(path))[0]), "at": picked.get("at") or 0}
                     for path, picked in starts.items() if path not in listed and os.path.isdir(path)]
        projects = sorted(({**p, **({"last": starts[p["path"]]} if p["path"] in starts else {})} for p in projects), key=lambda p: -p["at"])
        return {"projects": projects, "profiles": shown, "hidden": hidden,
                "harnesses": self.harnesses(),
                "last": self.with_harness(last) if last and isinstance(last, dict) else {}, "home": str(self.sources.home),
                "starts_on": self.starts_on()}

    def harnesses(self) -> list[dict]:
        """Each base harness the hub starts, the default first, with what it takes."""
        return [offered_by(name, adapter) for name, adapter in self.front_end.SHOWN.items()]

    def starts_on(self) -> str:
        """The host a start goes to where none is picked."""
        here = self.sources.host
        listed = self.front_end.start_place.machines_for_sessions(self.machines(), here)
        return next((name for name in listed if name == here or name in self.peers), here)

    def with_harness(self, picked: dict) -> dict:
        """What a start picked, as kept: a hub that kept no base harness started each on the one its model runs on."""
        return {"harness": self.front_end.running(str(picked.get("model") or "")).name, **picked}

    def profiles(self) -> tuple[list[dict], list[dict]]:
        """The profiles a start is offered under, the default first, and the hidden ones, as GET /api/start gives them: as
        sources.profiles_file declares them, each path resolved, a profile whose directory is no account of this host's left out; or,
        where none are declared, each account with sessions a profile, the hub's own the default."""
        try:
            declared = json.loads(self.sources.profiles_file.read_text())
            found = [{"name": name, "dir": account_of(p["dir"]), "paths": [account_of(x) for x in p["paths"]],
                      "colour": p["colour"], "default": name == declared["default"], "hidden": p["hidden"]}
                     for name, p in sorted(declared["profiles"].items()) if self.sources.is_account(p["dir"])]
        except FileNotFoundError:
            here = {account_of(a): self.front_end.at(a).label(a) for a in self.sources.accounts() if self.front_end.at(a).ACCOUNTS and self.front_end.at(a).has_run(a)}
            found = [{"name": name, "dir": a, "paths": [], "colour": COLOURS[i % len(COLOURS)],
                      "default": a == account_of(self.front_end.default().home()), "hidden": False} for i, (a, name) in enumerate(sorted(here.items()))]
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            print(f"{self.sources.profiles_file} declares no profiles the hub can read ({e!r}); the start form offers none", file=sys.stderr, flush=True)
            return [], []
        shown = sorted(({k: v for k, v in p.items() if k != "hidden"} for p in found if not p["hidden"]), key=lambda p: not p["default"])
        return shown, [{k: v for k, v in p.items() if k not in ("hidden", "default")} for p in found if p["hidden"]]

    def recent_projects(self) -> list[dict]:
        """The directories to start a session in, as the newest transcripts of sessions a person started record them,
        latest first, a checkout of a repo with an agent repo as that repo, each with when its newest transcript was
        written ("at"). A dispatched worker's session is nobody's project to start in, and a directory gone is offered no
        more."""
        found = []
        for p in (p for a in self.sources.accounts() for paths in self.front_end.at(a).transcripts(a).values() for p in paths):
            try:
                found.append((p.stat().st_mtime, p))
            except OSError:
                continue
        projects = {}
        for at, path in sorted(found, reverse=True)[:PROJECTS_READ]:
            cwd, person = self.front_end.of(path).started_in(path)
            if not person or not os.path.isdir(cwd):
                continue
            agent, _ = agent_of(Path(cwd))
            projects.setdefault(str(agent.parent) if agent else cwd, {"agent": bool(agent), "at": at})
        return [{"path": p, **a} for p, a in projects.items()]

    def start(self, body: dict) -> tuple[int, dict]:
        """Start a session on the base harness picked, else the one its model runs on, in a new tmux window, with its first
        prompt typed once it is idle, or handed over on the command line where the base harness picks the session's id at that prompt. The answer's "said" is what
        kept the project's checkout from being brought up to date first."""
        project = expanded(str(body.get("project") or ""))
        if not project.is_absolute() or not project.is_dir():
            return 400, {"error": f"{project} is no directory to start a session in" if str(project) != "." else "no project"}
        settings = self.settings(body)
        if isinstance(settings, str):
            return 400, {"error": settings}
        adapter, account, picked = settings
        prompt = body.get("prompt") or ""
        if not isinstance(prompt, str):
            return 400, {"error": "the prompt is no text"}
        if adapter.NAMES_ITS_SESSIONS and not prompt.strip():
            return 400, {"error": f"{adapter.NAME} makes a session at its first prompt, so a start on it takes one"}
        said = self.front_end.start_place.brought_up(project)
        session = str(uuid.uuid4())
        command = adapter.started(session, Path(account), picked, prompt)
        if not self.starting.acquire(timeout=self.START_QUEUE):
            return 409, {"error": BUSY}
        try:
            code, answer = self.launch(session, project.resolve(), adapter, command, prompt, str(body.get("ask") or ""), prompted=adapter.NAMES_ITS_SESSIONS)
        finally:
            self.starting.release()
        if answer.get("pane"):
            kept = {"harness": adapter.name, "account": account, **picked}
            write_json(self.kept.state / "last-start.json", kept)
            starts = read_json(self.kept.state / "project-starts.json")
            starts = starts if isinstance(starts, dict) else {}
            write_json(self.kept.state / "project-starts.json", {**starts, str(project): {**kept, "at": self.clock.time()}})
        if said and "error" in answer:
            answer["error"] += f"; {said}"
        return code, {**answer, **({"said": said} if said else {})}

    def settings(self, body: dict) -> Settings | str:
        """What a request picked, or why no base harness can be started with it."""
        picked = {k: str(body.get(k) or "") for k in CHOICES}
        if picked["model"] and not MODEL_NAME.fullmatch(picked["model"]):
            return f"{picked['model']!r} is no model name"
        harness = str(body.get("harness") or "")
        if harness and harness not in self.front_end.SHOWN:
            return f"{harness!r} is no base harness the hub starts"
        adapter = self.front_end.running(picked["model"], harness)
        account = account_of(adapter.ACCOUNTS and body.get("account") or adapter.home())
        if adapter.ACCOUNTS and not self.sources.is_account(account):
            return f"{account} is no account of this host's"
        efforts = adapter.OFFERED.get(picked["model"], adapter.EFFORTS)
        for k, allowed, on in (("effort", efforts, picked["model"] and f" on {picked['model']}"), ("mode", adapter.MODES, "")):
            if picked[k] and picked[k] not in allowed:
                return f"{picked[k]!r} is no {k} {adapter.NAME} takes{on}"
        return Settings(adapter, account, picked)

    def still_starting(self, session: str) -> str | None:
        """The pane the hub started the session in, where its base harness has not registered it, while that pane's shell still
        runs a command: the shell runs the base harness, and runs itself again once that has exited. A pane gone, or
        holding another shell (an id tmux handed out again), forgets it. A session the hub still waits on (`loading`) is
        held whether or not its shell runs a command then: direnv's hook runs builtins between its commands, and the shell
        runs none between the hook and the base harness."""
        pane, shell = self.launched.get(session, (None, 0))
        shown = self.panes.tmux("display-message", "-p", "-t", pane, "#{pane_pid}") if pane else None
        if shown and shown.returncode == 0 and shown.stdout.strip() == str(shell) and (session in self.loading or children(shell)):
            return pane
        self.launched.pop(session, None)
        return None

    def launch(self, session: str, cwd: Path, adapter, command: str, prompt: str, ask: str = "", prompted: bool = False,
               into: str = "", opened: Callable[[], None] = lambda: None) -> tuple[int, dict]:
        """Run the adapter's `command` in a new tmux window in `cwd`, or in the pane `into` in place of what runs there, which
        that ends; call `opened` once tmux has done so; and wait for the registry to name the session idle; then
        type the prompt, where there is one. A session `prompted` by the command itself has an id its base harness picks at that prompt,
        and is known by its process running in that window; `session` names the start until then. Called under `starting`,
        which it releases while the window's shell loads the project's environment and while the base harness registers:
        `still_starting` holds the session meanwhile. `ask` is the caller's name for the request, which the launch events
        carry. The window runs tmux's default shell, interactive, so its rc files, PATH and the project's .envrc apply as in a
        terminal; the base harness runs as its child, which is how tmux-save knows to save the pane as the session's resume;
        and the shell stays, a terminal, once the session ends.
        Nothing is typed before the session runs, so a prompt of the shell's own can ask in the pane, and take nothing."""
        try:
            listed = self.panes.tmux("list-sessions", "-F", "#{session_name}")
            if listed.returncode != 0:
                return 409, {"error": "no tmux server runs; start one (tms), so that its saved sessions come back first"}
            # direnv's shell hook runs before a prompt and on a cd, and `-ic` gives it neither: called here, it loads the
            # project's allowed .envrc as a terminal opened there would. The account the command sets wins over the .envrc's.
            # The pane then signals `loaded`, which tmux keeps for the hub's wait-for below where it comes first.
            loaded = f"hub-loaded-{session}"
            command = f"type _direnv_hook >/dev/null 2>&1 && _direnv_hook; {shlex.join(self.panes.tmux_server_command())} wait-for -S {loaded}; {command}"
            shell = self.panes.tmux("show-options", "-gv", "default-shell").stdout.strip() or "/bin/sh"
            made = ["-d", "-P", "-F", "#{pane_id} #{pane_pid}", "-c", unformatted(str(cwd)), "-n", unformatted(cwd.name or "/")]
            run_in = ["--", shell, "-ic", f"{command}; exec {shlex.quote(shell)} -i"]
            # A window opened by a client attached to no session takes that client's environment, which would be the
            # hub's own: run from the server's, it gets what a window opened in tmux gets.
            server = self.panes.tmux("show-environment", "-g").stdout.splitlines()
            env = dict(line.split("=", 1) for line in server if "=" in line and not line.startswith("-"))
            run = (self.panes.tmux("respawn-pane", "-k", "-t", into, "-c", unformatted(str(cwd)), *run_in, env=env) if into
                   else self.panes.tmux("new-window", "-t", f"={WINDOWS}:", *made, *run_in, env=env) if WINDOWS in listed.stdout.split("\n")
                   else self.panes.tmux("new-session", "-s", WINDOWS, "-x", "200", "-y", "50", *made, *run_in, env=env))
            if run.returncode != 0:
                return 502, {"error": f"tmux could not {f'start anything in pane {into}' if into else 'open a window'}: {run.stderr.strip()}"}
            opened()
            shown = self.panes.tmux("display-message", "-p", "-t", into, "#{pane_id} #{pane_pid}") if into else run
            if shown.returncode != 0 or not shown.stdout.strip():
                return 409, {"error": f"the shell started in tmux pane {into} exited at once, and its pane with it"}
            pane, shell_pid = shown.stdout.split()
            self.launched[session] = pane, int(shell_pid)
            self.kept.broadcast({"type": "launch", "phase": "environment", "unit": session, "ask": ask})
            self.loading.add(session)
            self.starting.release()
            try:
                why = self.environment_loaded(loaded, int(shell_pid))
                if not why:
                    self.kept.broadcast({"type": "launch", "phase": "session", "unit": session, "ask": ask})
                    entry, registering = self.registered(session, adapter, int(shell_pid) if prompted else None)
            finally:
                self.starting.acquire()
                self.loading.discard(session)
            if why == "gone":
                self.launched.pop(session, None)
                return 409, {"error": f"the shell in tmux pane {pane} exited before it had loaded the project's environment, so "
                                      f"{adapter.NAME} never started"}
            if why:
                return 409, {"error": f"the shell in tmux pane {pane} {why}; see to it there", "pane": pane}
            if not entry:
                return 409, {"error": f"{adapter.NAME} was started in tmux pane {pane}, but {registering}", "pane": pane}
            self.launched.pop(session, None)
            self.kept.disk.watch.ask(entry["session"], REGISTRY, UNITS)
            answer = {"unit": entry["session"], "view": "/u/" + key_path(entry["session"]), "pane": pane}
            if prompted or not prompt.strip():
                return 200, {**answer, "at": self.clock.time()}
            if entry.get("status") == "waiting":
                return 409, {**answer, "at": self.clock.time(),
                             "error": f"the session started blocked in its terminal ({entry.get('waiting_for') or 'waiting'}), "
                                      "so its first prompt was not typed; answer it in its pane, then send the prompt from its box"}
            typed_in, why = self.panes.pane_in(entry)
            if not typed_in:
                return 409, {**answer, "at": self.clock.time(), "error": f"the session started, but {why}; its first prompt was not typed"}
            if failed := self.panes.paste(entry, typed_in, prompt):
                return 502, {**answer, "at": self.clock.time(), "error": failed}
            return 200, {**answer, "at": self.clock.time()}
        except (OSError, subprocess.TimeoutExpired) as e:  # no tmux on PATH, or a server that does not answer
            return 502, {"error": f"tmux: {e}"}

    def environment_loaded(self, channel: str, shell: int) -> str:
        """"" once the window's shell signals `channel`, past direnv's hook; "gone" where the shell exits first, its window
        closed or the hook given up on; else why not."""
        waiter = subprocess.Popen([*self.panes.tmux_server_command(), "wait-for", channel], env=tmux_env(), stdout=subprocess.DEVNULL,
                                  stderr=subprocess.PIPE, text=True)
        fds = []
        try:
            try:
                fds.append(shell_fd := os.pidfd_open(shell))
            except ProcessLookupError:
                return "gone"
            fds.append(waiter_fd := os.pidfd_open(waiter.pid))
            ready = select.select([waiter_fd, shell_fd], [], [], self.ENV_WAIT)[0]
            if waiter_fd in ready:
                return "" if waiter.wait() == 0 else f"could not be heard from: tmux wait-for {waiter.stderr.read().strip()}"
            if shell_fd in ready:
                return "gone"
            return f"had not loaded the project's environment after {self.ENV_WAIT / 60:g} min"
        finally:
            if waiter.poll() is None:
                waiter.kill()
                waiter.wait()
            waiter.stderr.close()
            for fd in fds:
                os.close(fd)

    def registered(self, session: str, adapter, shell: int | None) -> tuple[dict | None, str]:
        """The registry entry of a session the hub started, once it names it neither at work nor starting up; else None
        and why, after start_wait seconds at most. One blocked in its terminal is returned as it is. With `shell`, the entry of
        whichever session runs under that shell, at work on the prompt it was started with."""
        deadline, seen = time.monotonic() + self.start_wait, None
        while True:
            live = self.sources.registry()
            seen = live.get(session) if shell is None else next((e for e in live.values() if shell in (e["pid"], *self.front_end.base_harness.parents(e["pid"]))), None)
            if seen and (shell is not None or seen["status"] not in ("starting", *RUNNING)):
                return seen, ""
            if time.monotonic() > deadline:
                return None, (f"the session was still {'starting' if seen['status'] == 'starting' else 'at work'} after {self.start_wait:g} s" if seen
                              else f"{adapter.NAME} had not registered the session after {self.start_wait:g} s: a prompt of the shell's or a "
                                   f"dialog of {adapter.NAME}'s own may be waiting in that pane")
            time.sleep(0.2)


def offered_by(name: str, adapter) -> dict:
    return {"id": name, "name": adapter.NAME, "accounts": adapter.ACCOUNTS,
            "models": [{"name": model, "efforts": efforts} for model, efforts in adapter.OFFERED.items()],
            "efforts": adapter.EFFORTS, "modes": adapter.MODES}


def children(pid: int) -> list[str]:
    try:
        return Path(f"/proc/{pid}/task/{pid}/children").read_text().split()
    except OSError:
        return []
