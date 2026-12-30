"""Whose a session is: the copies of other hosts' sessions, the fork and release records, and why this host may not act on
one. It only reads."""

import json
import os
import pwd
import urllib.parse
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from ..disk_watch import Disk, Memo
from ..hub_state import Kept, read_json
from .facts import Sources
from ..pages import PAGES


USER = pwd.getpwuid(os.getuid()).pw_name

FORK_RECORD = "forked-from.json"
"""In a session fork's page directory, the session it forks: {"host", "session", "point", "pulled", "at", "on", "page"},
`point` the size in bytes of the copy of the transcript it started from, `pulled` when that copy was pulled, `on` the
host it was forked on, and `page` where that host keeps the copy of the forked session's page directory. It travels with
the fork's page directory, so the forked session's own host learns of the fork at its next pull of the forking host."""


@dataclass(frozen=True)
class Copy:
    """The session copy of a host's sessions run by this hub's user, as its last pull left it."""

    root: Path
    """`<copies>/<host>/<user>/`, laid out as that user's home."""
    home: str
    """That home on its own host, where its hub serves its pages from."""
    at: float
    """When the last pull read it."""


RELEASE = ".release.json"
"""Beside a session's transcript, `<session id>.release.json`: the session owner's release of it, {"to", "at", "from",
"unit"}, `to` the host it was released to, `from` the one that released it, and `unit` its unit's state there, which
the receiving host takes with the session. Written once the session's process is closed, so a pull that copies it has
copied the transcript whole."""


class Owner:
    """Whose each session is, as this host's records and its copies of the other hosts' sessions say. It only reads."""

    def __init__(self, disk: Disk, kept: Kept, sources: Sources, *, front_end, copies: Path):
        self.disk, self.kept, self.sources, self.front_end = disk, kept, sources, front_end
        self.copies = copies
        """Where the session copies are (--copies): `<host>/<user>/`, laid out as that user's home there, beside
        `<host>/<user>.pulled.json`, what the last pull of it recorded."""
        self.fork_look: tuple[tuple, dict[tuple[str, str], dict]] = ((), {})
        self.written_after: dict[tuple[Path, int], tuple[int, int]] = {}
        """What wrote_after counted of a transcript past a point: (bytes read, turns ended), the bytes up to a whole line."""

    def copy_of(self, host: str) -> Copy | None:
        """The copy of the host's sessions run by this hub's own user, the one whose sessions the host's hub shows, once a
        pull has finished one: as the pull recorded it beside the copy. The host's workers' copies are not the hub's."""
        root = self.copies / host / USER
        self.disk.looked(root.with_name(f"{USER}.pulled.json"))
        try:
            said = json.loads(root.with_name(f"{USER}.pulled.json").read_text())
            found = Copy(root, str(said["home"]), float(said["at"]))
        except (OSError, ValueError, KeyError, TypeError):
            return None
        return found if "/" not in host and root.is_dir() else None

    def workers_homes(self) -> list[tuple[str, str, Path]]:
        """The host, the user and the copy of each home that is another user's than this hub's: a worker's, which no hub shows."""
        return [(pulled.parent.name, user, pulled.with_name(user)) for pulled in sorted(self.copies.glob("*/*.pulled.json"))
                if (user := pulled.name.removesuffix(".pulled.json")) != USER]

    def copied(self, host: str, session: str, memo: Memo) -> dict | None:
        """A session as the host's copy holds it: {"state", "at", "transcript", "copy", "account"}, `account` the name of
        its account's directory and `at` when the copy was pulled. None where the copy holds no transcript of it."""
        if not (c := self.copy_of(host)):
            return None
        held = memo.once(("copied", c.root), lambda: [self.front_end.at(home).transcripts(home) for home in self.front_end.homes_in(c.root)])
        if not (paths := [path for by in held for path in by.get(session, ())]):
            return None
        path = self.front_end.newest(paths)
        return {"state": self.copied_registry(c, memo).get(session, {"state": "ended"})["state"], "at": c.at, "transcript": path,
                "copy": c, "account": self.front_end.of(path).home_of(path).name}

    def copied_registry(self, c: Copy, memo: Memo) -> dict[str, dict]:
        """Each session the copy's registry names, by its id: {"state", `idle` where its registry status is and `working`
        for any other, "person", whether a person types into it, as adopt_running tells}. Once per read of the hub."""
        return memo.once(("registry", c.root), lambda: {
            s.id: {"state": "idle" if s.state == "idle" else "working", "person": s.interactive}
            for home in self.front_end.homes_in(c.root) for s in self.front_end.registered(home)})

    def copy_of_path(self, host: str, path: str) -> Path | None:
        """The copy of a file of the host's session page directories, by the path the host's hub serves it at; None for
        any other path, a `..` climbing out of one included."""
        if not (c := self.copy_of(host)) or not Path(path).is_relative_to(c.home):
            return None
        local, root = (c.root / Path(path).relative_to(c.home)).resolve(), c.root.resolve()
        inside = local.relative_to(root).parts if local.is_relative_to(root) else ()
        return local if inside[1:2] == (PAGES,) and root / inside[0] in self.front_end.homes_in(root) else None

    def copy_page_session(self, path: Path) -> tuple[str, str] | None:
        """The host and session of a page directory in the session copies, where `path` is that directory or its page:
        what a fork's page links, for the session it forks."""
        try:
            parts = path.resolve().relative_to(copies := self.copies.resolve()).parts
        except ValueError:
            return None
        if len(parts) in (5, 6) and copies.joinpath(*parts[:3]) in self.front_end.homes_in(copies.joinpath(*parts[:2])) and parts[3] == PAGES and parts[5:] in ((), ("index.html",)):
            return parts[0], parts[4]
        return None

    def forks(self, memo: Memo | None = None) -> dict[tuple[str, str], dict]:
        """Every fork record this host holds, its own forks' and those the session copies carry, by the host and session
        each forks, the latest fork of a session only. A look stands while no page directory comes or goes: a record is
        written once, in a directory that appears with it, as a fork makes it and a pull copies it."""
        return (Memo() if memo is None else memo).once("forks", self.look_for_forks)

    def look_for_forks(self) -> dict[tuple[str, str], dict]:
        copies = (home for root in self.disk.globbed(self.copies, f"*/{USER}/") for home in self.front_end.homes_in(root))
        places = [pages for home in (*self.sources.accounts(), *copies) if self.disk.is_dir(pages := home / PAGES)]
        seen = tuple(sorted((str(p), self.disk.stamp(p)) for p in places))
        if seen != self.fork_look[0]:
            self.fork_look = seen, fork_records(places)
        return self.fork_look[1]

    def forked_mark(self, host: str, session: str | None, transcript: Path | None, memo: Memo | None = None) -> dict | None:
        """A session forked from its copy, as its unit shows it: where and as what it was forked, and what its transcript
        holds past the point the fork started from ("after": {"bytes", "turns"}, the turns that ended there), None where it
        is not read."""
        said = self.forks(memo).get((host, session)) if session else None
        if not said:
            return None
        return {"on": said["on"], "session": said["fork"], "at": said["at"], "pulled": said["pulled"],
                "after": self.wrote_after(transcript, said["point"]) if transcript else None}

    def wrote_after(self, transcript: Path, point: int) -> dict | None:
        """What the transcript holds past `point`: its bytes, and the turns of its main thread that ended there. It only
        grows, so a count is read on from where it stopped."""
        try:
            size = transcript.stat().st_size
            read, turns = self.written_after.get((transcript, point), (0, 0))
            if size < point + read:  # rewritten, not grown
                read, turns = 0, 0
            with transcript.open("rb") as f:
                f.seek(point + read)
                added = f.read(size - point - read)
        except OSError:
            return None
        whole = added[:added.rfind(b"\n") + 1]
        turns += self.front_end.of(transcript).turns_ended(whole)
        self.written_after[transcript, point] = read + len(whole), turns
        return {"bytes": max(0, size - point), "turns": turns}

    def forked_refusal(self, session: str) -> str | None:
        """Why nothing more goes into a session of this host's that was forked from its copy elsewhere: the two would
        each go on from one history."""
        said = self.forks().get((self.sources.host, session))
        if not said:
            return None
        return (f"the session was forked on {said['on']} at {utc(said['at'])}, as {said['fork'][:8]}, while this host did not answer; "
                "it goes on there, and nothing more is typed into it here")

    def fork_sources(self) -> dict[str, str]:
        """The sessions whose transcripts this host keeps only as the copies a fork of it started from, by id, with the
        host each is of."""
        held = read_json(self.kept.state / "fork-sources.json")
        return held if isinstance(held, dict) else {}

    def release_beside(self, transcript: Path | None) -> dict | None:
        """The release written beside a transcript, this host's own or a copy's: {"to", "at", "from", "unit"}."""
        if not transcript:
            return None
        self.disk.looked(beside := transcript.with_name(transcript.stem + RELEASE))
        try:
            said = json.loads(beside.read_text())
            return {"to": str(said["to"]), "at": float(said["at"]), "from": str(said["from"]),
                    "unit": said["unit"] if isinstance(said.get("unit"), dict) else None}
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def own_release(self, session: str, memo: Memo | None = None) -> dict | None:
        """This host's release of one of its sessions to another host, where it made one and has not taken it back. A
        release the receiver has since made back to this host, as a copy holds it, takes it back: the session is this host's
        again, to take over at its resume."""
        said = self.release_beside(self.sources.transcript(session, Memo() if memo is None else memo))
        if said and (back := self.released_here(session)) and back[1]["at"] > said["at"]:
            return None
        return said

    def released_mark(self, session: str | None, memo: Memo) -> dict | None:
        """A session this host released, as its unit shows it: {"to", "at"}."""
        said = self.own_release(session, memo) if session else None
        return {"to": said["to"], "at": said["at"]} if said else None

    def elsewhere_refusal(self, session: str) -> str | None:
        """Why nothing more goes into a session of this host's, typed, handed off, reloaded or resumed: it was forked from
        its copy elsewhere, or released to another host."""
        if why := self.forked_refusal(session):
            return why
        return released_words(self.own_release(session))

    def owner_refusal(self, session: str) -> str | None:
        """Why this host does not resume the session under its id, naming the host that does, where it knows one: only the
        session owner, the host whose own transcripts hold it unreleased, resumes it."""
        if why := released_words(self.own_release(session)):
            return why
        if self.sources.own_transcripts(session):
            return None
        for host in sorted(p.name for p in self.copies.glob("*") if p.is_dir()):
            if found := self.copied(host, session, Memo()):
                said = self.release_beside(found["transcript"])
                if not said:
                    return f"the session is {host}'s, whose own transcripts hold it; resume it there, or have {host} release it here"
                return f"{host} released the session to {said['to']} at {utc(said['at'])}; it resumes there"
        return "this host keeps no transcript of the session, so there is nothing to resume"

    def released_here(self, session: str) -> tuple[dict, dict] | None:
        """The latest release of the session to this host that a session copy holds: the copy (as `copied` finds it) and the
        release."""
        best = None
        for root in sorted(p for p in self.disk.globbed(self.copies, "*") if p.is_dir()):
            found = self.copied(root.name, session, Memo())
            said = found and self.release_beside(found["transcript"])
            if said and said["to"] == self.sources.host and (not best or said["at"] > best[1]["at"]):
                best = found, said
        return best

    def marked(self, host: str, body: dict) -> dict:
        """A peer's answer about its units, each of whose sessions was forked here marked so ("forked", as forked_mark
        has it, read from this host's copy of the peer) where the peer does not say so itself yet: it learns of the fork
        at its next pull of this host."""
        def mark(u: dict) -> dict:
            if u.get("forked") or not (said := self.forks().get((host, u.get("session")))) or said["on"] != self.sources.host:
                return u
            found = self.copied(host, u["session"], Memo())
            return {**u, "forked": self.forked_mark(host, u["session"], found["transcript"] if found else None)}
        if "units" in body:
            return {**body, "units": [mark(u) for u in body["units"]]}
        return mark(body)

    def relayed_refusal(self, host: str, body: bytes) -> str | None:
        """Why the relay types nothing into a peer's session that was forked here, before the peer knows it was."""
        try:
            unit = str(json.loads(body or b"{}").get("unit"))
        except (ValueError, AttributeError):
            return None
        return self.forked_here(host, unit)

    def forked_here(self, host: str, unit: str) -> str | None:
        """Why nothing more goes into a peer's session, where it was forked here."""
        said = self.forks().get((host, unit))
        return f"the session was forked here as {said['fork'][:8]}; it goes on there, and nothing more goes into it on {host}" if said else None


def copy_page(session: str, found: dict) -> str | None:
    """Where the host's hub serves the session's page, where its copy holds one."""
    c = found["copy"]
    rel = Path(found["account"]) / PAGES / session / "index.html"
    return "/f" + urllib.parse.quote(f"{c.home.rstrip('/')}/{rel}") if (c.root / rel).is_file() else None


def copy_mark(found: dict) -> dict:
    return {"state": found["state"], "at": found["at"]}


def fork_records(places: list[Path]) -> dict[tuple[str, str], dict]:
    found: dict[tuple[str, str], dict] = {}
    for record in (r for place in places for r in place.glob(f"*/{FORK_RECORD}")):
        try:
            said = json.loads(record.read_text())
            key = str(said["host"]), str(said["session"])
            said = {"on": str(said["on"]), "fork": record.parent.name, "at": float(said["at"]), "pulled": float(said["pulled"]),
                    "point": int(said["point"])}
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if key not in found or said["at"] > found[key]["at"]:
            found[key] = said
    return found


def utc(at: float) -> str:
    return datetime.fromtimestamp(at, UTC).strftime("%Y-%m-%d %H:%M UTC")


def id_refusal(value: str) -> str | None:
    """Why a value is no session id, where it is none."""
    try:
        uuid.UUID(value)
    except ValueError:
        return f"{value!r} is no session id"
    return None


def released_words(said: dict | None) -> str | None:
    """Why a session this host released goes on elsewhere: whose it is now."""
    return said and f"this host released the session to {said['to']} at {utc(said['at'])}; it is {said['to']}'s now, and resumes there"
