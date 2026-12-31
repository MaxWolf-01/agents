"""Which machine leads: it keeps the queue's order, and the hypervisor and the drain run there.

Each move of the lead has a number (`lead-number`, which every login keeps the highest of). Until the first move, the first machine
in the list with a `queue` leads, and the hypervisor and the drain run where they are set up.

A machine that is named leads once it has taken over what the one before it held (`began`), and after each boot only once another machine,
or the user, has said who leads: until then it may be an old leader that has not heard of the new one.
"""

import json
import os
import shlex
import subprocess
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Literal

SCRIPT = Path(__file__).resolve().with_name("lead-number")
DIR = Path(os.environ.get("LEAD_DIR") or Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "mx/lead")
STATE = Path(".local/state/mx/lead")  # DIR as it lies in another machine's home
HYPERVISOR = Path(".local/share/hypervisor")
INPUTS = Path(".local/share/hypervisor-inputs")
QUEUE = Path(".local/state/mx/queue/state.json")
DRAIN = Path(".local/state/drain/log.jsonl")
DRAIN_KEEPS = (Path(".local/state/drain/results"), Path(".local/state/drain/read-public"))  # what its jobs tell by, and by its times, what is left and what is new
LED = (f"{STATE}/heard", f"{STATE}/began", f"{STATE}/moves", str(QUEUE), str(DRAIN), *(f"{kept}/***" for kept in DRAIN_KEEPS), f"{HYPERVISOR}/***", f"{INPUTS}/***")
"""What moves with the lead, from a home, as rsync's filter takes it."""
NOT_LED = (f"{HYPERVISOR}/optchat-pi/auth.json",)  # a sign-in, which each machine makes for itself
REFUSED = 94  # `lead-number`'s exit for an order under a lead that is over
SSH = ["ssh", "-oBatchMode=yes", "-oConnectTimeout=5", "-oStrictHostKeyChecking=accept-new", "-oServerAliveInterval=15", "-oServerAliveCountMax=2"]
WITHIN = 20  # seconds a machine has to say who leads


@dataclass(frozen=True, order=True)
class Lead:
    number: int = 0
    name: str = "-"
    before: str = field(default="-", compare=False)

    @property
    def words(self) -> list[str]:
        return [str(self.number), self.name, self.before]


@dataclass(frozen=True)
class Move:
    """A machine that took the lead over."""

    number: int
    name: str
    at: float
    took: Mapping[str, float]
    """The machines whose state counts no more from then on, each with the time up to which this one has it: 0 where it does not have all of it."""

    @property
    def lead(self) -> Lead:
        return Lead(self.number, self.name)


Standing = Literal["leads", "follows", "not taken over", "nobody said"]


# --- what this machine knows


def heard(directory: Path | None = None) -> Lead:
    try:
        number, name, before = ((directory or DIR) / "heard").read_text().split()
    except FileNotFoundError:
        return Lead()
    return Lead(int(number), name, before)


def listed() -> list[dict]:
    """The machines list, by where `hosts --help` says it is; none where there is no list."""
    at = Path(os.environ.get("MACHINES_FILE") or Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "machines.json")
    return json.loads(at.read_text()) if at.exists() else []


def began(directory: Path | None = None) -> int:
    """The number of the last lead this machine took over; 0 where it never did."""
    try:
        return int(((directory or DIR) / "began").read_text())
    except FileNotFoundError:
        return 0


def heard_at() -> float:
    """When this machine heard of the lead it knows; 0 where it knows of none."""
    try:
        return (DIR / "heard").stat().st_mtime
    except FileNotFoundError:
        return 0


def moves(directory: Path | None = None) -> list[Move]:
    """Every time the lead was taken over, as far as this machine knows."""
    try:
        return [move_from(one) for one in json.loads(((directory or DIR) / "moves").read_text())]
    except FileNotFoundError:
        return []


def leader(machines: Sequence[Mapping]) -> Mapping | None:
    """The entry of the machine that leads; None where none in the list may."""
    may = [one for one in machines if one.get("queue")]
    return next((one for one in may if one["name"] == heard().name), None) or next(iter(may), None)


def standing(machines: Sequence[Mapping], here: str) -> Standing:
    entry = leader(machines)
    if entry and entry["name"] != here:
        return "follows"
    if began() != heard().number:
        return "not taken over"
    return "leads" if said(machines, here) else "nobody said"


def may_run(machines: Sequence[Mapping], here: str) -> Standing:
    """Whether the hypervisor and the drain may run here: `leads` where they may.
    Before the first move they run where they are set up, once another machine has said that there was none."""
    now = standing(machines, here)
    return now if heard().number or now != "follows" else "leads" if said(machines, here) else "nobody said"


def said(machines: Sequence[Mapping], here: str) -> bool:
    """Whether another machine, or the user, has said who leads since this one booted; there may be none to ask."""
    try:
        return (DIR / "said").read_text() == boot() or not others(machines, here)
    except FileNotFoundError:
        return not others(machines, here)


def boot() -> str:
    return Path("/proc/sys/kernel/random/boot_id").read_text().strip()


def others(machines: Sequence[Mapping], here: str) -> list[Mapping]:
    return [one for one in machines if one["name"] != here and one.get("ssh")]


# --- what it is told


def hear(lead: Lead) -> Lead:
    """Takes in a lead, and says the highest known here."""
    done = subprocess.run([str(SCRIPT), *lead.words], capture_output=True, text=True, env=os.environ | {"LEAD_DIR": str(DIR)}, check=True)
    return parsed(done.stdout) or lead


def record(known: Sequence[Move]) -> None:
    by_lead = {one.lead: one for one in known}
    if (ordered := [by_lead[lead] for lead in sorted(by_lead)]) != moves():
        write("moves", json.dumps([asdict(one) for one in ordered]))


def was_said() -> None:
    if not (DIR / "said").exists() or (DIR / "said").read_text() != boot():
        write("said", boot())


def move_from(said: Mapping) -> Move:
    """A move as another machine tells it, whose mx may be newer and say more."""
    return Move(said["number"], said["name"], said["at"], said["took"])


def superseding(moves: Sequence[Move], name: str) -> Move | None:
    """The last move that went on from the state of that machine, where it has not taken over since; else the first past its last lead, which went on without it."""
    led = max((one.lead for one in moves if one.name == name), default=Lead())
    later = sorted((one for one in moves if one.lead > led), key=lambda one: one.lead)
    from_it = [one for one in later if name in one.took]
    return from_it[-1] if from_it else later[0] if later and led.number else None


def begin(lead: Lead, at: float, took: Mapping[str, float], known: Sequence[Move] = ()) -> None:
    """This machine has taken the lead over, from machines that knew of the moves <known>."""
    record([*known, *moves(), Move(lead.number, lead.name, at, took)])
    write("began", str(lead.number))
    was_said()


def write(name: str, text: str) -> None:
    DIR.mkdir(parents=True, exist_ok=True)
    aside = DIR / f".{name}.new"
    with aside.open("w") as out:
        out.write(text)
        out.flush()
        os.fsync(out.fileno())
    aside.replace(DIR / name)


def parsed(out: str) -> Lead | None:
    """What `lead-number` printed."""
    for line in out.splitlines():
        if line.startswith("lead="):
            number, name, before = line.removeprefix("lead=").split()
            return Lead(int(number), name, before)
    return None


Run = Callable[[str, Sequence[str]], tuple[int, str]]


def over_ssh(to: str, words: Sequence[str]) -> tuple[int, str]:  # pragma: no cover: starts ssh; tests/test_leader.py's full path holds it
    try:
        done = subprocess.run([*SSH, to, shlex.join(words)], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=WITHIN, check=False)
    except subprocess.TimeoutExpired:
        return 255, f"it said nothing within {WITHIN} s"
    return done.returncode, done.stdout if done.returncode == 0 else done.stderr


def ask_around(machines: Sequence[Mapping], here: str, run: Run = over_ssh) -> dict[str, str | None]:
    """Tells every other machine who leads and hears it of them, until this one and all it reaches know the highest. By name, why
    a machine did not answer, or None where it did."""
    asked, before = others(machines, here), heard()
    silent = ask_once(asked, machines, run)
    return silent if heard() == before else ask_once(asked, machines, run)  # one of them knew more, which the others have yet to hear


def ask_once(asked: Sequence[Mapping], machines: Sequence[Mapping], run: Run) -> dict[str, str | None]:
    known = heard()
    with ThreadPoolExecutor(max_workers=len(asked) or 1) as pool:
        answers = list(pool.map(lambda one: run(one["ssh"], numbered(known)), asked))
    leads = [parsed(out) if code == 0 else None for code, out in answers]
    highest = max([known, *(lead for lead in leads if lead and may_lead(lead, machines))])
    if highest != known:
        hear(highest)
    if any(leads):  # after what they said is taken in, since what waits to hear who leads goes on at this
        was_said()
    return {one["name"]: None if lead else (out.strip().splitlines() or [f"exit {code}"])[-1] for one, lead, (code, out) in zip(asked, leads, answers)}


def may_lead(lead: Lead, machines: Sequence[Mapping]) -> bool:
    return lead.number == 0 or lead.name in [one["name"] for one in machines if one.get("queue")]


def numbered(lead: Lead, command: Sequence[str] = ()) -> list[str]:
    """`lead-number` as another machine runs it, whatever mx is there: with a command, an order under this lead."""
    return ["bash", "-c", SCRIPT.read_text(), "lead-number", *lead.words, *(["--", *command] if command else [])]

