"""Handing a session off: what its box offers, the /clear, and the line that picks the handoff up; and mx's reload, typed into
each session once a newer mx is installed."""

import math
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable

from ..disk_watch import ASK_WAIT, Disk, Memo, NONE_YET
from ..hub_state import Kept, LOOSE, UNITS, key_path, read_json, write_json
from .facts import REGISTRY, RUNNING, Sources, said_command
from ..pages import Pages
from .ownership import Owner
from .panes import Panes


RELOAD_EVERY = 15  # seconds between two looks at every session, where the hub cannot hear the disk
RELOADS = ("reloads",)
"""The disk watch's reader of what makes a session due a reload: the registry, each account's installed mx, and the mx
each session runs."""

REQUESTS = {
    "write": "/mx:handoff Write the handoff for the session that takes over from this one, "
             "and commit it",
    "update": "/mx:handoff Update the handoff you wrote, {path}, to where the work stands now, "
              "and commit it; if nothing has changed, add a line saying it is still current, so that it is committed after this "
              "message",
}
"""What a click types into a session with no fresh handoff, by what the box offered. The request is itself a prompt,
so a handoff is fresh again only once a commit after it touches the file."""


class Handoff:
    """Handing a session off in its pane, and keeping each on the newest mx."""

    def __init__(self, disk: Disk, kept: Kept, sources: Sources, pages: Pages, owner: Owner, panes: Panes, *, front_end,
                 handoff_hooks, clock, clear_wait: float):
        self.disk, self.kept, self.sources, self.pages, self.owner, self.panes = disk, kept, sources, pages, owner, panes
        self.front_end, self.handoff_hooks, self.clock = front_end, handoff_hooks, clock
        self.reload_heard = self.disk.watch.apart(RELOADS)
        """Set by the disk watch once a file RELOADS was read from changed."""
        self.reloaded: dict[str, str] = {}
        """The mx version the hub last typed the reload into a running session for, by the session's id, kept in `reloaded.json`:
        an idle session records the move only at its next prompt, and one on an mx from before that never does."""
        self.reloads_unread = False
        """`reloaded.json` could not be read at the start: no reload is typed, so nothing is written over marks unseen."""
        self.clear_wait = clear_wait
        self.handing_off = threading.Lock()  # one at a time: a second click would type a second /clear into the new session
        self.panes_held: dict[tuple, tuple[float, float]] = {}
        """When tmux was last asked whether a session's registry entry runs in the tmux pane it names, by that entry's pane and
        process, and how long until it is asked again: never, once it does, a pane holding its process for the process's life;
        twice as long each time while it does not, from PACE to ten minutes."""

    def reloads_file(self) -> Path:
        return self.kept.state / "reloaded.json"

    def recall_reloads(self) -> None:
        """Take up the marks the hub before this one kept. An ended session needs none: a resumed one records the version it
        starts on. Pruned here alone: a session's registry file, which its base harness may rewrite in place, can read as
        empty while it runs."""
        try:
            self.reloaded.update(read_json(self.reloads_file()) or {})
            for ended in self.reloaded.keys() - self.sources.registry().keys():
                del self.reloaded[ended]
        except OSError as e:
            self.reloads_unread = True
            print(f"reloading mx in no session: {self.reloads_file()} could not be read ({e})", file=sys.stderr, flush=True)

    def reload_due(self, session: str, entry: dict) -> str | None:
        """The mx version to reload a running session to: the one installed for its account, where the session runs an
        older one or none it recorded, is idle, interactive, no dispatched worker and not forked elsewhere, and the hub has
        not typed the reload for that version yet. None otherwise."""
        if entry["status"] not in ("idle", "background") or not entry["interactive"]:
            return None
        account = Path(entry["account"])
        if not (installed := self.front_end.at(account).plugin_installed(account)):
            return None
        have = [v for v in (self.front_end.at(account).plugin_loaded(account, session), self.reloaded.get(session)) if v]
        if any(version_of(v) >= version_of(installed) for v in have) or self.sources.dispatched(int(entry["pid"])):
            return None
        with self.disk.recording():  # unwatched: its transcript, written at every turn, would make every turn a look at every session
            if self.owner.elsewhere_refusal(session):
                return None
        return installed

    def reload_into(self, session: str, entry: dict, version: str) -> str:
        """Type its base harness's reload into the session's pane where it is still idle and its input box is empty, and say so; nothing
        where it was not typed. A turn draws an empty box too, so the registry is asked again right before."""
        pane, _ = self.panes.pane_in(entry)
        if not pane:
            return ""
        typist = self.panes.terminal(entry)
        with self.panes.typing, typist.typing:
            if (self.sources.registry().get(session) or {}).get("status") not in ("idle", "background") or not typist.empty(pane):
                return ""
            adapter = self.sources.adapter_at(entry["account"])
            recorded, before = adapter.plugin_loaded(Path(entry["account"]), session), self.reloaded.get(session)
            if failed := typist.paste(pane, adapter.RELOAD):
                return f"reloading mx in {entry.get('name') or session[:8]}: {failed}"
            self.reloaded[session] = version  # under `typing`, which a restart takes first: no reload typed goes unrecorded
            write_json(self.reloads_file(), self.reloaded)
        named = f"{entry['name']} ({session[:8]}, {pane})" if entry.get("name") else f"{session[:8]} ({pane})"
        return (f"typed {adapter.RELOAD} into {named} for mx {version} (the session's mx record: {recorded or 'none'}; typed before "
                f"for: {before or 'none'})")

    def keep_plugins_current(self) -> None:
        """From the hub's start, reload each session due a newer mx (`reload_due`) whose pane the hub can type into: once
        at the start, then each time the disk watch hears a file RELOADS read change. A session whose box held a draft, or
        whose paste failed, is tried again at its registry's next change, which a turn's start and end make; every
        RELOAD_EVERY seconds where the hub cannot hear the disk."""
        while True:
            self.reload_heard.clear()  # before the look: a change heard during it is looked at again
            self.reload_round()
            self.reload_heard.wait(None if self.disk.watch.on else RELOAD_EVERY)

    def reload_round(self) -> None:
        if self.reloads_unread:
            return
        try:
            with self.disk.reading:
                # read again in the same look while it watched a directory for the first time, which a file written there
                # before the watch took would otherwise wait out until the next change; the units read none of those
                for _ in range(3):
                    due = self.disk.watch.read(RELOADS, lambda: {s: (e, self.reload_due(s, e)) for s, e in self.sources.registry().items()})
                    if not self.disk.watch.fresh:
                        break
                    self.disk.watch.fresh.clear()
        except Exception as e:  # a file changing under the read: the next change reads it again
            print(f"keeping sessions on the newest mx: {e}", file=sys.stderr, flush=True)
            return
        for session, (entry, version) in due.items():
            try:
                if version and (said := self.reload_into(session, entry, version)):
                    print(said, file=sys.stderr, flush=True)
            except Exception as e:  # one session failing it (tmux, an entry of another shape) stops none of the others
                print(f"reloading mx in {session[:8]}: {e}", file=sys.stderr, flush=True)

    def pickup_line(self, handoff: str, jobs: list[dict] = (), quoted: Callable[[str], str] = str) -> str:
        """What starts the new session's first turn: the line the handoff skill gives the user to type, naming the handoff,
        since the mx plugin's SessionStart hook finds none outside the agent repo of the session's working directory.
        Then each job of the session before that tells the new one its end (`carried_jobs`). `quoted` words a command so that
        it pastes as text."""
        line = (f"Continue from {handoff}: first run `{self.handoff_hooks.PICKUP} {handoff}`, which prints the handoff in full, "
                "retires it and links the session pages.")
        if jobs:
            named = ", ".join(f"`{j['job']}` (`{quoted(j['command'])}`)" for j in jobs)
            line += f" The session before you left these jobs running, and a message from each tells you its end: {named}."
        return line

    def handoff_offer(self, entry: dict | None, memo: Memo, jobs: list[dict]) -> dict | None:
        """What a unit's box offers its session, where it runs idle in a pane the hub can type into, in a project with an
        agent repo: {"offer": "hand-off"} with its committed handoff, "behind" where a prompt came after that commit,
        {"offer": "update"} with one edited since, or {"offer": "write"}; a handoff as {"path", "url"}; and the "jobs" a
        hand-off carries to the new session (`carried_jobs`), where there are any, or "unheard" where the new session would not
        hear how what this one left running ended (`unheard`). Looked for only where the registry names
        a pane and the session is idle as its unit shows it, as one idle but for a run it left in the background is: a
        /clear keeps that running."""
        if not entry or self.panes.untyped(entry) or self.sources.shown_state(entry, memo) != "idle" or not entry["pane"]:
            return None
        try:
            offer = self.handoff_state(entry, memo)
            if not offer or not self.pane_held(entry):
                return None
            if offer["offer"] == "hand-off" and self.unheard(entry):
                offer = {**offer, "unheard": True}
            return {**offer, "jobs": carried} if (carried := carried_jobs(jobs)) else offer
        except OSError:
            return None

    def unheard(self, entry: dict) -> bool:
        """Whether something the session left running in the background would tell its end to nobody after a /clear."""
        return entry["status"] == "background" and not self.sources.adapter_at(entry["account"]).CLEAR_CARRIES

    def handoff_state(self, entry: dict, memo: Memo) -> dict | None:
        """The session's handoff, and so what may be done with it: the newest one naming it, in the agent repo
        of its working directory (where the mx plugin's own hook, `checkpoint.py started`, looks) or any other its
        transcript names. It is handed off from while it is committed and unedited since, which `pickup.py` asks; it is
        behind where the user prompted the session after its last commit. None where neither has one, outside any project
        with an agent repo."""
        if not entry.get("cwd"):
            return None
        session = entry["session"]
        handoffs, read = self.handoffs_dir(str(entry["cwd"])), self.sources.transcript_read(session, memo)
        if handoffs is NONE_YET:  # the box offers nothing until it is looked for
            return None
        if not handoffs and not read.handoffs:
            return None
        try:
            named = [Path(h) for h in read.handoffs if os.path.isabs(h)]  # a refused tool call's relative one is none
            found = {p.resolve() for p in [*(self.disk.globbed(handoffs, "*.md") if handoffs else ()), *named] if self.disk.is_file(p)}
            written = [p for p in found if self.handoff_hooks.continuation_of(p.read_text(errors="replace"), session)]
            newest = max(written, key=lambda p: p.stat().st_mtime, default=None)
        except OSError:  # one picked up between the look and the read: looked at again at the next read
            return None
        if not newest:
            return {"offer": "write"}
        at, prompted = self.committed_at(newest), read.prompted
        if at is NONE_YET:
            return None
        if at is None:
            return {"offer": "update", "path": str(newest), "url": self.pages.page_of_path(newest).url, "at": at}
        return {"offer": "hand-off", "path": str(newest), "url": self.pages.page_of_path(newest).url, "at": at,
                "behind": prompted is not None and prompted >= at}

    def handoffs_dir(self, cwd: str):
        """The handoffs directory of a session's working directory, as the hook module last found it (`tracker root`),
        NONE_YET before it has. A working directory's agent repo does not move; one in none is looked for again once one
        may have appeared (agent_marks)."""
        key = ("handoffs", cwd)
        held = self.disk.behind.peek(key)
        return self.disk.behind.get(key, held[0] if held and held[1] else self.agent_marks(cwd), lambda: self.found_handoffs(cwd), NONE_YET)

    def found_handoffs(self, cwd: str) -> Path | None:
        try:
            return self.handoff_hooks.handoffs_of(Path(cwd))
        except OSError:  # the working directory is gone
            return None

    def agent_marks(self, cwd: str) -> tuple:
        """Where an agent repo would appear for a directory in none, as `tracker root` finds one: a repo around it, or an
        agent repo in it or above it. Whether each is there, not its stamp: a repo's `.git` changes at every git command
        that writes in it, and the stamp of a directory listens to every name in it, so the disk watch would read the
        session again at each of them."""
        return tuple(self.disk.exists(d / name) for d in (Path(cwd), *Path(cwd).parents) for name in (".git", "agent/tickets"))

    def committed_at(self, handoff: Path):
        """When the handoff was last committed in its agent repo, as git last said (Behind), NONE_YET before it has; None
        where it never was, or is edited since, which `pickup.py` refuses. Asked of git again only once the file or the
        repo's index has changed, so a handoff left standing costs the rail's reads no git."""
        agent = handoff.parent.parent
        self.disk.looked(handoff)
        self.disk.looked(agent / ".git" / "index")
        try:
            key = tuple((s.st_mtime_ns, s.st_size) for s in (handoff.stat(), (agent / ".git" / "index").stat()))
        except OSError:  # no index of its own to watch (a worktree's agent repo): asked every time
            key = None
        return self.disk.behind.get(("committed", handoff), key, lambda: self.asked_committed(agent, f"handoffs/{handoff.name}"), NONE_YET)

    def asked_committed(self, agent: Path, name: str) -> float | None:
        when = self.sources.git(agent, "log", "-1", "--format=%ct", "--", name, timeout=ASK_WAIT).strip()
        return float(when) if when.isdigit() and not self.sources.git(agent, "status", "--porcelain", "--", name, timeout=ASK_WAIT).strip() else None

    def pane_held(self, entry: dict) -> bool:
        """The session runs in the pane its registry entry names, as `pane_in` checks it, which a click checks again: the
        rail's reads ask tmux as panes_held says."""
        key = (entry.get("tmux"), entry.get("pid"), entry.get("began"))
        at, wait = self.panes_held.get(key, (-math.inf, 0.0))
        if not ((held := self.disk.behind.peek(("pane", key))) and held[1]) and self.clock.time() >= at + wait:
            at, wait = self.panes_held[key] = self.clock.time(), min(max(2 * wait, self.disk.PACE), 600.0)
        held = self.disk.behind.get(("pane", key), at, lambda: self.in_its_pane(entry), False)
        if not held:
            self.disk.looked_until(at + wait)
        return held

    def forget(self, answers: set) -> None:
        """What pane_held keeps for these answers (Behind.prune) goes with them."""
        for key in answers:
            if key[0] == "pane":
                self.panes_held.pop(key[1], None)

    def in_its_pane(self, entry: dict) -> bool:
        try:
            return bool(self.panes.pane_in(entry)[0])
        except (OSError, subprocess.TimeoutExpired):  # no tmux on PATH, or a server that does not answer
            return False

    def hand_off(self, body: dict) -> tuple[int, dict]:
        """Do what the box offered (hand_off_in), and say in one line of the hub's log what was typed where and how it
        ended, whatever it ended in."""
        typed: list[str] = []
        ended = "raised"
        try:
            if why := self.owner.elsewhere_refusal(str(body["unit"])):
                status, answer = 409, {"error": why}
            elif not self.handing_off.acquire(blocking=False):
                status, answer = 409, {"error": "another hand-off is under way; try again once it is done"}
            else:
                try:
                    status, answer = self.hand_off_in(body["unit"], {k: body.get(k) for k in ("offer", "path", "at", "behind", "unheard")}, typed)
                except (OSError, subprocess.TimeoutExpired) as e:  # no tmux on PATH, or a server that does not answer
                    status, answer = 502, {"error": f"tmux: {e}"}
                finally:
                    self.handing_off.release()
            ended = "done" if status == 200 else f"refused ({status}): {answer.get('error')}"
            return status, answer
        except Exception as e:
            ended = f"raised {e!r}"
            raise
        finally:
            print(f"hand-off of {body.get('unit')}, offered {body.get('offer')}: {', then '.join(typed) or 'typed nothing'}; {ended}",
                  file=sys.stderr, flush=True)

    def hand_off_in(self, key: str, shown: dict, typed: list[str]) -> tuple[int, dict]:
        """Do what the box offered, where the session and its handoff are still as they were then: hand off from a fresh
        handoff, or ask for one. Each step is checked before it, and one refused types nothing more; each one typed is
        added to `typed`."""
        entry = self.sources.registry().get(key) if key != LOOSE else None
        if not entry:
            return 409, {"error": "the session has ended"}
        if self.sources.shown_state(entry, Memo()) != "idle":
            doing = f"blocked in its terminal ({entry.get('waiting_for') or 'waiting'})" if entry.get("status") == "waiting" else "working"
            return 409, {"error": f"the session is {doing}; try again once it is idle"}
        state = self.handoff_state(entry, Memo())
        if not state:
            return 409, {"error": "the session's working directory is in no project with an agent repo, where its handoff would go"}
        pane, why = self.panes.pane_in(entry)
        if not pane:
            return 409, {"error": why}
        offered = shown["offer"]
        # a handoff committed again since may say what the user never read
        taken = {"write": ("write",), "update": ("update", "hand-off"), "hand-off": ("hand-off",)}.get(offered, ())
        if state["offer"] not in taken or any(state.get(k) != shown.get(k) for k in ("path", "at", "behind")):
            return 409, {"error": f"the session's handoff has changed since the box offered to {offered}; read what it offers now"}
        if offered != "hand-off":
            if failed := self.typed_step(entry, pane, REQUESTS[offered].format(path=state.get("path")), f"the {offered} request into {pane}", typed):
                return 502, {"error": failed}
            self.disk.watch.ask(key, REGISTRY)
            return 200, {"asked": offered, "pane": pane, "at": self.clock.time()}
        if self.unheard(entry) and not shown["unheard"]:
            return 409, {"error": "a command the session left in the background still runs, and the new session would not hear of its end; "
                                  "hand off again to do it all the same"}
        jobs = carried_jobs(self.sources.session_jobs(self.sources.running_jobs(wait=True), self.sources.registry()).get(entry["session"], []))
        if failed := self.typed_step(entry, pane, "/clear", f"/clear into {pane}", typed):
            return 502, {"error": failed}
        new, why = self.cleared(entry)
        if not new:
            return 409, {"error": f"/clear typed into {pane}, but {why}; nothing more typed"}
        session = new["session"]
        self.pages.adopt(session, str(Path(state["path"]).parent.parent / "tickets"))
        self.disk.watch.ask(key, session, REGISTRY, UNITS)
        pane, why = self.panes.pane_in(new)
        if not pane:
            return 409, {"error": f"/clear typed, and session {session[:8]} started, but {why}; nothing more typed", "unit": session, "at": self.clock.time()}
        if failed := self.typed_step(new, pane, self.pickup_line(state["path"], jobs, self.panes.terminal(new).quoted), f"the pickup line into {pane}, for session {session}", typed):
            return 502, {"error": failed, "unit": session, "at": self.clock.time()}
        return 200, {"unit": session, "view": "/u/" + key_path(session), "pane": pane, "handoff": state["path"], "at": self.clock.time()}

    def typed_step(self, entry: dict, pane: str, text: str, step: str, typed: list[str]) -> str:
        """paste(), adding `step` to `typed` where the text reached the pane, taken or not."""
        failed = self.panes.paste(entry, pane, text)
        if not failed or self.panes.stuck(failed):
            typed.append(step if not failed else f"{step} (not taken)")
        return failed

    def cleared(self, entry: dict) -> tuple[dict | None, str]:
        """The registry entry of the session's process once it names another session, and that session is not working
        (its start's hooks run); else None and why, after clear_wait seconds at most. It is not working once it has a
        transcript, whatever the registry says: a base harness may write a cleared session's first lines once its
        SessionStart hooks have ended, and a session cleared with a run left in the background registers `background` or `busy`
        while that run goes on."""
        pid, deadline, started = int(entry["pid"]), time.monotonic() + self.clear_wait, None
        while True:
            now = next((e for s in self.sources.registry().values() for e in s["processes"] if int(e["pid"]) == pid), None)
            if not now and ((at := self.front_end.base_harness.began(pid)) is None or entry["began"] not in (None, at)):
                return None, "the session's process has exited"
            if now and now["session"] != entry["session"]:
                if now["status"] not in RUNNING or self.sources.transcript(now["session"], Memo()):
                    return now, ""
                started = now
            if time.monotonic() > deadline:
                return None, (f"session {started['session'][:8]} it started was still working after {self.clear_wait:g} s" if started
                              else f"the registry named no new session within {self.clear_wait:g} s")
            time.sleep(0.2)


def version_of(text: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", text))


def carried_jobs(jobs: list[dict]) -> list[dict]:
    """Of a session's jobs, those a hand-off carries to the new session, which their ends are told to: {"job", "command"},
    its first line."""
    return [{"job": j["job"], "command": said_command(j).split("\n")[0]} for j in jobs if j["tells"]]
