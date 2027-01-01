"""Handing a session off: what its box offers, the /clear, and the line that picks the handoff up, on a press or once a session has
committed a handoff that says it goes on from it; and mx's reload, typed into each session once a newer mx is installed."""

import math
import os
import re
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Callable

from ..disk_watch import ASK_WAIT, Disk, Memo, NONE_YET
from ..hub_state import Kept, LOOSE, UNITS, key_path, read_json, write_json
from .facts import REGISTRY, RUNNING, Sources, said_command
from ..pages import Pages
from .ownership import Owner
from .panes import Panes
from .start import BUSY, CHOICES, Settings, Starts


RELOAD_EVERY = 15  # seconds between two looks at every session, where the hub cannot hear the disk
RELOADS = ("reloads",)
"""The disk watch's reader of what makes a session due a reload: the registry, each account's installed mx, and the mx
each session runs."""
CARRY_OUT = ("kept-hand-offs",)
"""The disk watch's reader of what the kept hand-offs wait for, and of what makes the hub keep one itself."""
HELD_EVERY = 15.0
"""Seconds between two tries of a kept hand-off that is due and was refused, as over a draft in the session's input box, which
no file tells the end of; and between two looks at the kept ones where the hub cannot hear the disk."""

REQUESTS = {
    "write": "/mx:handoff Write the handoff for the context that takes over from this one, "
             "and commit it",
    "update": "/mx:handoff Update the handoff you wrote, {path}, to where the work stands now, "
              "and commit it; if nothing has changed, add a line saying it is still current, so that it is committed after this "
              "message",
}
"""What a click types into a session with no fresh handoff, by what the box offered. The request is itself a prompt,
so a handoff is fresh again only once a commit after it touches the file."""


class Handoff:
    """Handing a session off in its pane, and keeping each on the newest mx."""

    def __init__(self, disk: Disk, kept: Kept, sources: Sources, pages: Pages, owner: Owner, panes: Panes, starts: Starts, *, front_end,
                 handoff_hooks, clock, clear_wait: float):
        self.disk, self.kept, self.sources, self.pages, self.owner, self.panes, self.starts = disk, kept, sources, pages, owner, panes, starts
        self.front_end, self.handoff_hooks, self.clock = front_end, handoff_hooks, clock
        self.reload_heard = self.disk.watch.apart(RELOADS)
        """Set by the disk watch once a file RELOADS was read from changed."""
        self.reloaded: dict[str, str] = {}
        """The mx version the hub last typed the reload into a running session for, by the session's id, kept in `reloaded.json`:
        an idle session records the move only at its next prompt, and one on an mx from before that never does."""
        self.reloads_unread = False
        """`reloaded.json` could not be read at the start: no reload is typed, so nothing is written over marks unseen."""
        self.clear_wait = clear_wait
        self.handing_off = threading.Lock()  # one at a time: a second click would type a second /clear into the new context
        self.changing: dict | None = None
        """The registry entry of the session a hand-off is under way of, whose end `changed` tells of."""
        self.changed = threading.Condition()
        self.went: dict[str, str] = {}
        """The context each one the hub handed off from went on in, which the session's record may not name yet."""
        self.kept_heard = self.disk.watch.apart(CARRY_OUT)
        """Set once a kept hand-off may have come due, or one was kept or is to be."""
        self.panes_held: dict[tuple, tuple[float, float]] = {}
        """When tmux was last asked whether a session's registry entry runs in the tmux pane it names, by that entry's pane and
        process, and how long until it is asked again: never, once it does, a pane holding its process for the process's life;
        twice as long each time while it does not, from PACE to ten minutes."""

    def start(self, at_work) -> None:
        """Do from now on what no request asks for. `at_work` is entered for what a restart must not cut in half."""
        for keeps in (self.keep_plugins_current, lambda: self.keep_handing_off(at_work)):
            threading.Thread(target=keeps, daemon=True).start()

    def look(self, reader, read, answers: bool = False):
        """read(), as `reader`'s, and again where a file written in a directory before the disk watch took it would wait out
        until the next change; with `answers`, also until it rests on no answer of a child process still to come, which
        tells the reads of the hub alone."""
        for _ in range(3):
            with self.disk.reading:
                self.disk.looking.passing = False
                got = self.disk.watch.read(reader, read)
                fresh = bool(self.disk.watch.fresh)
                self.disk.watch.fresh.clear()
            if not (fresh or answers and self.disk.looking.passing):
                break
            if answers:
                self.disk.behind.settled(ASK_WAIT)
        return got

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
            due = self.look(RELOADS, lambda: {s: (e, self.reload_due(s, e)) for s, e in self.sources.registry().items()})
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
        """What starts the new context's first turn: the line the handoff skill gives the user to type, naming the handoff,
        since the mx plugin's SessionStart hook finds none outside the agent repo of the session's working directory.
        Then each job of the session before that tells the new one its end (`carried_jobs`). `quoted` words a command so that
        it pastes as text."""
        line = (f"Continue from {handoff}: first run `{self.handoff_hooks.PICKUP} {handoff}`, which prints the handoff in full, "
                "retires it and links the session pages.")
        if jobs:
            named = ", ".join(f"`{j['job']}` (`{quoted(j['command'])}`)" for j in jobs)
            line += f" The context before you left these jobs running, and a message from each tells you its end: {named}."
        return line

    def handoff_offer(self, entry: dict | None, memo: Memo, jobs: list[dict]) -> dict | None:
        """What a unit's box offers its session, at work or not, where it runs in a pane the hub can type into, in a project
        with an agent repo: {"offer": "hand-off"} with its committed handoff, "behind" where a prompt came after that commit,
        {"offer": "update"} with one edited since, or {"offer": "write"}; a handoff as {"path", "url"}; and the "jobs" a
        hand-off carries to the new context (`carried_jobs`), where there are any, or "unheard" where the new context would not
        hear how what this one left running ended (`unheard`); "harness", the base harness it runs on, where a hand-off may pick
        another or other settings of it, and then "background", where it left something running that such a hand-off waits for; and "kept", what of a kept hand-off the box shows
        (`record_of`). Looked for only where the registry names a pane."""
        if not entry or self.panes.untyped(entry) or not entry["pane"]:
            return None
        try:
            offer = self.handoff_state(entry, memo)
            if not offer or not self.pane_held(entry):
                return None
            record = self.record_of(entry)
            if offer["offer"] == "hand-off":
                offer = {**offer, **({"unheard": True} if self.unheard(entry, record.get("on")) else {}),
                         **({} if self.sources.dispatched(int(entry["pid"])) else
                            {"harness": self.sources.adapter_at(entry["account"]).name, **({"background": True} if self.unheard(entry, {"picked": True}) else {})})}
            queued = record.get("asked", 0) > (self.sources.transcript_read(entry["session"], memo).prompted or 0)
            if shown := {k: v for k, v in record.items() if k in ("waits", "held", "failed", "on") or k == "asked" and queued}:
                offer = {**offer, "kept": shown}
            return {**offer, "jobs": carried} if (carried := carried_jobs(jobs)) else offer
        except OSError:
            return None

    def unheard(self, entry: dict, on: dict | None = None) -> bool:
        """Whether something the session left running in the background would tell its end to nobody after a /clear, or would
        be ended by a start in its place, `on` what was picked."""
        return entry["status"] == "background" and (bool(on) or not self.sources.adapter_at(entry["account"]).CLEAR_CARRIES)

    def handoff_state(self, entry: dict, memo: Memo, wait: bool = False) -> dict | None:
        """The session's handoff, and so what may be done with it: the newest one naming it, in the agent repo
        of its working directory (where the mx plugin's own hook, `checkpoint.py started`, looks) or any other its
        transcript names. It is handed off from while it is committed and unedited since, which `pickup.py` asks; it is
        behind where the user prompted the session after its last commit, or asked it for a newer one, which may still be
        queued there. With `wait`, git's answers are waited on, as an action does. None where neither has one, outside any project
        with an agent repo."""
        if not entry.get("cwd"):
            return None
        session = entry["session"]
        handoffs, read = self.handoffs_dir(str(entry["cwd"]), wait), self.sources.transcript_read(session, memo)
        if handoffs is NONE_YET:  # the box offers nothing until it is looked for
            return None
        if not handoffs and not read.handoffs:
            return None
        try:
            named = [Path(h) for h in read.handoffs if os.path.isabs(h)]  # a refused tool call's relative one is none
            found = {p.resolve() for p in [*(self.disk.globbed(handoffs, "*.md") if handoffs else ()), *named] if self.disk.is_file(p)}
            written = [p for p in found if self.handoff_hooks.continuation_of(p.read_text(errors="replace"), session)]
            wrote, newest = max(((p.stat().st_mtime, p) for p in written), default=(0.0, None))
        except OSError:  # one picked up between the look and the read: looked at again at the next read
            return None
        if not newest:
            return {"offer": "write"}
        at, prompted = self.committed_at(newest, wait), max(read.prompted or 0, self.record_of(entry).get("asked", 0))
        if at is NONE_YET:
            return None
        if at is None:
            return {"offer": "update", "path": str(newest), "url": self.pages.page_of_path(newest).url, "at": at}
        return {"offer": "hand-off", "path": str(newest), "url": self.pages.page_of_path(newest).url, "at": at,
                "behind": prompted >= (wrote if int(wrote) == at else at)}  # git keeps whole seconds, and a prompt may open the commit's

    def handoffs_dir(self, cwd: str, wait: bool = False):
        """The handoffs directory of a session's working directory, as the hook module last found it (`tracker root`),
        NONE_YET before it has. A working directory's agent repo does not move; one in none is looked for again once one
        may have appeared (agent_marks)."""
        key = ("handoffs", cwd)
        held = self.disk.behind.peek(key)
        return self.disk.behind.get(key, held[0] if held and held[1] else self.agent_marks(cwd), lambda: self.found_handoffs(cwd), NONE_YET, wait)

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

    def committed_at(self, handoff: Path, wait: bool = False):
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
        return self.disk.behind.get(("committed", handoff), key, lambda: self.asked_committed(agent, f"handoffs/{handoff.name}"), NONE_YET, wait)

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
            return self.front_end.base_harness.holds(entry["pane"], int(entry["pid"]), self.panes.tmux)
        except (OSError, subprocess.TimeoutExpired):  # no tmux on PATH, or a server that does not answer
            return False

    # ---- a hand-off kept until it can be carried out

    def records_file(self) -> Path:
        return self.kept.state / "hand-offs.json"

    def records(self) -> dict[str, dict]:
        """What the hub keeps of hand-offs, by session: its process ("pid", "began"), and of "asked", when a request for a
        handoff was last typed into it at work; "waits", since when a hand-off is kept; "on", what that one goes on in, where that was
        picked; "held", why that one, due, was refused last;
        "failed", what one carried out came to where it stopped after its /clear; "spent", the commit time of the handoff
        that was taken back or failed last, which the hub hands off from no more unasked."""
        self.disk.looked(self.records_file())
        return read_json(self.records_file()) or {}

    def record_of(self, entry: dict, records: dict[str, dict] | None = None) -> dict:
        """What is kept for the session of a registry entry, for as long as its process runs: a session resumed later is
        handed off by no press from before. A failure is its process's, which the /clear gave another session, and what is
        `spent` the session's, whichever process it runs in."""
        records = self.records() if records is None else records
        of = {s: r for s, r in records.items() if (r["pid"], r["began"]) == (entry["pid"], entry["began"])}
        return {**{k: v for k, v in records.get(entry["session"], {}).items() if k == "spent"},
                **{"failed": r["failed"] for r in of.values() if "failed" in r}, **of.get(entry["session"], {})}

    def keep(self, entry: dict, **said) -> None:
        """Change what is kept for the entry's session, None dropping a field, and let go of what another session of its
        process had, but for a failure `said` does not drop, and of every process that ended, but for what is `spent`."""
        runs = lambda r: (now := self.front_end.base_harness.began(int(r["pid"]))) is not None and r["began"] in (None, now)
        of = {k: entry[k] for k in ("pid", "began")}
        with self.kept.lock:
            held = self.records()
            mine = {k: v for k, v in {**self.record_of(entry, held), **of, **said}.items() if v is not None or k in of}
            stays = lambda r: runs(r) and ({k: r[k] for k in of} != of or "failed" in r and "failed" not in said)
            left = {s: r if stays(r) else {k: r[k] for k in (*of, "spent") if k in r} for s, r in held.items() if s != entry["session"]}
            others = {s: r for s, r in left.items() if r.keys() - of.keys()}
            write_json(self.records_file(), {**others, **({entry["session"]: mine} if mine.keys() - of.keys() else {})})

    def keep_handing_off(self, at_work) -> None:
        """From the hub's start, carry out each kept hand-off once it is due (`due`): looked at whenever the disk watch hears
        a file change that one waits on."""
        while True:
            self.kept_heard.clear()  # before the look: a change heard during it is looked at again
            refused = self.carry_round(at_work)
            self.kept_heard.wait(None if self.disk.watch.on and not refused else HELD_EVERY)
            time.sleep(self.disk.SETTLE)  # a turn that ends on a queued prompt starts the next at once

    def carry_round(self, at_work) -> bool:
        """Keep a hand-off for each session that committed a handoff it goes on from, and carry out what is due; whether some of it was
        refused, or could not be read, and is to be tried again."""
        try:
            renewing, due = self.look(CARRY_OUT, lambda: (self.renewing(live := self.sources.registry()), self.due(live)), answers=True)
            for entry in renewing:
                self.keep(entry, waits=self.clock.time(), held=None, failed=None)
                self.kept_heard.set()
        except Exception as e:  # a file changing under the read
            print(f"kept hand-offs: {e}", file=sys.stderr, flush=True)
            return True
        refused = False
        for entry, offer, record in due:
            try:
                with at_work():
                    refused |= self.carried_out(entry, offer, record)
            except Exception as e:  # one session failing it stops none of the others
                print(f"the kept hand-off of {entry['session']}: {e}", file=sys.stderr, flush=True)
                refused = True
        return refused

    def due(self, live: dict[str, dict]) -> list[tuple[dict, dict, dict]]:
        """Of the running sessions `live`, by their registry entries, each a hand-off is kept for whose turn has ended, whose
        handoff is fresh and which leaves nothing running unheard, as its registry entry, what its box offers and what is
        kept."""
        records = self.records()
        kept = [(entry, record) for entry in live.values() if "waits" in (record := self.record_of(entry, records))]
        return [(entry, offer, record) for entry, record in kept if self.sources.shown_state(entry, Memo()) == "idle"
                and (offer := self.fresh(entry)) and not self.unheard(entry, record.get("on"))]

    def renewing(self, live: dict[str, dict]) -> list[dict]:
        """The registry entry of each of these sessions the hub is to keep a hand-off for itself: with a fresh handoff that says
        the session goes on from it and is not `spent`, at work or not."""
        records = self.records()
        return [entry for entry in live.values() if "waits" not in (record := self.record_of(entry, records))
                and (offer := self.goes_on_from(entry)) and offer["at"] != record.get("spent")]

    def fresh(self, entry: dict) -> dict | None:
        """What the session's box offers where that is to hand off from a fresh handoff."""
        offer = self.handoff_state(entry, Memo())
        return offer if offer and offer["offer"] == "hand-off" and not offer["behind"] else None

    def goes_on_from(self, entry: dict) -> dict | None:
        """What the session's box offers where that is to hand off from a fresh handoff which says that the session goes on from it.
        A dispatched worker's is its dispatcher's to read."""
        if not entry["interactive"] or not entry["pane"] or not entry.get("cwd") or self.panes.untyped(entry):
            return None
        with self.disk.recording():  # unwatched: its transcript, written at every step of a turn, whose end the registry tells of
            offer = self.handoff_state(entry, Memo())
        if isinstance(handoffs := self.handoffs_dir(str(entry["cwd"])), Path):
            self.disk.globbed(handoffs, "*.md")
        if not offer or "path" not in offer:
            return None
        self.committed_at(Path(offer["path"]))  # a commit of it is heard while the session is at work too
        if offer["offer"] != "hand-off" or offer["behind"] or not self.handoff_hooks.goes_on_here(Path(offer["path"]).read_text(errors="replace")):
            return None
        return None if self.sources.dispatched(int(entry["pid"])) or self.owner.elsewhere_refusal(entry["session"]) else offer

    def carried_out(self, entry: dict, offer: dict, record: dict) -> bool:
        """Carry out a kept hand-off, and tell the tabs of the session it started; whether it was refused with nothing
        typed, and so stays kept."""
        typed: list[str] = []
        status, answer = self.hand_off({"unit": entry["session"], **offer, "on": record.get("on")}, typed, record)
        if status != 200 and typed:
            entry = self.sources.registry().get(answer.get("unit"), entry)
            self.keep(entry, waits=None, held=None, on=None, failed=f"{answer['error']}; the handoff is {offer['path']}", spent=offer["at"])
        elif status != 200 and "waits" in (now := self.record_of(entry)) and now.get("held") != answer["error"]:
            self.keep(entry, held=answer["error"])
        if new := answer.get("unit"):
            self.kept.broadcast({"type": "handed-off", "unit": entry["session"], "to": new})
        return status != 200 and not typed

    # ---- a click

    def hand_off(self, body: dict, typed: list[str] | None = None, unattended: dict | None = None) -> tuple[int, dict]:
        """Do what the box offered (hand_off_in), and say in one line of the hub's log what was typed where and how it
        ended, whatever it ended in. `unattended`: the record of a kept one carried out, which waits for another under way,
        and whose refusal is said once."""
        typed = [] if typed is None else typed
        ended, again = "raised", False
        try:
            if why := self.owner.elsewhere_refusal(str(body["unit"])):
                status, answer = 409, {"error": why}
            elif not unattended and (said := self.pressed_alone(body)):
                status, answer = said
            elif not self.handing_off.acquire(blocking=bool(unattended)):
                status, answer = 409, {"error": "another hand-off is under way; try again once it is done"}
            else:
                self.changing = self.sources.registry().get(body["unit"])
                try:
                    status, answer = self.hand_off_in(body["unit"], {k: body.get(k) for k in ("offer", "path", "at", "behind", "unheard", "on", "ask")}, typed, unattended)
                except (OSError, subprocess.TimeoutExpired) as e:  # no tmux on PATH, or a server that does not answer
                    status, answer = 502, {"error": f"tmux: {e}"}
                finally:
                    with self.changed:
                        self.changing = None
                        self.changed.notify_all()
                    self.handing_off.release()
            ended = "done" if status == 200 else f"refused ({status}): {answer.get('error')}"
            again = bool(unattended) and not typed and unattended.get("held") == answer.get("error")
            return status, answer
        except Exception as e:
            ended = f"raised {e!r}"
            raise
        finally:
            if not again:
                print(f"hand-off of {body.get('unit')}, offered {body.get('offer')}: {', then '.join(typed) or 'typed nothing'}; {ended}",
                      file=sys.stderr, flush=True)

    def pressed_alone(self, body: dict) -> tuple[int, dict] | None:
        """What a press that types nothing came to, whatever other hand-off is under way: a kept one taken back, or one kept,
        of a session at work or shown so (`working`) by the box it was pressed in. None for any other press."""
        entry = self.sources.registry().get(body["unit"])
        if not entry or body["offer"] not in ("take-back", "hand-off"):
            return None
        if body["offer"] == "take-back":
            at = (self.handoff_state(entry, Memo(), wait=True) or {}).get("at")
            with self.kept.lock:
                if not self.record_of(entry).keys() & {"waits", "failed"}:
                    return 409, {"error": "no hand-off of the session is kept"}
                self.keep(entry, waits=None, held=None, on=None, failed=None, spent=at)
            return 200, {"taken_back": True}
        on = body.get("on")
        if on and isinstance(why := self.goes_on_in(entry, on), str):
            return 400, {"error": why}
        if not body.get("working") and self.sources.shown_state(entry, Memo()) == "idle" and not (on and self.unheard(entry, on)):
            return None
        if (self.handoff_state(entry, Memo(), wait=True) or {}).get("offer") not in ("hand-off", "update"):
            return 409, {"error": "the session has no handoff any more; read what its box offers now"}
        self.keep(entry, waits=self.clock.time(), held=None, on=on or None, failed=None)
        self.kept_heard.set()
        return 200, {"kept": True}

    def goes_on_in(self, entry: dict, on: dict) -> Settings | str:
        """What `on`, as it was picked, has the next context started with, or why it cannot be."""
        if self.sources.dispatched(int(entry["pid"])):
            return "a dispatched worker runs on what its dispatcher picked"
        here = self.sources.adapter_at(entry["account"])
        return self.starts.settings({"account": entry["account"] if on.get("harness") in (None, here.name) else "", "harness": here.name, **on})

    def filled_in(self, entry: dict, settings: Settings) -> Settings:
        """The settings with what was not picked as the session runs now, where they stay on its base harness and the model
        picked takes it."""
        here = self.sources.adapter_at(entry["account"])
        if settings.adapter.name != here.name:
            return settings
        transcript = self.sources.transcript(entry["session"], Memo())
        takes = {"effort": here.OFFERED.get(settings.picked["model"], here.EFFORTS), "mode": here.MODES}
        ran = {k: v for k, v in (here.ran_with(transcript) if transcript else {}).items() if k not in takes or v in takes[k]}
        return settings._replace(picked={k: settings.picked[k] or ran.get(k, "") for k in CHOICES})

    def hand_off_in(self, key: str, shown: dict, typed: list[str], unattended: dict | None) -> tuple[int, dict]:
        """Do what the box offered, where the session and its handoff are still as they were then: hand off from a fresh
        handoff, or ask for one. At work, a request waits its turn in the session, where its base harness queues.
        Each step is checked before it, and one refused types nothing more; each one typed is added to `typed`."""
        entry = self.sources.registry().get(key) if key != LOOSE else None
        if not entry:
            return 409, {"error": "the session has ended"}
        offered = shown["offer"]
        working = self.sources.shown_state(entry, Memo()) != "idle"
        queues = entry["status"] != "waiting" and self.sources.adapter_at(entry["account"]).QUEUES
        if working and (offered == "hand-off" or not queues):
            doing = f"blocked in its terminal ({entry.get('waiting_for') or 'waiting'})" if entry.get("status") == "waiting" else "working"
            return 409, {"error": f"the session is {doing}; try again once it is idle"}
        state = self.handoff_state(entry, Memo(), wait=True)
        if not state:
            return 409, {"error": "the session's working directory is in no project with an agent repo, where its handoff would go"}
        pane, why = self.panes.pane_in(entry)
        if not pane:
            return 409, {"error": why}
        # a handoff committed again since may say what the user never read
        taken = {"write": ("write",), "update": ("update", "hand-off"), "hand-off": ("hand-off",)}.get(offered, ())
        if state["offer"] not in taken or any(state.get(k) != shown.get(k) for k in ("path", "at", "behind")):
            return 409, {"error": f"the session's handoff has changed since the box offered to {offered}; read what it offers now"}
        if offered != "hand-off":
            asked = self.clock.time()  # before it is typed, so that the prompt it becomes is no earlier
            if failed := self.typed_step(entry, pane, REQUESTS[offered].format(path=state.get("path")), f"the {offered} request into {pane}", typed):
                return 502, {"error": failed}
            if working:
                self.keep(entry, asked=asked)
            self.disk.watch.ask(key, REGISTRY)
            return 200, {"asked": offered, "pane": pane, "queued": working, "at": self.clock.time()}
        if not shown["on"] and self.unheard(entry) and not shown["unheard"]:
            return 409, {"error": "a command the session left in the background still runs, and the new context would not hear of its end; "
                                  "hand off again to do it all the same"}
        jobs = carried_jobs(self.sources.session_jobs(self.sources.running_jobs(wait=True), self.sources.registry()).get(entry["session"], []))
        if shown["on"]:
            return self.started_in_its_place(entry, pane, state, jobs, shown, typed, unattended)
        typist = self.panes.terminal(entry)
        with self.panes.typing, typist.typing:
            if unattended and (why := self.untimely(entry, pane, typist)):
                return 409, {"error": why}
            read = bool(unattended) or typist.holds_nothing(pane)  # else what it shows after the /clear says nothing: it may draw no box
            try:
                failed = self.typed_step(entry, pane, "/clear", f"/clear into {pane}", typed)
            finally:
                if unattended and not typed:
                    self.keep(entry, waits=unattended["waits"])
            if failed:
                return 502, {"error": failed}
        self.keep(entry, asked=None, waits=None, held=None, failed=None, spent=None)
        new, why = self.cleared(entry)
        if not new:
            return 409, {"error": f"/clear typed into {pane}, but {why}; nothing more typed"}
        session = self.went[key] = new["session"]
        self.pages.adopt(session, str(Path(state["path"]).parent.parent / "tickets"))
        self.disk.watch.ask(key, session, REGISTRY, UNITS)
        pane, why = self.panes.pane_in(new)
        if not pane:
            return 409, {"error": f"/clear typed, and session {session[:8]} started, but {why}; nothing more typed", "unit": session, "at": self.clock.time()}
        with self.panes.typing, typist.typing:
            if read and not typist.holds_nothing(pane):  # typed since the /clear, which the user sends themselves
                return 409, {"error": f"the input box in tmux pane {pane} holds something, so the new context was not told to go on; "
                                      "it picks the handoff up with the next message", "unit": session, "at": self.clock.time()}
            if failed := self.typed_step(new, pane, self.pickup_line(state["path"], jobs, typist.quoted), f"the pickup line into {pane}, for session {session}", typed):
                return 502, {"error": failed, "unit": session, "at": self.clock.time()}
        return 200, {"unit": session, "view": "/u/" + key_path(session), "pane": pane, "handoff": state["path"], "at": self.clock.time()}

    def started_in_its_place(self, entry: dict, pane: str, state: dict, jobs: list[dict], shown: dict, typed: list[str],
                             unattended: dict | None) -> tuple[int, dict]:
        """Hand off to what was picked (`shown["on"]`): end the session's process and start that in its pane, with the line that
        picks the handoff up as its first prompt. What ends it with nothing to take over shows as the session's unexpected close,
        with its resume."""
        if isinstance(settings := self.goes_on_in(entry, shown["on"]), str):
            return 400, {"error": settings}
        if self.unheard(entry, shown["on"]):
            return 409, {"error": "what the session left running in the background would end with its process; try again once it has ended"}
        if not os.path.isdir(entry["cwd"]):
            return 409, {"error": f"the directory the session runs in, {entry['cwd']}, is gone"}
        adapter, account, picked = self.filled_in(entry, settings)
        typist, session = self.panes.terminal(entry), str(uuid.uuid4())
        line = self.pickup_line(state["path"], jobs, adapter.terminal(self.panes.tmux).quoted)
        if not self.starts.starting.acquire(timeout=self.starts.START_QUEUE):
            return 409, {"error": BUSY}
        try:
            with self.panes.typing, typist.typing:
                if draft := typist.held(pane):
                    return 409, {"error": f"the input box in tmux pane {pane} holds something, which would be lost: {draft}"}
                if unattended and (why := self.untimely(entry, pane, typist)):
                    return 409, {"error": why}
            self.went[entry["session"]] = session  # a message to it waits for the line to be typed first
            try:
                code, answer = self.starts.launch(
                    session, Path(entry["cwd"]), adapter, adapter.started(session, Path(account), picked, line), line, str(shown["ask"] or ""),
                    prompted=adapter.NAMES_ITS_SESSIONS, into=pane, opened=lambda: typed.append(f"{adapter.NAME} started in {pane} in place of the session"))
            finally:
                if not typed:
                    self.went.pop(entry["session"], None)
                    if unattended:
                        self.keep(entry, waits=unattended["waits"])
        finally:
            self.starts.starting.release()
        new = answer.get("unit")
        if typed:
            self.keep(entry, asked=None, waits=None, held=None, on=None, failed=None, spent=None if new else state["at"])
        if typed and not new:
            self.went.pop(entry["session"], None)
            self.front_end.killed.keep_killed({
                "id": entry["session"], "harness": self.sources.adapter_at(entry["account"]).name, "home": entry["account"], "cwd": entry["cwd"],
                "name": entry.get("name") or "", "at": self.clock.time(), "cause": f"its hand-off to {adapter.NAME} failed: {answer['error']}"})
        if new:
            self.went[entry["session"]] = new
            self.pages.adopt(new, str(Path(state["path"]).parent.parent / "tickets"))
            self.disk.watch.ask(entry["session"], new, REGISTRY, UNITS)
        return code, {**answer, "handoff": state["path"]}

    def say(self, body: dict) -> tuple[int, dict]:
        """Type the user's words into the unit's session (`Panes.type_into`), into the context it goes on in where a hand-off of it
        is due or under way: the one about to go answers nothing more."""
        unit = body["unit"]
        own = lambda: {s: e for s, e in self.sources.registry().items() if s == unit}
        for entry in self.renewing(own()):
            self.keep(entry, waits=self.clock.time(), held=None, failed=None)
        if self.due(own()):
            time.sleep(self.disk.SETTLE)  # as `keep_handing_off`
            for entry, offer, record in self.due(own()):
                self.carried_out(entry, offer, record)
        while True:
            with self.changed:
                self.changed.wait_for(lambda: not self.changes(self.now_in(unit)))
            with self.panes.typing:
                if not self.changes(to := self.now_in(unit)):  # one begun since types nothing before this has
                    return self.panes.type_into({**body, "unit": to})

    def changes(self, context: str) -> bool:
        """Whether a hand-off is under way of a context, or is still to start the first turn of it."""
        of, now = self.changing, self.sources.registry().get(context)
        return bool(of) and (context in (of["session"], self.went.get(of["session"])) or bool(now) and now["pid"] == of["pid"])

    def now_in(self, unit: str) -> str:
        """The context a session goes on in, `unit` where that one still runs."""
        live = self.sources.registry()
        while unit not in live and unit in self.went:
            unit = self.went[unit]
        return unit if unit in live else next(reversed(self.sources.contexts_of(unit)), unit)

    def untimely(self, entry: dict, pane: str, typist) -> str:
        """Why a kept hand-off types no /clear now, looked at right before, since nobody looks on: a draft in the input box, a
        turn begun since it came due, or the press taken back. Where it types, it can be taken back no more."""
        if not typist.holds_nothing(pane):
            return f"the input box in tmux pane {pane} holds something"
        now = self.sources.registry().get(entry["session"])
        if not now or self.sources.shown_state(now, Memo()) != "idle":  # a turn draws an empty box too
            return "the session went to work again"
        with self.kept.lock:
            if "waits" not in self.record_of(entry):
                return "it was taken back"
            self.keep(entry, waits=None)
        return ""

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
                              else f"the registry named no new context within {self.clear_wait:g} s")
            time.sleep(0.2)


def version_of(text: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", text))


def carried_jobs(jobs: list[dict]) -> list[dict]:
    """Of a session's jobs, those a hand-off carries to the new context, which their ends are told to: {"job", "command"},
    its first line."""
    return [{"job": j["job"], "command": said_command(j).split("\n")[0]} for j in jobs if j["tells"]]
