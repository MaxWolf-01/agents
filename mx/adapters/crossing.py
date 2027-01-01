"""What two machines owe each other of jobs and mail, and what each says to the other until neither owes anything.

A session's mailbox is on the one machine that has the session (`operation_record.gone_to`); a job's end is made on the machine the job runs on.
So each machine keeps what it owes another, in files:

    links/out/<session id>/      messages for a session another machine has (`mailbox.box`), each kept until that machine
                                 has it on its disk
    links/jobs/<job id>.json     a job elsewhere whose end a session waits for:
                                 {"id", "job", "machine", "session", "state": "waits|told", "silent": bool, "status": str, "at": float};
                                 its id is one of this machine's until the other says the job's own (`asked_for`)
    links/shown/<digest>         the end of a job that a session was shown: {"session", "machine", "jobs", "status"}, `jobs` being
                                 the words before the status line, the job's name among them; with "reader" and "mail" for as
                                 long as a crash could take it from the session (`settle_shown`)
    links/heard/<machine>        empty, and as old as the last word from that machine
    sessions/claims/             that this machine has a session, which another is still to hear (`operation_record.claim`), and what
                                 the session is told should that one not answer (`out_of_reach.py`)

`owed` reads what is owed to whom, and `link.py` holds a line to each machine for as long as there is any.
Each line is one JSON object with one key, and one whose key is not known is passed over, so that an old and a new mx can talk:

    here      {"session", "ids": [every id it had], "moves", "jobs": [ids it waits for]}   this machine has the session
    noted     {"session", "moves"}                      and the other has written it down
    expect    {"id", "job", "session", "machine"}       a job runs, or ran, whose end that session is to hear
    expecting {"id"}                                    and the other has written it down
    seen      {"id", "session", "machine", "jobs", "status"}   that session was shown that end
    put       {"session", "message"}                    a message for that session
    got       {"id"}                                    and the other has it, or that end, on its disk
    moved     {"session", "at", "moves"}                the session is on neither end of this line, but there; `noted` answers it
    over      {"id"}                                    nothing more will be told of that job
    owes      bool                                      whether the one who says it still owes or awaits anything
    again     {}                                        deliveries were stopped here and go on: say it all once more

What was not answered before a line was lost is said again on the next, and saying it twice changes nothing.
decisions/0008 has why, and what happens where something fails.
"""

import contextlib
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import mailbox
from operation_hook import state
from operation_record import Claim, claim_heard, claims, given_up, gone_to, is_here, let_go_to, machine, record_in, records, unless_answered
from operation_sessions import began
from outlives import outliving

SILENT = 600  # seconds without a job's machine after which its session is told so
UNANSWERED = 10  # and after which one that was taken over from it is told what may be missing
LINK = Path(__file__).resolve().parent / "link.py"

NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]*")  # an id becomes a file's name here
JOB = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9._-]*")
MACHINE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*@[A-Za-z0-9][A-Za-z0-9.-]*")  # and a machine's a word of an ssh command

Wake = Callable[[str, str], None]  # wakes the session, for the message of that id


# ---- jobs elsewhere ------------------------------------------------------------


def awaited_root() -> Path:
    return state() / "links" / "jobs"


def shown_root() -> Path:
    return state() / "links" / "shown"


def awaited() -> list[dict]:
    """The jobs of other machines whose end a session is to hear, or has been told."""
    found = [loaded(path) for path in sorted(awaited_root().glob("*.json"))]
    return [entry for entry in found if entry]


def entry_of(job_id: str) -> dict | None:
    return loaded(awaited_root() / f"{job_id}.json")


def loaded(path: Path) -> dict | None:
    """What a file here says; None where there is none, or a damaged one."""
    try:
        said = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    return said if isinstance(said, dict) else None


def keep(entry: dict) -> None:
    mailbox.write_atomic(awaited_root() / f"{entry['id']}.json", json.dumps(entry) + "\n")


def drop(job_id: str) -> None:
    (awaited_root() / f"{job_id}.json").unlink(missing_ok=True)


def marks() -> list[dict]:
    """Every end of a job that a session was shown, each with the name of its file as its `id`."""
    return [said | {"id": path.name} for path in sorted(shown_root().glob("[!.]*")) if (said := loaded(path))]


def asked_id(on: str, job: str) -> str:
    return "asked." + hashlib.sha256(f"{job}@{on}".encode()).hexdigest()[:16]


def asked_for(session: str, on: str, job: str) -> None:
    """A session here has started that job there, or may have, and that machine has yet to say so."""
    keep({"id": asked_id(on, job), "job": job, "machine": on, "session": session, "state": "waits", "silent": False, "status": "", "at": time.time()})


def said_there(on: str, job: str) -> bool:
    """The other machine has spoken of a job, which goes by its own id from now; whether its silence was told before."""
    if not (entry := entry_of(asked_id(on, job))):
        return False
    mailbox.remove_job_mail(entry["session"], entry["id"])
    drop(entry["id"])
    return entry["silent"]


def as_shown(session: str, on: str, job: str, status: str) -> dict | None:
    """The mark of the end of a job that the session was shown."""
    return next((end for end in marks() if status and job in end["jobs"] and (end["session"], end["machine"], end["status"]) == (session, on, status)), None)


def shown(session: str, on: str, jobs: list[str], status: str, reader: dict | None = None) -> None:
    """The session has been shown that end of a job, so no message tells it, come or still to come. `reader` is the process
    of the session that was given it as a command's output, {"pid", "began"}, where nothing says yet that it is on the disk."""
    context, session = session, mailbox.resolve_session(session)
    said: dict = {"session": session, "machine": on, "jobs": jobs, "status": status}
    mark = shown_root() / hashlib.sha256(json.dumps(said).encode()).hexdigest()
    with mailbox.locked_dir(shown_root()):
        before = loaded(mark)
        ended = [(run, mailbox.job_id_for(job, meta), job, meta) for job, run in runs_ended(on, jobs, status) if (meta := mailbox.parse_meta(run / "meta"))]
        elsewhere = [entry["id"] for entry in awaited() if entry["job"] in jobs and (entry["machine"], entry["status"]) == (on, status)]
        if reader and (not before or "reader" in before):
            came = [msg for _, msg in mailbox.list_messages(mailbox.kept_for(session))
                    if mailbox.job_id_of(msg["id"]) in elsewhere and not mailbox.is_reminder(msg["id"])]
            # Its directory may be gone by the time the message is wanted.
            here = [msg | {"status": status} for run, id, job, meta in ended
                    if (msg := mailbox.job_end_message(job, meta, status, id, (run / "status").stat().st_mtime, mailbox.left_by(run)))]
            said |= {"reader": reader, "mail": [*(before or {}).get("mail", ()), *came, *here]}
        if "reader" in said or outlasts(said):
            mailbox.write_atomic(mark, json.dumps(said))
        for run, id, *_ in ended:
            mailbox.write_atomic(run / "told", "told\n")
            mailbox.remove_job_mail(session, id, context)
        for id in elsewhere:
            mailbox.remove_job_mail(session, id)


def outlasts(end: dict) -> bool:
    """Whether a message of that end can still come from another machine: not of a job here, for a session that never left."""
    return end["machine"] != machine() or bool((record := record_in(records(), end["session"])) and record["machine"]["moves"])


def runs_ended(on: str, jobs: list[str], status: str) -> list[tuple[str, Path]]:
    """The runs of this machine that ended so."""
    here = filter(JOB.fullmatch, jobs) if on == machine() else ()
    return [(job, run) for job in here for run in (mailbox.jobs_root() / job, mailbox.jobs_root() / job / "prev") if mailbox.status_in(run) == status]


def settle_shown(session: str = "", ended: tuple[int, str] | None = None, transcript: Path | None = None) -> None:
    """Have each end that a session was given as a command's output told after all where the session lost it: its process
    ended, or the machine did, before the base harness had that output on the disk.
    `ended` is a process that has just come to the end of a turn of `session`, whose calls `transcript` then holds."""
    if not any("reader" in end for end in marks()):
        return
    with mailbox.locked_dir(shown_root()):
        for end in marks():
            if not (reader := end.get("reader")):
                continue
            process = (reader["pid"], reader["began"])
            turn_over = process == ended and mailbox.resolve_session(end["session"]) == session
            lives = began(process[0]) == process[1]
            if lives and not turn_over:
                continue
            transcripts = [transcript] if turn_over and transcript else mailbox.session_transcripts(end["session"])
            safe = any(tells(path, end) for path in transcripts)
            if lives and not safe:
                continue  # until a later turn's end, or its own
            mark = shown_root() / end["id"]
            if safe and outlasts(end):
                mailbox.write_atomic(mark, json.dumps({name: end[name] for name in ("session", "machine", "jobs", "status")}))
                continue
            if not safe:
                for msg in end["mail"]:
                    mailbox.deposit(end["session"], msg)
            mark.unlink(missing_ok=True)


def tells(transcript: Path, end: dict) -> bool:
    """Whether a transcript, JSON in every base harness, holds that end as `job` prints it, and has it on the disk now: the
    job's name on the line of its status or on the one above."""
    try:
        with transcript.open("rb") as file:
            os.fsync(file.fileno())
            data = file.read()
    except OSError:
        return False
    status = " ".join(end["status"].split()[:3]).encode()  # what stands behind may hold a sign that JSON escapes
    words = {job.encode() for job in end["jobs"]}
    return any(words <= set(re.split(rb'[\s"]+', line)) for found in re.finditer(re.escape(status), data)
               for line in data[:found.start()].rsplit(b"\\n", 2)[-2:])


STATUS = re.compile(r"^(?P<head>.*?)(?P<status>exit=\d+ ended=.*)$")
PLACED = re.compile(r"^(?P<words>.*?) on (?P<machine>\S+@\S+?)(?:  |$)")


def shown_in(session: str, text: str, reader: dict | None = None) -> None:
    """`shown` for each end of a job elsewhere that `job` printed in `text`: the job and its machine before the status line,
    in `job log` on the line above."""
    above = ""
    for line in text.split("\n"):
        if (ended := STATUS.match(line)) and (placed := PLACED.match(ended["head"] or above)) and placed["machine"] != machine():
            shown(session, placed["machine"], placed["words"].split(), ended["status"].strip(), reader)
        above = line


def forget_old(now: float) -> None:
    """Drop what was told so long ago that no machine can still have it to send, and what is owed to one that was not heard
    from for as long, whose own mail has expired too."""
    owed_to = {awaited_root() / f"{entry['id']}.json": entry["machine"] for entry in awaited() if entry["state"] == "waits"}
    owed_to |= {path: path.stem.partition(":")[2] for path in (records() / "claims").glob("*.json")}
    for path in (*awaited_root().glob("*"), *shown_root().glob("*"), *(records() / "claims").glob("*")):
        with contextlib.suppress(OSError):
            since = max(changed(path), changed(heard_file(owed_to[path])) if path in owed_to else 0)
            if now - since > mailbox.MAIL_TTL:
                path.unlink()


def heard_file(peer: str) -> Path:
    """Changed whenever that machine is heard from."""
    return state() / "links" / "heard" / peer


def heard(peer: str) -> None:
    heard_file(peer).parent.mkdir(parents=True, exist_ok=True)
    heard_file(peer).touch()


def changed(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return 0


# ---- what is owed --------------------------------------------------------------


@dataclass
class Owed:
    """What this machine still has to say to one other, or to hear from it."""

    claims: list[Claim] = field(default_factory=list)
    awaited: list[dict] = field(default_factory=list)  # jobs there, for sessions here
    handed: list[dict] = field(default_factory=list)  # jobs on any machine, for sessions that went there
    running: list[dict] = field(default_factory=list)  # jobs here, for sessions there, each with its runner's `pid`
    shown: list[dict] = field(default_factory=list)  # to sessions that went there
    mail: list[tuple[Path, dict]] = field(default_factory=list)


def owed() -> dict[str, Owed]:
    """What is owed, by the machine it is owed to."""
    found: defaultdict[str, Owed] = defaultdict(Owed)
    for held in claims():
        if (away := gone_to(held.session)) and away.at != held.to or is_here(held.session):
            found[held.to].claims.append(held)
    for entry in awaited():
        if entry["state"] == "waits":
            if away := gone_to(mailbox.resolve_session(entry["session"])):
                found[away.at].handed.append(entry)
            else:
                found[entry["machine"]].awaited.append(entry)
    for end in marks():
        if "reader" not in end and (away := gone_to(mailbox.resolve_session(end["session"]))):
            found[away.at].shown.append(end)
    for folder in mailbox.boxes():
        if folder.parent == mailbox.out_root() and (away := gone_to(folder.name)):
            found[away.at].mail += mailbox.list_messages([folder])
    for job in running_for_others():
        found[job["at"]].running.append(job)
    return dict(found)


def running_for_others() -> list[dict]:
    """The jobs of this machine that run for a session another has."""
    found, boot = [], mailbox.boot_id()
    for _, name, run, meta in mailbox.open_runs(mailbox.jobs_root()):
        if meta is None or mailbox.marked(run):
            continue
        session, agent = mailbox.job_session(meta)
        if not session or (agent and agent.get("unattended")) or meta.get("call") == "1" and not (run / "claim").is_dir():
            continue
        if (away := gone_to(mailbox.resolve_session(session))) and mailbox.runner_lives(meta, name, boot):
            found.append({"id": mailbox.job_id_for(name, meta), "job": name, "session": mailbox.resolve_session(session), "at": away.at,
                          "pid": int(meta["pid"])})
    return found


def start_links(peers: set[str] | None = None, unheld: bool = False) -> None:
    """Have a link held to each machine something is owed to, or to those of `peers`. One that waits to dial again dials
    now, but where only an `unheld` link is to be started, as at a prompt: a silent machine is not dialled at each."""
    if mailbox.is_stopped():
        return
    settle_shown()
    mailbox.settle()
    for peer in owed():
        if (peers is None or peer in peers) and not (unheld and link_state(peer)):
            started("keep", peer)


def started(*args: str) -> None:
    """`link.py` with these arguments, as a process of its own that outlives this one."""
    subprocess.Popen(outliving([sys.executable, str(LINK), *args]), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True, cwd="/")


def link_file(peer: str) -> Path:
    return state() / "links" / "peers" / peer


def link_state(peer: str) -> dict:
    """What the process that holds the link to a machine says of it; nothing where none does, or it has not said yet."""
    said = loaded(link_file(peer)) or {}
    return said if said and began(said["pid"]) == said["began"] else {}


def links() -> list[dict]:
    """The links held now, and those that broke with something still owed, for `job mail`."""
    found = []
    for path in sorted(link_file("").glob("*")):
        said = link_state(path.name) or loaded(path) or {}
        if said and (link_state(path.name) or said["state"] == "broken" and path.name in owed()):
            found.append({"machine": path.name, "state": said["state"], "since": mailbox.iso(said["since"]), "why": said["why"]})
    return found


# ---- one end of a link ---------------------------------------------------------


class Side:
    """This machine's end of one connection to `peer`: what it says of itself (`look`), and in answer to a line (`hear`)."""

    def __init__(self, peer: str, wake: Wake):
        self.peer, self.wake = peer, wake
        self.said: set[tuple] = set()  # on this connection, and not to be said on it again
        self.known: set[str] = set()  # the sessions here that the peer has written down as such
        self.strays: set[str] = set()  # the sessions the peer has something for that are not here
        self.asked: set[str] = set()  # the jobs here that the peer waits for
        self.awaits: set[str] = set()  # those there that the peer knows are waited for here
        self.ran: set[str] | None = None  # those that ran at the last look
        self.swept: set[str] = set()  # those whose end is in the mail, where they have one
        self.owes: bool | None = None  # what this end last said of itself
        self.peer_owes = True
        self.stopped = False
        self.pids: set[int] = set()  # the runners whose end changes what is owed

    def look(self) -> list[dict]:
        """What there is to say now that has not been said."""
        out: list[dict] = []
        if mailbox.is_stopped():
            self.stopped = True
            return out
        if self.stopped:
            self.stopped = False
            self.said.clear()
            out.append({"again": {}})
        mine = self.owed()
        for session in self.known & {claim.session for claim in mine.claims}:
            # It has asked the peer for one more job since, and hearing of the session has the peer look for that.
            self.known.discard(session)
            self.said = {what for what in self.said if what[:2] != ("here", session)}
        for session in sorted({claim.session for claim in mine.claims}):
            if (away := gone_to(session)) and self.first("moved", session, away):
                out.append({"moved": {"session": session, "at": away.at, "moves": away.moves}})
        here = self.sessions(mine)
        self.awaits &= {id for _, _, jobs in here for id in jobs}
        for session, moves, jobs in here:
            if self.first("here", session, moves) or set(jobs) - self.awaits:
                self.awaits |= set(jobs)
                out.append({"here": {"session": session, "ids": [session, *given_up(records()).get(session, ())], "moves": moves, "jobs": jobs}})
        for job in mine.running:
            if self.first("job", job["id"]):
                out.append({"expect": {"id": job["id"], "job": job["job"], "session": job["session"], "machine": machine()}})
        for entry in mine.handed:
            if self.first("job", entry["id"]):
                out.append({"expect": {name: entry[name] for name in ("id", "job", "session", "machine")}})
        for end in mine.shown:
            if self.first("mail", end["id"]):
                out.append({"seen": end})
        for path, msg in mine.mail:
            if self.first("mail", msg["id"]):
                out.append({"put": {"session": path.parent.name, "message": from_here(msg)}})
        for session in sorted(self.strays):
            out += self.whereabouts(session)
        for id in sorted(self.asked - {job["id"] for job in mine.running} - {mailbox.job_id_of(msg["id"]) for _, msg in mine.mail}):
            self.asked.discard(id)
            out.append({"over": {"id": id}})
        if (owes := mine != Owed()) != self.owes:
            self.owes = owes
            out.append({"owes": owes})
        return out

    def owed(self) -> Owed:
        """What is owed to the peer, once the end of each runner that is gone since the last look has been put in the mail."""
        settle_shown()
        mailbox.settle()
        mine = owed().get(self.peer, Owed())
        gone = ((self.ran or set()) | self.asked) - {job["id"] for job in mine.running} - self.swept
        if self.ran is None or gone:
            self.swept |= gone
            mailbox.sweep_jobs(wake_fn=lambda session, _, msg: self.wake(session, msg["id"]))
            mine = owed().get(self.peer, Owed())
        self.ran, self.pids = {job["id"] for job in mine.running}, {job["pid"] for job in mine.running}
        return mine

    def sessions(self, mine: Owed) -> list[tuple[str, int, list[str]]]:
        """The sessions here that the peer is to know of, each with its moves and the jobs there it waits for."""
        jobs = defaultdict(list)
        for entry in mine.awaited:
            jobs[mailbox.resolve_session(entry["session"])].append(entry["id"])
        held = {id: record_in(records(), id) for id in (*jobs, *(claim.session for claim in mine.claims if is_here(claim.session)))}
        return [(id, record["machine"]["moves"], jobs[id]) for id, record in held.items() if record]

    def first(self, *what: object) -> bool:
        if what in self.said:
            return False
        self.said.add(what)
        return True

    def hear(self, line: dict) -> list[dict]:
        """What to answer a line, once what it says is on the disk."""
        [(kind, said)] = line.items()
        if isinstance(said, dict) and not sound(said):
            return []
        answers = {"here": self.here, "noted": self.noted, "expect": self.expect, "expecting": self.expecting, "seen": self.seen, "put": self.put, "got": self.got,
                   "moved": self.moved, "over": self.over}
        if kind == "owes":
            self.peer_owes = bool(said)
        elif kind == "again":
            self.said.clear()
        elif kind in answers:
            return answers[kind](said) or []
        return []

    def here(self, said: dict) -> list[dict]:
        for id in {mailbox.resolve_session(id) for id in (said["session"], *said["ids"])}:
            known = gone_to(id)
            # Of two that took it over at once, every machine has to call the same one its holder, as `newness` does.
            if not known or (known.moves, known.at.partition("@")[2]) <= (said["moves"], self.peer.partition("@")[2]):
                let_go_to(id, self.peer, said["moves"])
        self.asked |= set(said["jobs"])
        self.ran = None  # one it asked for may have come and gone unseen
        self.to_say_again()
        return [{"noted": {"session": said["session"], "moves": said["moves"]}}]

    def to_say_again(self) -> None:
        """What the peer could not take while it did not have the session."""
        self.said = {what for what in self.said if what[0] == "here"}

    def noted(self, said: dict) -> None:
        claim_heard(said["session"], self.peer, said["moves"])
        self.known.add(said["session"])

    def expect(self, said: dict) -> list[dict]:
        if said["machine"] != machine():
            if not is_here(session := mailbox.resolve_session(said["session"])):
                self.strays.add(session)
                return []
            self.awaits.add(said["id"])
            silent = said_there(said["machine"], said["job"])
            if not entry_of(said["id"]):
                keep({**{name: said[name] for name in ("id", "job", "machine")}, "session": session, "state": "waits", "silent": silent,
                      "status": "", "at": time.time()})
        return [{"expecting": {"id": said["id"]}}]

    def expecting(self, said: dict) -> None:
        if not (entry := entry_of(said["id"])):
            self.asked.add(said["id"])
        elif gone_to(mailbox.resolve_session(entry["session"])):
            drop(entry["id"])

    def seen(self, said: dict) -> list[dict]:
        if not is_here(session := mailbox.resolve_session(said["session"])):
            self.strays.add(session)
            return []
        shown(session, said["machine"], said["jobs"], said["status"])
        return [{"got": {"id": said["id"]}}]

    def put(self, said: dict) -> list[dict]:
        if mailbox.is_stopped():
            return []
        if not is_here(session := mailbox.resolve_session(said["session"])):
            self.strays.add(session)
            return []
        msg = said["message"]
        if self.taken(session, msg) and msg["wake"]:
            self.wake(session, msg["id"])
        return [{"got": {"id": msg["id"]}}]

    def taken(self, session: str, msg: dict) -> bool:
        """Whether the message is put in the session's mailbox: not where the session has been told or shown that end."""
        status = msg.get("status", "")
        job_id, job, again = mailbox.job_id_of(msg["id"]), mailbox.job_name_of(msg), mailbox.is_again(msg["id"])
        ended = bool(job) and not mailbox.is_reminder(msg["id"])
        with mailbox.locked_dir(shown_root()):
            if job and not again and (entry := entry_of(job_id)) and entry["state"] == "told":
                return False
            on_screen = as_shown(session, msg["machine"], job, status) if ended and not again else None
            if on_screen and "reader" in on_screen:
                mark = shown_root() / on_screen.pop("id")
                mailbox.write_atomic(mark, json.dumps(on_screen | {"mail": [*on_screen["mail"], msg]}))
            if not on_screen:
                msg["wake"] = mailbox.may_wake(session, msg)
                mailbox.deposit(session, msg)
            if ended:
                said_there(msg["machine"], job)
                keep({"id": job_id, "job": job, "machine": msg["machine"], "session": session, "state": "told", "silent": False,
                      "status": status, "at": time.time()})
        return not on_screen

    def whereabouts(self, session: str) -> list[dict]:
        """Where a stray session is; nothing while it is on its way, or the machine that has it has not heard which ends to expect and
        which it was shown."""
        away = gone_to(session)
        there = owed().get(away.at, Owed()) if away else Owed()
        unheard = {mailbox.resolve_session(said["session"]) for said in (*there.handed, *there.shown)}
        if session in unheard or (away.at == self.peer if away else not is_here(session)):
            return []
        if away:  # and still a stray: should it come here while this connection stands, the peer has to say it all again
            return [{"moved": {"session": session, "at": away.at, "moves": away.moves}}] if self.first("moved", session, away) else []
        self.strays.discard(session)
        return [{"again": {}}]

    def got(self, said: dict) -> None:
        mine = owed().get(self.peer, Owed())
        if said["id"] in {end["id"] for end in mine.shown}:
            (shown_root() / said["id"]).unlink(missing_ok=True)
        for path, msg in mine.mail:
            if msg["id"] == said["id"]:
                if not mailbox.is_reminder(msg["id"]) and (run := mailbox.run_of(mailbox.jobs_root(), msg)):
                    mailbox.write_mailed(run, path.parent.name, msg["id"], time.time(), holder=self.peer)
                mailbox.remove_message(path.parent.name, msg["id"])
                drop(mailbox.job_id_of(msg["id"]))  # the session may bring the message back unread

    def moved(self, said: dict) -> list[dict]:
        if let_go_to(mailbox.resolve_session(said["session"]), said["at"], said["moves"]):
            self.to_say_again()
        return [{"noted": {"session": said["session"], "moves": said["moves"]}}]

    def over(self, said: dict) -> None:
        if (entry := entry_of(said["id"])) and entry["state"] == "waits":
            mailbox.remove_job_mail(entry["session"], entry["id"])
            drop(entry["id"])


def sound(said: dict) -> bool:
    """Whether every id and machine in a line is one, and every attached file's name no path."""
    ids = [said[name] for name in ("id", "session") if name in said] + [*said.get("ids", ()), *said.get("jobs", ())]
    ids += [mailbox.job_id_of(said["message"]["id"])] if "message" in said else []
    files = [str(file["name"]) for file in said["message"].get("files", ())] if "message" in said else []
    return all(NAME.fullmatch(str(id)) for id in ids) and all(name not in ("", ".", "..") and "/" not in name for name in files) and all(MACHINE.fullmatch(str(said[name])) for name in ("at", "machine") if name in said)


def from_here(msg: dict) -> dict:
    """The message as another machine is given it, naming this one as the machine of its job."""
    if "machine" in msg:
        return msg
    job = mailbox.job_name_of(msg)
    placed = {part: msg[part].replace(f"Job {job} ", f"Job {job} on {machine()} ", 1) for part in ("subject", "body")} if job else {}
    return msg | placed | {"machine": machine()}


def tell_silent(peer: str, wake: Wake) -> None:
    """Tell each session here that waits for a job there, once, that the machine is out of reach."""
    told = {}
    for entry in owed().get(peer, Owed()).awaited:
        if entry.get("silent"):
            continue
        id, subject = f"{entry['id']}:remind:silent", f"Job {entry['job']} on {peer} is out of reach"
        mailbox.deposit(entry["session"], {
            "id": id, "about": f"job:{entry['id']}", "from": f"job {entry['job']}", "subject": subject, "at": time.time(), "wake": True, "machine": peer,
            "body": f"{subject}: {peer} has not answered for {mailbox.span(SILENT)}, so whether the job still runs is unknown. "
                    f"Its end is told once {peer} is back."})
        keep(entry | {"silent": True})
        told[entry["session"]] = id
    for session, id in told.items():
        wake(session, id)


def tell_unanswered(peer: str, wake: Wake) -> None:
    """Tell each session taken over from a machine that does not answer, once, what may be missing for that."""
    for held in owed().get(peer, Owed()).claims:
        if held.unanswered and is_here(held.session):
            mailbox.deposit(held.session, held.unanswered | {"at": time.time()})
            unless_answered(held.session, peer, None)
            wake(held.session, held.unanswered["id"])
