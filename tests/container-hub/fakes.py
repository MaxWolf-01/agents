"""A container hub made in a test's process, the clock it reads there, and the world it reads: a scratch HOME of repos,
tickets, sessions and pages.

A hub reads HOME once, as it is made, so a test moves HOME before it makes one.
One made anew on the same state is the hub restarted, as far as what it keeps on disk goes: the script's own start-up (each unit's opened pages served again) runs only in a hub process.
"""

import atexit
import contextlib
import http.client
import importlib.machinery
import itertools
import json
import os
import re
import select
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import weakref
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING
from unittest.mock import patch

from check import BIN, PATIENCE, uv_homes  # tests/ is on sys.path in every test that imports this

MX = BIN.parent
ADAPTERS = str(MX / "adapters")
sys.path[:0] = [ADAPTERS, str(MX)]
import base_harness  # noqa: E402
import operation_record  # noqa: E402

READER = MX / "skills/session-page/session_page.py"
"""The session page's reader, which the hub loads."""


def compiled_once(compile_source):
    """A loader's source_to_code, compiled once per source text. A test makes the hub anew for every restart it
    plays, and each hub loads diffview and mx's adapters: compiled every time, that was most of
    a property's run. The hub writes no bytecode, so nothing else would keep them."""
    codes = {}

    def source_to_code(self, data, path, *args, **kwargs):
        key = (bytes(data), str(path))
        if key not in codes:
            codes[key] = compile_source(self, data, path, *args, **kwargs)
        return codes[key]

    return source_to_code


if TYPE_CHECKING:
    import forked
    from hub import server

importlib.machinery.SourceFileLoader.source_to_code = compiled_once(importlib.machinery.SourceFileLoader.source_to_code)

TICKET = "---\nstatus: {status}\n{parent}priority: 2\nsize: S\n---\n\n# {title}\n\n## Brief\n\n{brief}\n\n## Acceptance criteria\n\n## Comments\n"


class Clock:
    """The hub's `time`: the wall-clock time is the test's to set, and the rest is `time` as it is, so the hub's
    waits still wait."""

    def __init__(self, now: float):
        self.now = now

    def time(self) -> float:
        return self.now

    def tick(self, seconds: float = 1) -> float:
        self.now += seconds
        return self.now

    def __getattr__(self, name: str):
        return getattr(time, name)


SETTINGS = {"url": "http://127.0.0.1:18377", "tailnet": "", "port": None, "host": "", "peers": {}, "tmux_socket": None,
            "clear_wait": 30.0, "start_wait": 30.0, "keepalive": 15.0, "pull": "", "agent_hours": "", "sort_purposes": "", "judgments": None, "rank": "",
            "lifelog": (), "drain": (), "review": False}


def load(clock: Clock, state: Path, **settings) -> "server.Hub":
    """A hub on `clock`, keeping its units under `state`, made from these settings over a hub's that reaches no peer and pulls nothing.
    Its reads wait on the child processes they ask (Behind.waits), since a check reads right after the write it checks; latency.test's do not.
    It counts no agent hours, which a clock moved on would ask for at every hour."""
    from hub.mx_programs import load_programs
    from hub.server import Hub, Settings  # which a check that starts a hub's process alone has no packages for

    hub = Hub(Settings(**{**SETTINGS, "copies": Path.home() / ".local/share/session-copies", **settings, "state": state}),
              load_programs(), SimpleNamespace(files=(), changed=lambda: False), clock)
    hub.disk.behind.waits = True
    weakref.finalize(hub.disk.behind, os.close, hub.disk.behind.wake)
    hub.sources.read_agent_hours = lambda: None
    return hub


def ticket_text(slug: str, status: str = "open", parent: str | None = None, title: str | None = None,
                brief: str | None = None) -> str:
    """A ticket file in the shape the tracker reads, titled by its slug unless given a title."""
    return TICKET.format(status=status, parent=f"parent: {parent}\n" if parent else "", title=title or slug,
                         brief=brief or f"{slug}.")


def ticket(agent: Path, slug: str, status: str = "open", parent: str | None = None) -> None:
    (agent / "tickets" / f"{slug}.md").write_text(ticket_text(slug, status, parent))


uv_dirs = cache(uv_homes)


def moved(home: Path, **extra: str) -> dict[str, str]:
    """This environment with HOME moved, no session or dispatched run of its own, no tmux server, and no git or XDG
    configuration of the user's: a global commit hook would stamp the fixture's commits with this run's session, and
    the hub takes a process whose environment names a DISPATCH_WORKLOG for a dispatched worker's. This checkout's
    commands come first on its PATH."""
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("CLAUDE", "ANTIGRAVITY", "MX_", "GIT_", "XDG_", "CONTAINER_HUB", "TMUX", "JOB_", "DISPATCH_"))}
    return {**env, "HOME": str(home), "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "PATH": f"{BIN}:{env['PATH']}", **extra}


@cache
def outside_tmux() -> int:
    """The pid of a process no pane started, wherever this test runs."""
    held.append(subprocess.Popen(["cat"], stdin=subprocess.PIPE, env={"PATH": os.environ["PATH"]}))
    return held[-1].pid


held = []
"""Processes that end with the test, which holds their stdin."""


def scrubbed(home: Path, **extra: str) -> dict[str, str]:
    """`moved`, for what starts the scripts under it, each by uv."""
    return {**moved(home), **{k: v for k, v in uv_dirs().items() if v}, **extra}


def own_bin(plugin: Path, *names: str) -> Path:
    """A bin/ of its own at `plugin`, holding these scripts of mx/bin/ to edit, with mx's adapters, skills, `unfinished`, the hub's modules and those of diffview's page beside it."""
    (plugin / "bin").mkdir(parents=True)
    (plugin / "adapters").symlink_to(ADAPTERS)
    (plugin / "skills").symlink_to(MX / "skills")
    (plugin / "unfinished").symlink_to(MX / "unfinished")
    shutil.copytree(MX / "hub", plugin / "hub", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(MX / "diffview", plugin / "diffview")
    for name in names:
        shutil.copy2(BIN / name, plugin / "bin" / name)
    return plugin / "bin"


class Job:
    """A `job` at `at` that is this checkout's, notes each run in `calls`, and refuses with `why`, or `hangs`, while told to."""

    def __init__(self, at: Path):
        self.calls, self.refusal, self.hung = (at.with_name(f"job.{name}") for name in ("calls", "refusal", "hung"))
        page(at, f"#!/usr/bin/env bash\necho >> {self.calls}\nif [ -p {self.hung} ]; then read -r < {self.hung}; fi\n"
                 f"if [ -f {self.refusal} ]; then cat {self.refusal} >&2; exit 1; fi\n"
                 f'exec {BIN / "job"} "$@"\n').chmod(0o755)

    def refuses(self, why: str | None) -> None:
        self.refusal.write_text(why) if why else self.refusal.unlink()

    def hangs(self, on: bool) -> None:
        """Whether a run waits before it does anything else, one under way going on once this says no."""
        if on:
            return os.mkfifo(self.hung)
        with contextlib.suppress(OSError):  # none is under way
            os.close(os.open(self.hung, os.O_WRONLY | os.O_NONBLOCK))
        self.hung.unlink()

    def asked(self) -> int:
        """How often it ran since this was last asked."""
        lines = len(self.calls.read_text().splitlines()) if self.calls.exists() else 0
        self.calls.unlink(missing_ok=True)
        return lines


STARTS = "start 'it now'"
"""A command an option of the hub's names, as a shell would split it."""


def never(*_, **__) -> None:
    raise AssertionError("the command was run")


def ends(status: int, stderr: str = "") -> Callable:
    """A run of the command STARTS that ends so, once it was asked for as an option names it."""
    def run(args: list[str], **_) -> subprocess.CompletedProcess:
        assert args == ["start", "it now"]
        return subprocess.CompletedProcess(args, status, "", stderr)
    return run


def cannot(*_, **__) -> None:
    raise FileNotFoundError("no such command")


def started(pid: int | str = "self") -> str:
    """When the process started, as Claude Code's registry records it: /proc/<pid>/stat's starttime field."""
    return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[19]


def born(pid: int) -> str:
    """When the process started, as `job` records it of a runner: the boot, and started(); another's for one that ended."""
    boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    return f"{boot} {started(pid)}" if Path(f"/proc/{pid}/stat").exists() else f"{boot} 0"


def newer_mx(home: Path) -> Path:
    """An mx installed under `home`, newer than any release, each of whose files a hub might take for its own fails or
    says otherwise."""
    newer = home / ".claude/plugins/cache/market/mx/99.0.0"
    for script in ("skills/tracker/tracker.py", "skills/tracker/tracker_data.py", "bin/tracker"):
        page(newer / script, "#!/bin/sh\nexit 1\n").chmod(0o755)
    for module in ("session-page/session_page.py", "handoff/checkpoint.py"):
        page(newer / "skills" / module, "raise RuntimeError('the installed mx')\n")
    page(newer / "skills/show/house-style/tokens.css", "/* the installed mx */")
    return newer


USER_CACHE = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "container-hub"


def with_trellis(home: Path) -> None:
    """The trellis of this user's own cache under `home`, so a hub there fetches only what no hub of this user has yet,
    and what it fetches stays for the next run."""
    version = re.search(r'TRELLIS_VERSION = "(.+)"', (MX / "hub/file_responses.py").read_text())[1]
    cached = (USER_CACHE / f"trellis-{version}").resolve()
    cached.mkdir(parents=True, exist_ok=True)
    (home / ".cache/container-hub").mkdir(parents=True, exist_ok=True)
    link = home / ".cache/container-hub" / cached.name
    if link.is_symlink() or link.exists():
        link.unlink()
    link.symlink_to(cached)


def page(path: Path, body: str = "<!doctype html><p>a page</p>") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body)
    return path


def week_limit(used: float, resets_at: float | None) -> dict:
    """The one limit of a Claude Code plan its statusline shows."""
    return {"id": "seven_day", "window": "week", "seconds": 7 * 86400, "used": used, "resets_at": resets_at, "models": ""}


def kept_status(home: Path, session: str, account: Path | str, at: float, context: tuple[float, int] = (0, 0),
                limits: list[dict] | None = None, harness: str = "claude", effort: str = "", limits_at: float | None = None,
                token_of: str = "") -> None:
    """What mx's status line keeps of a session's last render, in the shape `keep_status` in its
    `adapters/operation_status.py` writes: agy's has no account of its own. `token_of` names the account the session runs on
    where that is not its directory's. `limits_at` is when its limits came, None
    where nothing told."""
    page(home / ".local/state/mx/status" / f"{session}.json", json.dumps({
        "harness": harness, "session": session, "home": str(account), "account": token_of or ("" if harness == "agy" else "personal" if Path(account).name == ".claude" else Path(account).name.removeprefix(".claude-")), "at": at,
        "model": "Opus", "effort": effort, "context": {"used": context[0], "tokens": context[1]}, "limits": limits or [],
        "limits_at": limits_at}))


def recorded(home: Path, session: str, *contexts: str, names: tuple[str, ...] = (), given_up: str = "", code: str = "",
             harness: str = "claude", pid: int = 0, pane: str = "", moved_to: str = "", started_by: str = "") -> None:
    """mx's record of a session under `home`: of these contexts, the newest last and that one of `harness`, and joined at
    a pickup by a session of the id `given_up`; called by the start of its id that is `code`, or by the first four signs;
    held by the process `pid` in `pane` where one is given, on the machine it was `moved_to`, and `started_by` the session of that id."""
    held = {"pid": pid, "began": started(pid), "pane": pane, "context": contexts[-1], "last": 0.0} if pid else None
    with patch.object(operation_record, "records", lambda: home / base_harness.IN_A_HOME):
        base_harness.save(base_harness.DEFAULTS | {"id": session, "code": code or session[:4], "names": [*names], "contexts": [
            {"id": context, "harness": harness if context == contexts[-1] else "claude", "since": 0, "why": "new"} for context in contexts],
            "held": held, "machine": {"host": moved_to, "moves": int(bool(moved_to))}, "started_by": started_by})
        if given_up:
            base_harness.lead(given_up, session)
            base_harness.give(given_up[:4], given_up)


def job(home: Path, name: str, session: str | None, waits: str | bool = True, pid: int | None = None,
        started: str = "2026-11-01T09:00:00+00:00", command: str = "sudo apt-get install -y pcscd", ended: bool = False,
        origin: str = "", origin_agent: tuple[int, str] | None = None, agent: tuple[int, str] | None = None, call: bool = False, returned: bool = False, as_: str = "",
        until_stopped: bool = False) -> Path:
    """A job as `job` leaves it in the job state directory under `home`: the meta its runner writes on entry (`cmd_exec`
    in mx/bin/job, whose shape this copies), its note of the open run, naming
    the session that started it (none where `session` is None), the one its starter was spawned for (`origin`), the pid
    and start of the process each ran in (`agent`, `origin_agent`; without the second, `origin` is a bare id), whether it runs `--until-stopped`, and since when it `waits` on the user (True: since its start); the status line it
    writes on exit where the job has `ended`; and the claim a `call` makes once it has `returned` without its job.
    Its runner is this test's own process unless `pid` names another."""
    d = home / ".local/state/jobs" / name
    address = lambda of, ran_in: json.dumps({"base": "claude", "unattended": False, "pid": ran_in[0], "started": ran_in[1], "session": of, "pane": ""})
    (d / "status").unlink(missing_ok=True)
    if returned:
        (d / "claim").mkdir(parents=True, exist_ok=True)
    page(d.parent / ".open" / f"id-{name}.{name}", "")
    page(d / "meta", f"pid={pid or os.getpid()}\nborn={born(pid or os.getpid())}\nid=id-{name}\nstarted={started}\ncwd={home}\nawake=0\nwaits={started if waits is True else waits or ''}\nasks={'typed' if waits else ''}\nuntil_stopped={int(until_stopped)}\n"
                     f"session={session or ''}\nagent={address(session, agent) if agent else ''}\nunknown=\n"
                     f"origin={address(origin, origin_agent) if origin_agent else origin}\ncall={int(call)}\nas={as_}\ncmd={command}\n")
    if ended:
        page(d / "status", "exit=0 ended=2026-11-01T09:01:00Z secs=60\n")
    return d


served = lambda path: "/f" + urllib.parse.quote(str(path))
"""The address the hub serves a file at."""

SELF_STARTED = started()
SHORT_TMP = tempfile.gettempdir() if len(tempfile.gettempdir()) <= 19 else "/tmp"
"""Where scratch holding a unix socket goes: $TMPDIR where it is at most 19 bytes, as short as the deepest sockets the hub
tests make under it leave room for within a socket path's 107, else /tmp: the devShell's (~/.tmp/nix-shell.XXXXXX)
is too deep."""
RUN = Path(tempfile.mkdtemp(prefix="hub.", dir=SHORT_TMP))
"""Every world's scratch directory, gone when the test ends; a world's HOME holds the hub's default socket."""
atexit.register(shutil.rmtree, RUN, ignore_errors=True)


def hub_process(argv: list[str], env: dict[str, str], stderr) -> "subprocess.Popen | forked.Started":
    """container-hub started in a session of its own. A scenario in the browsing process (tools/browsing.py) forks it from
    there, where what it imports is loaded, unless it is another copy than this checkout's."""
    forked = sys.modules.get("forked") if "BROWSED_FOR" in os.environ else None
    if forked and argv[0] == str(BIN / "container-hub"):
        return forked.Started(argv, env, stderr.fileno())
    return subprocess.Popen(argv, env=env, stdout=subprocess.DEVNULL, stderr=stderr, start_new_session=True)


class Hub:
    """A hub process on a HOME of its own under `scratch`, listening on its socket, with no tmux server to type into:
    a host as another host's hub reaches it."""

    def __init__(self, scratch: Path, name: str, *flags: str):
        self.name, self.home, self.log = name, scratch / name / "home", scratch / f"{name}.log"
        self.home.mkdir(parents=True)
        self.socket = scratch / name / "hub.sock"
        self.argv = [str(BIN / "container-hub"), "--socket", str(self.socket), "--state", str(scratch / name / "state"),
                     "--host", name, "--tmux-socket", str(scratch / name / "no-tmux.sock"), *flags]
        self.env = scrubbed(self.home)
        self.proc = None

    def start(self) -> None:
        self.proc = hub_process(self.argv, self.env, self.log.open("a"))
        deadline = time.monotonic() + PATIENCE
        while time.monotonic() < deadline and self.proc.poll() is None:
            try:
                with socket.socket(socket.AF_UNIX) as s:
                    s.connect(str(self.socket))
                return
            except OSError:
                time.sleep(0.1)
        raise RuntimeError(f"{self.name}'s hub did not listen:\n{self.log.read_text()}")

    def stop(self) -> None:
        os.killpg(self.proc.pid, signal.SIGKILL)  # `uv run` leads the group; the server is its child
        self.proc.wait()
        deadline = time.monotonic() + PATIENCE
        while time.monotonic() < deadline:
            try:
                os.killpg(self.proc.pid, 0)
                time.sleep(0.05)
            except ProcessLookupError:
                break

    def running(self, session: str) -> subprocess.Popen:
        """A process of `session`, registered as Claude Code registers the one it runs, idle. Not this test's
        process, which a worker may run, and a hub leaves a dispatched worker's session off its rail."""
        process = subprocess.Popen(["sleep", "600"], env=self.env)
        entry = self.home / ".claude" / "sessions" / f"{process.pid}.json"
        entry.parent.mkdir(parents=True, exist_ok=True)
        entry.write_text(json.dumps({"pid": process.pid, "procStart": started(process.pid), "sessionId": session,
                                     "status": "idle", "statusUpdatedAt": int(time.time() * 1000), "cwd": str(self.home)}))
        return process


class Line:
    """The line to a peer: a socket at `path` that carries each connection to the peer's own at `to`, and back. While
    `holds` says so of a request's path, the request is taken and nothing of its answer comes, nor more of an answer
    under way, an event stream's. `asked` names each request's path and `back` what came back for it."""

    def __init__(self, path: Path, to: Path):
        self.path, self.to, self.holds = path, to, lambda _: False
        self.asked: list[str] = []
        self.back: list[tuple[str, bytes]] = []
        self.changed = threading.Condition()
        self.listening = socket.socket(socket.AF_UNIX)
        self.listening.bind(str(path))
        self.listening.listen(128)
        threading.Thread(target=self.accept, daemon=True).start()

    def hold(self, holds: Callable[[str], bool] = lambda _: True) -> None:
        with self.changed:
            self.holds = holds
            self.changed.notify_all()

    def let_go(self) -> None:
        self.hold(lambda _: False)

    def accept(self) -> None:
        while True:
            conn, _ = self.listening.accept()
            threading.Thread(target=self.carry, args=(conn,), daemon=True).start()

    def carry(self, conn: socket.socket) -> None:
        with conn, socket.socket(socket.AF_UNIX) as peer:
            head = b""
            while b"\r\n\r\n" not in head:
                if not (got := conn.recv(65536)):
                    return
                head += got
            asked = head.split(b" ", 2)[1].decode()
            self.asked.append(asked)
            back = b""
            try:
                self.free(asked)
                peer.connect(str(self.to))
                peer.sendall(head)
                while True:
                    for ready in select.select([conn, peer], [], [])[0]:
                        self.free(asked)
                        if not (got := ready.recv(65536)):
                            return
                        if ready is peer:
                            back += got
                        (conn if ready is peer else peer).sendall(got)
            except OSError:
                pass  # either end went
            finally:
                self.back.append((asked, back))

    def free(self, asked: str) -> None:
        with self.changed:
            self.changed.wait_for(lambda: not self.holds(asked))


class Proxy:
    """A port in front of a hub that passes every connection through, until it swallows: from then on, what the hub
    sends on each connection open at that moment reaches nobody, the connection held open, as a stream stalls behind
    something between that stops passing its bytes. While it holds, so does each event stream opened since, which then
    never opens; once it lets go, a connection made after passes through. A request names the hub's address in place
    of the proxy's, since the hub answers no Host but its own, and a stream's head the proxy's again. The hub closes every connection after one answer, so a
    connection's first request is its only one."""

    def __init__(self, to: int):
        self.to, self.server = to, socket.create_server(("127.0.0.1", 0))
        self.origin = f"http://127.0.0.1:{self.server.getsockname()[1]}"
        self.ports = f":{self.server.getsockname()[1]}".encode(), f":{to}".encode()
        self.conns, self.streams_opened, self.holding, self.refusing, self.refused = [], 0, False, None, 0
        threading.Thread(target=self.accept, daemon=True).start()

    def accept(self) -> None:
        while True:
            try:
                client, _ = self.server.accept()
            except OSError:
                return  # closed
            conn = {"client": client, "hub": socket.create_connection(("127.0.0.1", self.to)), "path": None,
                    "swallowed": False, "open": True, "keepalives": 0, "events": 0}
            self.conns.append(conn)
            threading.Thread(target=self.pump, args=(conn, "client", "hub"), daemon=True).start()
            threading.Thread(target=self.pump, args=(conn, "hub", "client"), daemon=True).start()

    def pump(self, conn: dict, src: str, dst: str) -> None:
        try:
            while data := conn[src].recv(65536):
                if src == "client" and conn["path"] is None:
                    conn["path"] = data.split(b" ", 2)[1].decode()
                    self.streams_opened += self.stream(conn)
                    conn["swallowed"] = self.holding and self.stream(conn)
                    if conn["path"] == self.refusing:  # the hub's answer to a stream it will not give
                        self.refused += 1
                        conn["client"].sendall(b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
                        break
                if src == "client":
                    for name in (b"127.0.0.1", b"localhost"):
                        data = data.replace(*(name + port for port in self.ports))
                else:
                    if self.stream(conn):
                        data = data.replace(*(b"Access-Control-Allow-Origin: http://127.0.0.1" + port for port in reversed(self.ports)))
                    conn["keepalives"] += data.count(b"event: keepalive")
                    conn["events"] += data.count(b"data: ") - data.count(b'data: {"type": "keepalive"}')
                if not (src == "hub" and conn["swallowed"]):
                    conn[dst].sendall(data)
        except OSError:
            pass
        finally:
            conn["open"] = False
            for end in ("client", "hub"):
                try:
                    conn[end].shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

    @staticmethod
    def stream(conn: dict) -> bool:
        return (conn["path"] or "").endswith("/events")

    def swallow(self, hold: bool = False) -> None:
        self.holding = hold
        for conn in self.conns:
            conn["swallowed"] = conn["swallowed"] or conn["open"]

    def refuse(self, path: str | None) -> None:
        """Every request for `path` answered with a 404 from now on, and the streams of it open now dropped; None stops."""
        self.refusing = path
        for conn in self.conns:
            if path and conn["open"] and conn["path"] == path:
                conn["client"].shutdown(socket.SHUT_RDWR)

    def live(self) -> list[dict]:
        """The event streams open through it whose bytes it passes."""
        return [c for c in self.conns if c["open"] and not c["swallowed"] and self.stream(c)]

    def close(self) -> None:
        self.server.close()
        for conn in self.conns:
            for end in ("client", "hub"):
                conn[end].close()


class Unix(http.client.HTTPConnection):
    """HTTP to a hub over its socket, as a local tool speaks to it."""

    def __init__(self, path: Path):
        super().__init__("hub", timeout=PATIENCE)
        self.path_ = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.connect(str(self.path_))


def request(to: int | Path, method: str, path: str, body=None, headers: dict | None = None, timeout: float = PATIENCE,
            raw: bool = False):
    """(status, headers, body as JSON where it parses, or as it came over the wire where `raw`) of a request to a hub:
    at its port on 127.0.0.1, as a browser reaches it, or at its socket, as a local tool does. A body of bytes goes as
    it is, any other as JSON."""
    conn = Unix(to) if isinstance(to, Path) else http.client.HTTPConnection("127.0.0.1", to, timeout=timeout)
    data = body if isinstance(body, bytes) or body is None else json.dumps(body).encode()
    conn.request(method, path, body=data, headers={"Content-Type": "application/json", **(headers or {})})
    r = conn.getresponse()
    got = r.read()
    conn.close()
    try:
        return r.status, r.headers, got if raw else json.loads(got)
    except ValueError:
        return r.status, r.headers, got


GZIP = {"Accept-Encoding": "gzip, deflate, br"}
"""What a browser says it takes."""


def token(port: int) -> str:
    """The token a hub hands its hub tab at its load, which the tab acts with."""
    page = request(port, "GET", "/")[2].decode()
    return page.split('name="hub-token" content="', 1)[1].split('"', 1)[0]


def transcript(session: str, cwd: Path, *more: dict, branch: str = "ticket/x") -> str:
    """A transcript as Claude Code writes one, in short: where it ran and on which branch, then `more`."""
    return "".join(json.dumps(line, separators=(",", ":")) + "\n" for line in (
        {"type": "user", "sessionId": session, "cwd": str(cwd), "gitBranch": branch, "entrypoint": "cli",
         "message": {"role": "user", "content": "go"}}, *more))


TURN_END = {"type": "system", "subtype": "turn_duration", "durationMs": 1000}
"""The line Claude Code ends a turn with."""


class World:
    """A HOME of its own, under which a hub is made, on a clock that reads an hour ahead of the wall
    clock, so a file the test writes without pinning its time was written before anything the hub stamps with its
    clock. The hub runs in this process, so what it runs (git, tracker, tmux, diffview) gets the world's
    environment: making a world moves this process into it.

    Every tmux call, the hub's and the test's, goes through a tmux that passes on, where the world has a server, only
    those naming its socket, and records the rest: nothing may reach a server the test did not start. It logs the
    command of each it passes on, so a check can say which the hub ran.

    The helpers write what Claude Code, the tracker and the statusline leave on disk, as the hub reads it."""

    def __init__(self, port: int = 18377, tmux: bool = False, scratch: Path | None = None):
        self.scratch = scratch or Path(tempfile.mkdtemp(prefix="world.", dir=RUN))
        self.home, self.temp = self.scratch / "home", self.scratch / "tmp"
        self.home.mkdir()
        self.temp.mkdir()  # beside HOME and not around it, so each guard is checked on its own
        self.port = port
        """The port the hub takes for its own, so that one of its addresses names a page it serves."""
        self.origins = (f"http://127.0.0.1:{port}", f"http://localhost:{port}")
        """The hub's own origins, as a request on that port knows them: the hub tab's first."""
        self.tmux_socket = self.scratch / "tmux.sock"
        self.tmux_refused, self.tmux_calls = self.scratch / "tmux-refused", self.scratch / "tmux-calls"
        shim = self.scratch / "shim" / "tmux"
        shim.parent.mkdir()
        passes = (f'[ "$1" = -S ] && [ "$2" = {shlex.quote(str(self.tmux_socket))} ] && exec {shlex.quote(shutil.which("tmux"))} "$@"\n'
                  if tmux else "")
        shim.write_text(f"""#!/usr/bin/env bash
[ "$1" = -S ] && printf '%s\\n' "$3" >> {shlex.quote(str(self.tmux_calls))}
{passes}printf '%s\\n' "$*" >> {shlex.quote(str(self.tmux_refused))}
exit 1
""")
        shim.chmod(0o755)
        self.tmux = shim
        self.env = self.environment()
        self.env["PATH"] = f"{shim.parent}:{self.env['PATH']}"
        os.environ.clear()
        os.environ.update(self.env)
        tempfile.tempdir = None
        hljs = self.home / ".cache/diffview" / ("hljs-" + re.search(r'HLJS_VERSION = "(.+)"', (BIN / "diffview").read_text())[1])
        hljs.mkdir(parents=True)
        (hljs / "highlight.min.js").write_text("")  # fails its pin, so diffview neither fetches nor highlights
        newer_mx(self.home)
        self.t0 = float(int(time.time()) + 3600)
        self.clock = Clock(self.t0)
        self.commits = itertools.count(int(self.t0) - 100_000, 10)
        """When each fixture commit is made: ten seconds after the one before, so their order never rests on the wall clock."""
        self.hub = self.loaded((self.scratch / "state").resolve())

    def environment(self) -> dict[str, str]:
        return scrubbed(self.home, TMPDIR=str(self.temp))

    def loaded(self, state: Path, **settings) -> "server.Hub":
        """A hub on `state`: the hub restarted, where it has run there before."""
        return load(self.clock, state, **{"tmux_socket": self.tmux_socket, "url": self.origins[0], **settings})

    def refused(self) -> str:
        """Every tmux call that named no server of the world's."""
        return self.tmux_refused.read_text() if self.tmux_refused.exists() else ""

    # --- what is on disk

    def git(self, cwd: Path, *args: str, at: int | None = None) -> None:
        when = f"@{at or next(self.commits)} +0000"
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=cwd,
                       env={**self.env, "GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when}, check=True, capture_output=True)

    def init(self, repo: Path) -> None:
        self.git(repo, "init", "-q")

    def commit(self, repo: Path, message: str, *paths: str) -> None:
        """The files at `paths`, as they stand, in a commit of their own."""
        self.git(repo, "add", *paths)
        self.git(repo, "commit", "-q", "-m", message)

    def repo(self, name: str, tickets: list[tuple[str, str | None, str]]) -> Path:
        """A code repo holding an agent repo; each ticket (slug, parent, session) committed by its session."""
        code = self.home / "repos" / name
        agent = code / "agent"
        (agent / "tickets").mkdir(parents=True)
        self.init(code)
        (code / ".git" / "info" / "exclude").write_text("agent/\n")
        (code / "README.md").write_text(name)
        self.commit(code, "init", "README.md")
        self.init(agent)
        for slug, parent, session in tickets:
            self.committed(agent, slug, session, "claimed" if parent else "open", parent)
        return code

    def committed(self, agent: Path, slug: str, session: str, status: str = "open", parent: str | None = None) -> None:
        """A ticket filed, or changed, and committed by a session."""
        ticket(agent, slug, status, parent)
        self.commit(agent, f"file {slug}\n\nSession: {session}", f"tickets/{slug}.md")

    def registered(self, session: str, status: str = "idle", at: float | None = None, pid: int | None = None,
                   started: str | None = SELF_STARTED, name: str | None = None, tmux: str | None = None,
                   waiting_for: str | None = None, cwd: Path | None = None, file: str | None = None,
                   started_at: int | None = None, kind: str | None = None) -> None:
        """The session's file in the registry, as Claude Code writes it while the session's process runs: by default
        this test's own process, which runs for as long as the hub reads it, marked at the hub's clock. A second
        process of the session has a file of its own."""
        entry = {"pid": pid or os.getpid(), "sessionId": session, "status": status,
                 "statusUpdatedAt": int((at or self.clock.now) * 1000), **({"procStart": started} if started else {}),
                 **({"name": name} if name else {}), **({"tmux": tmux} if tmux else {}),
                 **({"waitingFor": waiting_for} if waiting_for else {}), **({"cwd": str(cwd)} if cwd else {}),
                 **({"startedAt": started_at} if started_at else {}), **({"kind": kind} if kind else {})}
        path = self.home / ".claude" / "sessions" / f"{file or session[:8]}.json"  # named by the pid there; any name reads alike
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(entry))

    def ended(self, session: str, **extra) -> None:
        """The session's registry file names a process that has exited."""
        gone = subprocess.Popen(["true"])
        gone.wait()
        self.registered(session, pid=gone.pid, started=None, **extra)

    def killed(self, session: str, at: float | None = None, cause: str = "ended from outside (SIGKILL)", harness: str = "claude", cwd: Path | None = None) -> None:
        """The session as mx/services/killed-sessions writes it down once it is killed."""
        path = self.home / ".local/state/mx/killed" / f"{session}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"id": session, "harness": harness, "home": str(self.home / ".claude"), "cwd": str(cwd or self.home),
                                    "name": session[:4], "at": at or self.clock.now, "cause": cause}))

    def statusline(self, session: str, at: float, config_dir: Path | str | None = None, context: tuple | None = None,
                   seven_day: tuple | None = None, effort: str = "", limits_at: float | None = None, token_of: str = "") -> None:
        """What the statusline keeps of a render under an account; a session with no answer yet has no limits."""
        kept_status(self.home, session, config_dir or self.home / ".claude", at, context or (0, 0),
                    [week_limit(*seven_day)] if seven_day else [], effort=effort, limits_at=limits_at, token_of=token_of)

    def job(self, name: str, session: str | None, **how) -> Path:
        return job(self.home, name, session, **how)

    def turn_record(self, session_dir: Path, number: int, headline: str, questions: tuple[str, ...] = (),
                    at: float | None = None, todos: tuple[str, ...] = (), **front: dict[str, str]) -> None:
        """A turn record in the shape the mx plugin's RULES.md gives it, written at `at`, else at the hub's clock: its
        frontmatter's `answered` and `superseded` each a mapping of question and to-do tags."""
        path = session_dir / "turns" / f"{number:02d}.md"
        tables = "".join(f"{name}:\n" + "".join(f"  {tag}: {value}\n" for tag, value in table.items()) for name, table in front.items())
        asked = "\n## Questions\n\n" + "".join(f"- [{q}] **Which way, {q}?** A call only the user can make.\n  - (a) this way *my pick*\n  - (b) that way\n  - Why: it is shorter\n"
                                                    for q in questions) if questions else ""
        listed = "\n## To do\n\n" + "".join(f"- [{a}] **Do {a}** outside the session.\n" for a in todos) if todos else ""
        page(path, f"---\ndate: 2026-10-07\n{tables}---\n\n# {headline}\n{asked}{listed}")
        os.utime(path, (at or self.clock.now,) * 2)

    @staticmethod
    def chat_turn(session_dir: Path, reply: str, at: float) -> None:
        """A chat turn, as the Stop hook records one at `at`."""
        when = time.gmtime(at)
        page(session_dir / "turns" / time.strftime("chat-%Y%m%dT%H%M%SZ.md", when),
             f"---\ndate: 2026-10-07\nchat: {time.strftime('%Y-%m-%dT%H:%M:%S+00:00', when)}\n---\n\n{reply}\n")

    # --- what the hub decides

    def opened(self, target, session: str | None = None, **body) -> dict:
        """What the hub answers an agent that opens a page, as container-hub open asks it."""
        return self.hub.serving.open_page({"target": str(target), **({"session": session} if session else {}), **body}, self.origins, from_page=False)[1]

    def clicked(self, target, unit: str, **body) -> dict:
        """What the hub answers the hub tab for a link clicked in a page of the unit."""
        return self.hub.serving.open_page({"target": str(target), "unit": unit, "by": "user", **body}, self.origins, from_page=True)[1]

    def rail(self) -> list[dict]:
        return self.hub.units.hub_view()["units"]

    def view(self, key: str) -> dict | None:
        """A unit as the hub tab reads it (/api/u/<key>), None once it is gone."""
        return next((u for u in self.rail() if u["unit"] == key), None)

    def number(self, key: str):
        return (self.view(key) or {}).get("number", "gone")

    def member_of(self, opened: dict) -> dict:
        return next(m for m in self.view(opened["unit"])["members"] if m["id"] == opened["id"])


NO_PROCESS = 2**22 + 1
"""A pid no process has: one past the most the kernel gives (PID_MAX_LIMIT)."""


NO_COMMIT = "0123abc"
"""A commit no repo of a world has."""


@dataclass(frozen=True)
class Commit:
    sha: str
    at: int
    message: str
    paths: tuple[str, ...]
    texts: tuple[bytes | None, ...]
    """What each path held then."""


class Git:
    """What the hub asks git of a world's repos (its `git`), answered from the commits the world made. Each commit
    writes its branch's file under `.git/refs`, as git does, which the hub reads to know that a repo moved. A question
    no test has asked yet fails the test that asks it: what is answered here, test_stand_ins.py holds to git's own."""

    def __init__(self):
        self.repos: dict[Path, list[Commit]] = {}

    def init(self, repo: Path) -> None:
        for made in ("info", "refs/heads"):
            (repo / ".git" / made).mkdir(parents=True)
        self.repos[repo.resolve()] = []

    def worktree(self, repo: Path, at: Path) -> Path:
        """Another worktree of the repo at `at`, as `git worktree add` leaves one."""
        kept = page(repo / ".git" / "worktrees" / at.parent.name / "commondir", "../..\n").parent
        page(at / ".git", f"gitdir: {kept}\n")
        shutil.copytree(repo / "tickets", at / "tickets")
        self.repos[at.resolve()] = self.repos[repo.resolve()]
        return at

    def commit(self, repo: Path, message: str, at: int, paths: tuple[str, ...]) -> None:
        held = self.repos[repo.resolve()]
        held.append(Commit(f"{len(held) + 1:040x}", at, message, paths, tuple((repo / p).read_bytes() if (repo / p).is_file() else None for p in paths)))
        written = repo / ".git" / "refs" / "heads" / "main.lock"
        written.write_text(held[-1].sha + "\n")
        written.rename(written.with_suffix(""))

    def __call__(self, cwd: Path, *args: str, timeout: float | None = None, strict: bool = False) -> str:
        cwd = Path(cwd).resolve()
        if strict and not cwd.exists():
            raise RuntimeError(f"git {args[0]} in {cwd} failed: cannot change to it")
        repo = next((at for at in (cwd, *cwd.parents) if at in self.repos), None)
        commits = self.repos.get(repo, [])
        match args:
            case ("for-each-ref", "--format=%(objectname)"):
                return "".join(f"{one.sha}\n" for one in commits[-1:])
            case ("-c", "core.quotePath=false", "log", "--all", "--format=%x1e%ct%x1f%(trailers:key=Session,valueonly,separator=%x20)", "--name-only"):
                return "".join(f"\x1e{one.at}\x1f{' '.join(re.findall(r'^Session: (.+)$', one.message, re.M))}\n\n"
                               + "".join(f"{path}\n" for path in one.paths) for one in reversed(commits))
            case ("log", "-1", "--format=%ct", "--", path):
                return next((f"{one.at}\n" for one in reversed(commits) if path in one.paths), "")
            case ("status", "--porcelain", "--", path):
                last = next((dict(zip(one.paths, one.texts))[path] for one in reversed(commits) if path in one.paths), None)
                now = (cwd / path).read_bytes() if (cwd / path).is_file() else None
                return "" if last == now else f"{'??' if last is None else ' M' if now is not None else ' D'} {path}\n"
            case ("ls-files", "--error-unmatch", "--", path):
                return f"{path}\n" if repo and any(repo / held == Path(path).resolve() for one in commits for held in one.paths) else ""
        import pytest
        pytest.fail(f"the hub asked git {args} in {cwd}, which no stand-in answers")


class InProcess(World):
    """A World whose hub starts no process: git, `tracker data` and `tracker root`, diffview, `job running` and what /proc says of a session's
    process are answered in this one. So a session's process is this test's own, a dispatched worker's the one that started it
    (`worker`), and an ended one no process at all."""

    def __init__(self, scratch: Path):
        self.answers, self.workers = Git(), set()
        self.linked: list[tuple[str, ...]] = []
        """What each link was started with."""
        self.renders: list[list[str]] = []
        """What each run of diffview was asked, its options left out."""
        super().__init__(scratch=scratch)

    def environment(self) -> dict[str, str]:
        return moved(self.home, TMPDIR=str(self.temp))

    def loaded(self, state: Path, **settings) -> "server.Hub":
        hub = super().loaded(state, **settings)
        hub.sources.git, hub.sources.tracker_data, hub.serving.run_diffview, hub.sources.dispatched = self.answers, tracker_data, self.diffview, self.workers.__contains__
        hub.handoff.found_handoffs = found_handoffs
        hub.sources.listed_jobs = lambda: listed_jobs(hub.sources.job_state)
        if hub.programs.diffview:
            hub.programs.diffview.page_script = lambda: SimpleNamespace(read=lambda: b"")
        hub.moves.front_end.crossing.started = lambda *args: self.linked.append(args)
        return hub

    def init(self, repo: Path) -> None:
        self.answers.init(repo)

    def commit(self, repo: Path, message: str, *paths: str) -> None:
        self.answers.commit(repo, message, next(self.commits), paths)

    def ended(self, session: str, **extra) -> None:
        self.registered(session, pid=NO_PROCESS, started=None, **extra)

    def worker(self, session: str, **extra) -> None:
        """The session registered as a dispatched worker's."""
        self.workers.add(pid := os.getppid())
        self.registered(session, pid=pid, started=started(pid), **extra)

    def diffview(self, args: list[str], cwd: Path) -> str:
        """A page naming the ranges it was asked for; none for a range that ends at NO_COMMIT."""
        specs = args[:args.index("-o")]
        self.renders.append(specs)
        if any(spec.endswith(f"..{NO_COMMIT}") for spec in specs):
            return f"failed: no commit {NO_COMMIT}"
        page(Path(args[args.index("-o") + 1]), diffview_page(cwd, "notes.txt"))
        return ""


def diffview_page(root: Path, *paths: str) -> str:
    """As much of a diffview page as the hub reads: the files it shows of the repo at `root`."""
    data = {"sources": [{"kind": "git", "root": str(root), "files": [{"path": path} for path in paths]}]}
    return f"<!doctype html><script>const DATA = {json.dumps(data)};</script>"


def found_handoffs(cwd: str) -> Path | None:
    """Where the handoffs of a working directory go, as `tracker root` finds the agent repo it is in or beneath."""
    agent = next((d / "agent" for d in (Path(cwd), *Path(cwd).parents) if (d / "agent/tickets").is_dir()), None)
    return agent and agent.resolve() / "handoffs"


def tracker_data(agent: Path) -> dict:
    """What `tracker data` prints in an agent directory's repo, by the tracker's own rules."""
    import ticket_files as tr  # on the path of the Python tests alone

    root = (agent / "tickets").resolve()
    if not root.is_dir():
        raise RuntimeError(f"no tracker at {agent}")
    held = tr.indexed(root, {path: path.read_text() for path in sorted(root.glob("*.md"))})
    unread = tr.unread_in(held.tickets.values(), held)
    return {"root": str(root), "tickets": [tr.as_data(one, held) for slug, one in held.tickets.items() if slug not in unread],
            "unread": [tr.as_unread(held.tickets[slug], said) for slug, said in unread.items()]}


def listed_jobs(jobs: Path) -> list[dict]:
    """What `job running --json` lists of the jobs that `job` (above) left under `jobs`, but in the order of their names and with nothing redacted."""
    listed = []
    for meta in sorted(jobs.glob("*/meta")):
        head, _, command = meta.read_text().partition("\ncmd=")
        said = {key: value or None for key, value in (line.split("=", 1) for line in head.splitlines())}
        pid = int(said["pid"])
        ended = (meta.parent / "status").exists() or not Path(f"/proc/{pid}").exists() or said.get("born") != born(pid)
        if ended or said["call"] == "1" and not (meta.parent / "claim").exists():
            continue
        listed.append({"job": meta.parent.name, "pid": pid, "until_stopped": said["until_stopped"] == "1", "agent": said["agent"] and json.loads(said["agent"]),
                       "origin": said["origin"] and (json.loads(said["origin"]) if said["origin"].startswith("{") else {"session": said["origin"]}),
                       "command": command.removesuffix("\n"), **{key: said[key] for key in ("started", "waits", "session", "as")}})
    return listed


@contextmanager
def process_kept() -> Iterator[None]:
    """What a world changes of this process, as it was once this ends: the environment, the import path, and the modules under
    mx/ each hub loads a set of its own of, which another test of this process may hold: the hub's own are every hub's."""
    under_mx = lambda: {name for name, module in list(sys.modules.items()) if name.partition(".")[0] != "hub"
                        and (getattr(module, "__file__", None) or "").startswith(f"{MX}{os.sep}")}
    env, path, temp, writes = dict(os.environ), sys.path[:], tempfile.tempdir, sys.dont_write_bytecode
    modules = {name: sys.modules.pop(name) for name in under_mx()}
    try:
        yield
    finally:
        os.environ.clear()
        os.environ.update(env)
        sys.path[:] = path
        tempfile.tempdir, sys.dont_write_bytecode = temp, writes
        for name in under_mx():
            del sys.modules[name]
        sys.modules.update(modules)


class Reads(list):
    """The keys of the units the hub reads while this is entered, and what the disk watch had heard (`heard`) at each
    read of the hub: None where it read every unit."""

    def __init__(self, hub: "server.Hub"):
        super().__init__()
        self.hub, self.heard = hub, []

    def __enter__(self) -> "Reads":
        self.kept_view, self.read_changed = self.hub.units.kept_view, self.hub.units.read_changed
        self.hub.units.kept_view = lambda key, *rest: (self.append(key), self.kept_view(key, *rest))[1]
        self.hub.units.read_changed = lambda heard: (self.heard.append(heard), self.read_changed(heard))[1]
        return self

    def __exit__(self, *_) -> None:
        self.hub.units.kept_view, self.hub.units.read_changed = self.kept_view, self.read_changed
