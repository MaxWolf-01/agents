"""The tmux side of a session: its panes, typing into one, jumping to one, closing them."""

import itertools
import os
import re
import shutil
import subprocess
import threading
from pathlib import Path

from ..disk_watch import Memo
from ..hub_state import Kept, LOOSE, REVIEW_SAYS, key_path
from .facts import REGISTRY, RUNNING, Sources
from .ownership import Owner


DROP_LIMIT = 200 * 2**20

TMUX_COMMANDS = {"display-message", "capture-pane", "load-buffer", "paste-buffer", "delete-buffer", "send-keys",
                 "list-clients", "switch-client", "kill-pane", "list-sessions", "show-environment", "show-options", "new-window",
                 "new-session", "respawn-pane", "wait-for"}
"""All the hub ever asks of tmux, as `container-hub --help` lists it. kill-pane and respawn-pane only ever run on a pane `holds` found
holding a session's own process in the same request."""
TMUX_READS = {"display-message", "capture-pane", "list-clients", "list-sessions", "show-environment", "show-options"}
"""What of TMUX_COMMANDS only reads, and all a review hub asks of tmux."""

NAME_MAX = 255
"""The bytes a file's name may have, on every file system the hub meets."""


class Panes:
    """The tmux panes the sessions run in, on the server the hub types into."""

    def __init__(self, kept: Kept, sources: Sources, owner: Owner, *, front_end, clock, tmux_socket: Path | None):
        self.kept, self.sources, self.owner, self.front_end, self.clock = kept, sources, owner, front_end, clock
        self.socket = tmux_socket
        self.typing = threading.RLock()
        """Held while the hub types, so that a restart cuts nothing half typed."""

    def tmux(self, command: str, *args: str, given: str | None = None, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
        """A command to the tmux server the hub types into (--tmux-socket), run in `env` where it is given, else in the
        hub's own. Never the server in $TMUX: a hub started from inside a pane would reach that pane's server whatever it
        was told."""
        if command not in TMUX_COMMANDS:
            raise ValueError(f"the hub does not run tmux {command}")
        if self.kept.review and command not in TMUX_READS:
            raise PermissionError(f"tmux {command}: {REVIEW_SAYS}")
        return subprocess.run([*self.tmux_server_command(), command, *args], input=given, env=tmux_env(env),
                              capture_output=True, text=True, check=False, timeout=10)

    def tmux_server_command(self) -> list[str]:
        """tmux, on the server the hub types into."""
        return [shutil.which("tmux") or "tmux", *(["-S", str(self.socket)] if self.socket else [])]

    def terminal(self, entry: dict):
        """What types into the terminal of the session of a registry entry, and reads its input box, through this hub's
        tmux. A base harness that has none is `untyped`."""
        return self.sources.adapter_at(entry["account"]).terminal(self.tmux)

    def paste(self, entry: dict, pane: str, text: str) -> str:
        """Type the text into the pane of the entry's session and send it; why it was not sent, else nothing."""
        with self.typing:
            return self.terminal(entry).paste(pane, text)

    def stuck(self, failed: str) -> bool:
        """Whether the words that failed to be sent wait in the session's input box."""
        return isinstance(failed, self.front_end.base_harness.NotTaken)

    def pane_of(self, key: str) -> tuple[dict, str | None, str]:
        """A unit's running session, and the tmux pane it takes the user's words in, or None and why it takes none now."""
        live = self.sources.registry() if key != LOOSE else {}
        entry = live.get(key)
        if not entry:
            return {}, None, "the session has ended"
        return entry, *self.pane_in(entry, live_pids={int(p["pid"]) for e in live.values() for p in e["processes"]})

    def untyped(self, entry: dict) -> str | None:
        """Why the hub types into no session of the entry's base harness, where it does not."""
        adapter = self.sources.adapter_at(entry["account"])
        return None if "type" in adapter.IMPLEMENTS else f"the hub cannot type into an {adapter.NAME} session yet; answer it in its terminal"

    def pane_in(self, entry: dict, live_pids: set[int] | None = None) -> tuple[str | None, str]:
        """The tmux pane a running session's registry entry takes the user's words in, or None and why it takes none."""
        if why := self.untyped(entry):
            return None, why
        if entry.get("status") == "waiting":
            return None, f"the session is blocked in its terminal ({entry.get('waiting_for') or 'waiting'}); answer it in its pane"
        if not (pane := entry["pane"]):
            return None, "the session runs in no tmux pane"
        if not self.front_end.base_harness.holds(pane, int(entry["pid"]), self.tmux, live_pids):
            return None, f"tmux pane {pane} no longer holds the session"
        return pane, ""

    def panes_of(self, key: str) -> tuple[dict | None, list[str], str]:
        """A unit's running session, and every tmux pane holding one of its processes, in the order of their ids: none,
        and why, where no pane holds one."""
        live = self.sources.registry() if key != LOOSE else {}
        entry = live.get(key)
        if not entry:
            return None, [], "the session has ended"
        named = [(p["pane"], int(p["pid"])) for p in in_panes(entry)]
        if not named:
            return entry, [], "the session runs in no tmux pane"
        pids = {int(p["pid"]) for e in live.values() for p in e["processes"]}
        held = list(dict.fromkeys(pane for pane, pid in named if self.front_end.base_harness.holds(pane, pid, self.tmux, pids)))
        if not held:
            return entry, [], f"tmux pane {', '.join(dict.fromkeys(p for p, _ in named))} no longer holds the session"
        return entry, held, ""

    def jump(self, body: dict) -> tuple[int, dict]:
        """Put the tmux client the user was active in last on a pane of the unit's session."""
        try:
            return self.on_client(*self.panes_of(body["unit"])[1:])
        except (OSError, subprocess.TimeoutExpired) as e:
            return 502, {"error": f"tmux: {e}"}

    def on_client(self, panes: list[str], why: str) -> tuple[int, dict]:
        """Put the tmux client the user was active in last on one of a session's panes: the one after the pane the client
        shows where that is one of them, else the first. So jumping again walks a session running in several panes, and
        the hub keeps no count of it. `why` is said where there is no pane."""
        try:
            if not panes:
                return 409, {"error": why}
            listed = self.tmux("list-clients", "-F", "#{client_activity}\t#{client_name}\t#{pane_id}")
            clients = [line.split("\t") for line in listed.stdout.splitlines() if line.count("\t") == 2] if listed.returncode == 0 else []
            if not clients:
                return 409, {"error": "no tmux client is attached to go to it in"}
            _, client, shown = max(clients, key=lambda c: int(c[0]) if c[0].isdigit() else 0)
            pane = panes[(panes.index(shown) + 1) % len(panes)] if shown in panes else panes[0]
            run = self.tmux("switch-client", "-c", client, "-t", pane)
            if run.returncode != 0:
                return 502, {"error": f"tmux switch-client to {pane}: {run.stderr.strip()}"}
        except (OSError, subprocess.TimeoutExpired) as e:
            return 502, {"error": f"tmux: {e}"}
        return 200, {"ok": True, "pane": pane, "of": len(panes), "client": client}

    def window_of(self, session: str) -> tuple[str, list[str], str] | None:
        """Where on this host the session is open that `session` is a context of, by mx's record of it: the context it is
        open in, which may be a later one and another base harness's, and the tmux panes that hold it, or none and why. None
        where no process has it open."""
        record = self.front_end.base_harness.by_context(session)
        held = record["held"] if record and self.front_end.base_harness.is_open(record) else None
        if not held and session not in self.sources.registry():
            return None
        try:
            if not held:
                return session, *self.panes_of(session)[1:]
            holds = held["pane"] and self.front_end.base_harness.holds(held["pane"], held["pid"], self.tmux)
            return held["context"], [held["pane"]] if holds else [], "" if holds else "it runs in no tmux pane"
        except (OSError, subprocess.TimeoutExpired) as e:
            return held["context"] if held else session, [], f"tmux: {e}"

    def went_on_at(self, session: str) -> dict | None:
        """The record of the session `session` is a context of, on another host that went on with it since and answers."""
        record = self.front_end.base_harness.by_context(session)
        away = record and self.front_end.base_harness.moved_away(record, session)
        return away if away and self.front_end.base_harness.answering(away, self.clock.time()) else None

    def gone_to(self, session: str, closes: bool = False) -> tuple[int, dict] | None:
        """Go to the window that has the session open which `session` is a context of, instead of opening it a second time.
        Answers {"open": where that is, in words, "went": {"host", "unit"}, the context it is open in}, and 409 where it is
        open and the hub has no way there; None where no window has it, or the one of this very context, which the caller
        `closes`. One that went on on another host is open there, where that host answers."""
        if away := self.went_on_at(session):
            there = away["machine"]["host"]
            return 200, {"open": f"the session went on on {there}, as {self.front_end.base_harness.called(away)}", "went": {"host": there, "unit": away["contexts"][-1]["id"]}}
        if not (window := self.window_of(session)) or closes and window[0] == session:
            return None
        context, panes, why = window
        code, answer = self.on_client(panes, why)
        said = (f"the session is open in tmux pane {answer['pane']}, where tmux client {answer['client']} is now" if code == 200
                else f"the session is open in {f'tmux pane {panes[0]}' if panes else 'another window'}, but {answer['error']}")
        if code != 200 and not self.kept.state_file(context).exists():
            return 409, {"error": said}
        return 200, {"open": said, "went": {"host": self.sources.host, "unit": context}}

    def close_panes(self, body: dict) -> tuple[int, dict]:
        """Kill every tmux pane holding one of the unit's session's processes, shell and all, unless the session is at
        work, blocked in its terminal included, where `force` is not given. Its transcript stays, for its resume. Killing its panes ends the shells
        it started in the background with it, but not a `job` it started, which runs in a tmux session of its own:
        the answer names each such job as `left`, as last read where `jobs_unread` says why they could not be now."""
        try:
            entry, panes, why = self.panes_of(body["unit"])
            if not body.get("force") and entry and any(p.get("status") in (*RUNNING, "waiting") for p in entry["processes"]):
                return 409, {"error": "the session is at work, blocked in its terminal, or a shell or an agent it left in the background "
                                      "still runs; its force closes it anyway",
                             "runs": self.still_runs(entry, Memo())}
            if not panes:
                return 409, {"error": why}
            live, closed = self.sources.registry(), []  # its jobs go by the process that started them, which the close ends
            for pane in panes:
                run = self.tmux("kill-pane", "-t", pane)
                if run.returncode != 0:
                    return 502, {"error": f"tmux kill-pane {pane}: {run.stderr.strip()}", "closed": closed}
                closed.append(pane)
        except (OSError, subprocess.TimeoutExpired) as e:
            return 502, {"error": f"tmux: {e}"}
        left = [j["job"] for j in self.sources.session_jobs(self.sources.running_jobs(wait=True), live).get(str(body["unit"]), [])]
        self.kept.disk.watch.ask(str(body["unit"]), REGISTRY)
        return 200, {"ok": True, "closed": closed, "at": self.clock.time(), **({"left": left} if left else {}),
                     **({"jobs_unread": why} if (why := self.sources.jobs_unread()) else {})}

    def set_aside(self, body: dict) -> tuple[int, dict]:
        """Set the unit aside, then close its session as `close_panes` does, unless something of it still runs and `force`
        is not given. Answers as `close_panes` does, its refusal included, but always 200: the unit is set aside all the
        same."""
        code, answer = self.kept.mark("dismiss", body)
        if code != 200:
            return code, answer
        key = str(body["unit"])
        entry = self.sources.registry().get(key) if key != LOOSE else None
        if not entry:
            return 200, {"ok": True, "closed": [], "at": answer["at"]}
        _, closed = self.close_panes({"unit": key, "force": bool(body.get("force"))})
        return 200, {**closed, "ok": True, "closed": closed.get("closed", []), "at": self.clock.time()}

    def still_runs(self, entry: dict, memo: Memo) -> list[str]:
        """What keeps a close from killing a session without its force, in words: its turn, under way or blocked in its
        terminal, or what its base harness runs in the background for it. None for a session the close kills on its own."""
        statuses = {p["status"] for p in entry["processes"]}
        turn = ("its turn, blocked in its terminal" if "waiting" in statuses
                else "its turn" if "busy" in statuses and not self.sources.turn_ended(entry, memo) else None)
        if turn:
            return [turn]
        return ["a shell or an agent it left in the background"] if statuses & set(RUNNING) else []

    def type_into(self, body: dict) -> tuple[int, dict]:
        text = body["text"]
        if not isinstance(text, str) or not text.strip():
            return 400, {"error": "nothing to send"}
        if why := self.owner.elsewhere_refusal(str(body["unit"])):
            return 409, {"error": why}
        try:
            entry, pane, why = self.pane_of(body["unit"])
            if not pane:
                return 409, {"error": why}
            if failed := self.paste(entry, pane, text):
                return 502, {"error": failed, "pane": pane, "stuck": self.stuck(failed)}
        except (OSError, subprocess.TimeoutExpired) as e:  # no tmux on PATH, or a server that does not answer
            return 502, {"error": f"tmux: {e}"}
        self.kept.disk.watch.ask(str(body["unit"]), REGISTRY)
        return 200, {"ok": True, "pane": pane, "at": self.clock.time()}

    def enter_into(self, body: dict) -> tuple[int, dict]:
        """Press Enter in the unit's pane, for a message the hub typed there that the session did not take: only where the
        session is idle and its input box holds something, so the Enter sends that and lands on no prompt of its own."""
        if why := self.owner.elsewhere_refusal(str(body["unit"])):
            return 409, {"error": why}
        try:
            entry, pane, why = self.pane_of(body["unit"])
            if not pane:
                return 409, {"error": why}
            typist = self.terminal(entry)
            with self.typing, typist.typing:
                if not (held := typist.held(pane)):
                    return 409, {"error": f"the session's input box in tmux pane {pane} holds nothing to send", "pane": pane}
                if not typist.idle_in(pane):
                    return 409, {"error": "the session is no longer idle; look at its pane", "pane": pane, "stuck": True}
                if failed := typist.entered(pane, held, 1):
                    return 502, {"error": failed, "pane": pane, "stuck": self.stuck(failed)}
        except (OSError, subprocess.TimeoutExpired) as e:
            return 502, {"error": f"tmux: {e}"}
        self.kept.disk.watch.ask(str(body["unit"]), REGISTRY)
        return 200, {"ok": True, "pane": pane, "at": self.clock.time()}

    def drop(self, key: str | None, name: str, data: bytes) -> tuple[int, dict]:
        """A file pasted or dropped into a unit's box, or, with no unit, into the first prompt of a session to start, saved
        where the session can read it, under the name it had."""
        if key is not None and (key == LOOSE or self.kept.load(key) is None):
            return 404, {"error": f"no unit {key}"}
        directory = Path(os.environ.get("XDG_CACHE_HOME") or self.sources.home / ".cache") / "container-hub" / "drops" / (key_path(key) if key else "start")
        stem = re.sub(r"[^\w.+-]+", "-", Path(name).name).strip(".-") or "pasted"  # a path typed bare, with no quoting
        directory.mkdir(parents=True, exist_ok=True)
        stamp = self.clock.strftime("%Y%m%d-%H%M%S")
        for n in itertools.count(1):
            lead = f"{stamp}-" if n == 1 else f"{stamp}-{n}-"
            path = directory / (lead + shortened(stem, NAME_MAX - len(lead)))
            try:
                with path.open("xb") as f:  # made here or refused: several files of one name come in one second, and at once
                    f.write(data)
            except FileExistsError:
                continue
            return 200, {"path": str(path)}


def unformatted(text: str) -> str:
    """Text for an argument tmux expands as a format, to come out as it is: `#S` in it would be the session's name, and
    `#(...)` a command to run."""
    return text.replace("#", "##")


def tmux_env(env: dict[str, str] | None = None) -> dict[str, str]:
    """`env`, else the hub's own, without the $TMUX that would name another server."""
    return {k: v for k, v in (os.environ if env is None else env).items() if k not in ("TMUX", "TMUX_PANE")}


def in_panes(entry: dict) -> list[dict]:
    """A running session's processes that the registry places in a tmux pane, in the order of the panes' ids."""
    return sorted((p for p in entry["processes"] if p["pane"]), key=lambda p: int(p["pane"][1:]))


def shortened(name: str, most: int) -> str:
    """The name in at most that many bytes, cut before its suffix, which says what the file is."""
    if len(name.encode()) <= most:
        return name
    suffix = Path(name).suffix
    suffix = suffix if len(suffix.encode()) < 20 else ""
    return name.removesuffix(suffix).encode()[:most - len(suffix.encode())].decode(errors="ignore") + suffix
