"""The look for who already holds a matter: the sessions and tickets a new session's first message takes up again
(`first_message_hook.py` runs it), and the other sessions' questions that ask for a permission this session is about
to ask for (`session-page narrate` does).

A look is two model calls over one shelf of things: PICKER picks up to three from a line each, READER reads those as
they stand now and says how likely each is the same matter. That probability sets the wording: a finding from FOUND
up, "the same area" from NEAR up, and nothing under it. The prompts for sessions, the split and the window are those
measured in agent/prototypes/earlier-sessions-on-a-subject-found-in-a-replay/ANSWER.md; the shelves of tickets and of
questions run the same way and were not measured.

What was found goes to the session, with the rule for what it does with it. A look that fails says nothing to anyone
but its log. A first message is looked at only under MX_EARLIER_SESSIONS=on; =off turns the look for permissions off too.

Each look is one JSON line under LOGS, `first-messages.jsonl` or `permissions.jsonl`, and holds no text of the user's:
- `key`: the session, or the session and its question; `at`: when it began; `cost` in USD; `secs`.
- `picks`: [id, probability, same|near|no], the likeliest first; `failed`: why the look did not finish.
- `tickets` and `tickets_failed`: the same of the tickets, for a first message.
- `named`: the sessions a first message names itself, where nothing was looked for.
- `asked`: a digest of the question, by which the same words are looked for once.
Claude Code withholds an account token from its hooks, so the first message of a session started on one gets no look:
its line says "Not logged in".
The prototype's `bands.py` scores a month of the sessions named, not of the tickets or the permissions.
"""

import functools
import itertools
import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[2] / "adapters")]

import front_end  # noqa: E402
import session_log  # noqa: E402
from base_harness import Session as Recorded, entries_from_the_start, live_sessions, own_homes, recorded_sessions, title as kept_title  # noqa: E402
from narrator import cards_of  # noqa: E402
from session_page import (  # noqa: E402
    NOTES, PAGE, Question, RecordError, Session, left_alone, local_commands, message_text, numbered, pages_directory,
    predecessor, read_session, read_transcript, read_turn, registered_names, said, title_of, tracker,
)
from session_plan import read_plan  # noqa: E402
from stop_hook import hub_unit  # noqa: E402
from transcripts import parsed  # noqa: E402

MODEL_RUNS = Path(__file__).resolve().parent.parent / "model-runs" / "model-runs"
PICKER, READER = "claude-haiku-5-5", "claude-sonnet-5-6"
TIMEOUT_S = 25  # for one call
FOUND, NEAR = 60, 30  # percent
WINDOW = timedelta(days=30)  # since a session was last active
MOST = 3  # things read closely, and so named at most
TAIL = 64 * 1024  # bytes at a transcript's end that hold the title Claude Code last wrote
LOGS = Path.home() / "logs" / "earlier-sessions"
LEFT_OUT = (Path.home() / "work", Path("/tmp"))  # whose sessions stay out of the others': work's words, and tests'
OFF = "MX_EARLIER_SESSIONS"

# A base harness's own commands, which open no matter.
OWN = re.compile(r"/(clear|model|effort|doctor|plugin|config|login|status|resume|rename|compact|context|usage|fast|mcp|hooks|permissions|reload-\w+|exit|cost)(?![\w-])")
NAMES = re.compile(r"^\W*(continue from|/mx:pickup)|handoffs?/\S+\.md|session-pages/[0-9a-f]|\bsession [0-9a-f]{6,}\b", re.I)
SAY_NOTHING = frozenset("""the and for that this with you can are was not but have has had what how why when who which its it's just like also
from they them there then than now some any all out about into over get got make made want would could should will does did done doing don't
dont i'm i've ive let's lets one two more most much many very really thing things stuff way yes yeah okay please maybe still only where here
your our his her him she their been being were these those such too use used using know think see look need needs sure right good new same
other else even back going goes come sth smth ig yk idk tho cuz bcs plz pls alrdy ofc go on ok hi no so do it is in at to of if my me we us
up be by as an or am he im continue hello hey claude test thanks
und der die das ist nicht ich ein eine mit auf für von den dem des wie was auch noch oder aber wenn dass kann hab habe mir mich wir sie man
bei aus nach zum zur sind war ja zu da es um du er wo weiter hallo danke""".split())

OTHERWISE = """- "near": the same area, tool or project, but another matter.
- "no": unrelated.
"""
PICK_SESSIONS = """A person opens a new session with a coding agent. Below is his first message, then earlier sessions of his.
Name the earlier sessions, at most 3, that already worked on the very thing the message takes up: the same problem, task, question or artefact, so that he could have gone on there, or this session needs what was found or decided there. The same tool, project or area with another matter does not count, nor does a recurring chore done anew. Most messages open something new, and then the list is empty.
Give each a probability from 0 to 100 that it is such a session.
Answer with one JSON object and nothing else: {"picks": [{"n": 12, "p": 80}]}"""
READ_SESSIONS = f"""A person opens a new session with a coding agent. Below is his first message, then earlier sessions of his that may already have worked on what it takes up.
Say for each what it was to this message:
- "same": it worked on the very thing the message takes up: the same problem, task, question or artefact, so that he could have gone on there, or the new session needs what was found, built or decided there.
{OTHERWISE}A new problem with something an earlier session built is "same" only where that session built the very part in question. A recurring chore done anew is "near", unless the message takes up what the earlier one left open.
Give with it the probability from 0 to 100 that it is "same".
Answer with one JSON object and nothing else: {{"sessions": {{"1": {{"is": "near", "p": 20}}}}}}"""
PICK_TICKETS = """A person opens a new session with a coding agent. Below is his first message, then the tickets of the project he opened it in.
Name the tickets, at most 3, that are for the very thing the message takes up: the same problem, task or question. The same tool or area with another matter does not count. Most messages have none, and then the list is empty.
Give each a probability from 0 to 100 that it is such a ticket.
Answer with one JSON object and nothing else: {"picks": [{"n": 12, "p": 80}]}"""
READ_TICKETS = f"""A person opens a new session with a coding agent. Below is his first message, then tickets of the project that may be for what it takes up.
Say for each what it is to this message:
- "same": it is for the very thing the message takes up: the same problem, task or question.
{OTHERWISE}Give with it the probability from 0 to 100 that it is "same".
Answer with one JSON object and nothing else: {{"tickets": {{"1": {{"is": "near", "p": 20}}}}}}"""
PICK_QUESTIONS = """A coding-agent session is about to put the question below to its user. Then come questions other sessions of his put to him.
Only a permission counts: a go for a step already made or fully described, such as a merge, a release, a deploy, a reboot, or sending, deleting or spending something. Where the question asks for none, the list is empty.
Where it does, name the other sessions' questions, at most 3, that ask his go for the same step on the same thing, so that one answer would settle both. The same kind of step on another thing does not count. Most have none.
Give each a probability from 0 to 100 that it is such a question.
Answer with one JSON object and nothing else: {"picks": [{"n": 12, "p": 80}]}"""
READ_QUESTIONS = f"""A coding-agent session is about to ask its user for a permission, in the question below. Then come questions other sessions of his put to him, each with what became of it.
Say for each what it is to this question:
- "same": it asks his go for the same step on the same thing, and nothing said here is a reason to ask again: his answer to it settles, or would settle, this one.
{OTHERWISE}A step to be taken anew after it was done once is "near", and so is one he answered "not now".
Give with it the probability from 0 to 100 that it is "same".
Answer with one JSON object and nothing else: {{"questions": {{"1": {{"is": "near", "p": 20}}}}}}"""


# ---- a look ------------------------------------------------------------------


@dataclass(frozen=True)
class Shelf:
    """One kind of thing a look goes through, and what the two models are told of it."""

    name: str  # the key READER answers under
    pick: str
    rows: str  # the heading over PICKER's lines
    read: str
    wholes: str  # the heading over what READER reads


SESSIONS = Shelf("sessions", PICK_SESSIONS, "Earlier sessions, the latest first: last active, directory, title, newest headline",
                 READ_SESSIONS, "Earlier sessions, as they stand now")
TICKETS = Shelf("tickets", PICK_TICKETS, "Tickets: name, status, title", READ_TICKETS, "Tickets, as they stand now")
QUESTIONS = Shelf("questions", PICK_QUESTIONS, "Other sessions' questions: date, the session's title, question, options",
                  READ_QUESTIONS, "Other sessions' questions, as they stand now")


@dataclass(frozen=True)
class Thing:
    id: str
    row: str  # the line PICKER chooses by
    whole: Callable[[], str]  # what READER reads; empty where it turns out to hold nothing any more
    told: Callable[[], str]  # its item in the notice


@dataclass(frozen=True)
class Found:
    thing: Thing
    p: float
    what: str  # same, near or no


@dataclass(frozen=True)
class Look:
    found: tuple[Found, ...] = ()  # the likeliest first
    cost: float = 0
    failed: str = ""  # why it did not finish

    @property
    def picks(self) -> list[tuple[str, float, str]]:
        return [(f.thing.id, f.p, f.what) for f in self.found]


def look(shelf: Shelf, top: str, things: Callable[[], list[Thing]]) -> Look:
    """Which of `things` are the matter `top` puts. Whatever fails, the session it runs beside goes on without it."""
    try:
        return searched(shelf, top, things())
    except Exception as e:
        return Look(failed=repr(e)[:500])


def searched(shelf: Shelf, top: str, things: list[Thing]) -> Look:
    if not things:
        return Look()
    rows = "\n".join(f"[{n}] {thing.row}" for n, thing in enumerate(things, 1))
    answer, cost = ask(shelf.pick, f"{top}\n\n# {shelf.rows}\n\n{rows}", PICKER)
    picked = dict.fromkeys(things[int(x["n"]) - 1] for x in answer["picks"] if 0 < int(x["n"]) <= len(things))
    read = [(thing, whole) for thing in list(picked)[:MOST] if (whole := thing.whole())]
    if not read:
        return Look(cost=cost)
    wholes = "\n\n".join(f"## {n}\n{whole}" for n, (_, whole) in enumerate(read, 1))
    answer, more = ask(shelf.read, f"{top}\n\n# {shelf.wholes}\n\n{wholes}", READER)
    found = [Found(read[int(n) - 1][0], float(x["p"]), str(x["is"])) for n, x in answer[shelf.name].items() if 0 < int(n) <= len(read)]
    return Look(tuple(sorted(found, key=lambda f: -f.p)), cost + more)


def ask(system: str, prompt: str, model: str) -> tuple[dict, float]:
    """The JSON object `model` answers with, and what the call cost in USD. Raises where it gave none."""
    done = subprocess.run(
        [str(MODEL_RUNS), "run", "--site", "earlier-sessions", "--json", "--timeout", str(TIMEOUT_S), "--model", model, "--effort", "low",
         "--system-prompt", system, "--bare", "--unsaved"],
        input=prompt, capture_output=True, text=True, timeout=TIMEOUT_S + 5,
    )
    out = entry(done.stdout) or {}
    text = out.get("result", "")
    if done.returncode != 0:
        raise RuntimeError(f"{model} exited {done.returncode}: {text or done.stderr.strip()}")
    return json.loads(text[text.index("{"):text.rindex("}") + 1]), out.get("total_cost_usd") or 0


def logged(name: str, key: str, search: Callable[[], tuple[str, dict]], **more: object) -> str:
    """The notice `search` comes to, its look written to the log `name`; none where what surrounds the look fails."""
    began, entry = time.monotonic(), {"key": key, "at": datetime.now().astimezone().isoformat(timespec="seconds"), **more}
    try:
        notice, found = search()
    except Exception as e:
        notice, found = "", {"picks": [], "cost": 0, "failed": repr(e)[:500]}
    try:
        LOGS.mkdir(parents=True, exist_ok=True)
        with (LOGS / name).open("a") as f:
            f.write(json.dumps({**entry, **found, "secs": round(time.monotonic() - began, 1)}) + "\n")
    except OSError:
        pass
    return notice


def switched_off() -> bool:
    return os.environ.get(OFF) == "off"


# ---- a first message ----------------------------------------------------------


def no_look(message: str) -> str:
    """Why a session's first message starts no look, by its words alone; empty where it starts one."""
    if NAMES.search(message):
        return "it names a handoff or a session"
    told = re.sub(r"^\s*/\S+|\[image #\d+\]|https?://\S+", " ", message.lower())
    if not [w for w in re.findall(r"[^\W_][\w'-]*[^\W_]", told) if w not in SAY_NOTHING and not w.isdigit()]:
        return "it names no subject"
    return ""


def first_message(message: str, session: str, cwd: Path) -> str:
    """What the session that opens with `message` in `cwd` is told: who holds its subject, or nothing."""
    top = f"# His message, typed in {place(cwd)}\n\n{message[:3000]}"

    def search() -> tuple[str, dict]:
        earlier, names = recent_sessions(session), registered_names()
        if named := [s.id for s in earlier if s.named_in(message, names)]:
            return "", {"picks": [], "cost": 0, "named": named}
        with ThreadPoolExecutor(1) as beside:
            tickets = beside.submit(look, TICKETS, top, lambda: project_tickets(cwd, message))
            sessions = look(SESSIONS, top, lambda: [s.thing for s in earlier])
            on_it = tickets.result()
        failed = {name: why for name, why in (("failed", sessions.failed), ("tickets_failed", on_it.failed)) if why}
        return held_notice((*sessions.found, *on_it.found)), {"picks": sessions.picks, "tickets": on_it.picks, "cost": sessions.cost + on_it.cost, **failed}

    return logged("first-messages.jsonl", session, search)


def held_notice(found: tuple[Found, ...]) -> str:
    parts = banded(found, "This matter seems to be held already:", "These worked in the same area, perhaps on this very matter:")
    if not parts:
        return ""
    return "\n\n".join([
        "mx looked for earlier sessions and tickets on what this session's first message takes up. The user has not seen this.",
        *parts,
        "Before you go on, read each one named here, its newest turns or the ticket, and see whether it is the same matter.\n"
        "- It is: tell the user in one line where it is held, with the way there, and go on with what is not covered there. "
        "Where that session is open and the message is something it is waiting for or has to know, pass the message on to it and say so in that line.\n"
        "- It is another matter: go on, and leave this look out of what you tell them. What was found there may still help you.",
    ])


def banded(found: tuple[Found, ...], sure: str, unsure: str) -> list[str]:
    """What was found, under the heading of its band; nothing for what falls under both."""
    bands = (sure, [f for f in found if f.p >= FOUND]), (unsure, [f for f in found if NEAR <= f.p < FOUND])
    return [f"{heading}\n" + "\n".join(f"- {f.thing.told()}" for f in held) for heading, held in bands if held]


# ---- the sessions ----------------------------------------------------------------


@dataclass(frozen=True)
class Earlier:
    """A session a person started, as one line tells it."""

    recorded: Recorded
    directory: Path  # its page's, which need not exist
    cwd: str
    opened: str  # what the user typed first
    last: datetime  # when it was last active

    @property
    def id(self) -> str:
        return self.recorded.id

    @property
    def transcript(self) -> Path:
        return self.recorded.transcript

    @functools.cached_property
    def title(self) -> str:
        return title_of(self.directory) or self.kept_title or f"session {self.id[:8]}"

    @property
    def kept_title(self) -> str:
        """The one its base harness keeps."""
        with self.transcript.open("rb") as f:
            f.seek(max(0, self.transcript.stat().st_size - TAIL))
            tail = f.read().decode(errors="replace").splitlines()
        return kept_title(self.transcript, parsed(tail))

    def named_in(self, message: str, names: dict[str, str]) -> bool:
        """Whether the message names the session: by its title, its id or the start of it, or the short name it is open
        under among `names`."""
        if any(self.id.startswith(part) for part in re.findall(r"\b[0-9a-f]{6}[0-9a-f-]*", message)):
            return True
        title, name = self.title.lower(), names.get(self.id, "")
        return len(title.split()) > 2 and title in message.lower() or bool(name) and re.search(rf"\b{re.escape(name)}\b", message) is not None

    @property
    def headlines(self) -> list[str]:
        return [heading(path) for path in numbered(self.directory / "turns")]

    @property
    def newest(self) -> str:
        records = numbered(self.directory / "turns")
        return heading(records[-1]) if records else ""

    @property
    def thing(self) -> Thing:
        row = f"{self.last:%m-%d} {place(self.cwd)} | {line(self.title, 130)} | {line(self.newest or self.opened, 150)}"
        return Thing(self.id, row, self.whole, self.told)

    def whole(self) -> str:
        entries = read_transcript(self.transcript)
        typed = [(at, text) for at, text in said(entries) if not OWN.match(text)]
        replies = [b["text"] for e in entries if e.get("type") == "assistant" and not e.get("isSidechain")
                   for b in e.get("message", {}).get("content") or [] if isinstance(b, dict) and b.get("type") == "text"]
        parts = {
            "title": line(self.title, 200),
            "typed first": line(self.opened, 700),
            "typed since": " // ".join(line(text, 220) for _, text in typed[1:][-10:]),
            "turn headlines": " // ".join(line(h, 180) for h in self.headlines[-14:]),
            "plan": " // ".join(line(step.text, 120) for step in read_plan(self.directory)[:14]),
            "its last answer ends": line(replies[-1][-600:], 400) if replies else "",
        }
        return "\n".join([f"{typed[0][0].astimezone():%Y-%m-%d %H:%M} to {self.last:%Y-%m-%d %H:%M}, in {place(self.cwd)}",
                          *(f"{name}: {text}" for name, text in parts.items() if text)])

    def told(self) -> str:
        said_last = f"Newest headline: {self.newest}" if self.newest else f"It has no headline yet; it opened with: {line(self.opened, 200)}"
        return f'"{self.title}", {self.state}, last active {self.last:%Y-%m-%d %H:%M}, in {place(self.cwd)}. {said_last}. {self.way}'

    @property
    def state(self) -> str:
        if name := registered_names().get(self.id):
            return f"open as {name}"
        return "open" if any(s.id == self.id for s in live_sessions()) else "ended"

    @property
    def way(self) -> str:
        """Where the session reads it, and where the user opens it."""
        if (page := self.directory / PAGE).is_file():
            return f"Page: {page}, its turns as markdown in {self.directory / 'turns'}; for the user: {hub_unit(self.id) or page.as_uri()}"
        return f"It has no page; transcript: {self.transcript}; for the user: `{self.recorded.resume}` in {place(self.cwd)}"


def recent_sessions(but: str) -> list[Earlier]:
    """Every session a person started that was active within WINDOW, short of `but`, the latest first: those of the
    account this one runs on, and of every other base harness on this host."""
    since = datetime.now().astimezone() - WINDOW
    recent = []
    for s in itertools.chain.from_iterable(map(recorded_sessions, own_homes())):
        last = datetime.fromtimestamp(s.transcript.stat().st_mtime).astimezone()
        if last < since or s.id == but:
            continue
        try:
            opening = opening_of(s.transcript)
        except Exception as e:  # one session, or one base harness's change of format, keeps no other from being found
            session_log.log(s.id, look="left out", why=repr(e)[:500])
            continue
        if opening and not left_out(opening[0]):
            recent.append(Earlier(s, pages_directory(s.home, s.id), *opening, last))
    return sorted(recent, key=lambda s: s.last, reverse=True)


def left_out(cwd: str | Path) -> bool:
    return any(Path(cwd).is_relative_to(place) for place in LEFT_OUT)


def opening_of(transcript: Path) -> tuple[str, str] | None:
    """Where the session started and what the user typed first in it, past the base harness's own commands; None
    where a program started it or the user typed nothing."""
    cwd, by_a_person = front_end.of(transcript).started_in(transcript)
    if not by_a_person:
        return None
    typed = None
    for e in entries_from_the_start(transcript):
        if typed and e.get("type") in ("user", "assistant", "system"):  # the entry after a command says who ran it
            if typed.get("uuid") not in local_commands([e]):
                break
            typed = None
        if not typed and any(not OWN.match(t) for _, t in said([e])):
            typed = e
    return (cwd, said([typed])[0][1]) if typed else None


def opens(message: str, transcript: Path) -> bool:
    """Whether `message` is the first the user typed in the session. Its transcript may not hold it yet, and one that
    forks another session opens with that one's."""
    opening = opening_of(transcript) if transcript.is_file() else None
    return opening is None or opening[1] == message


# ---- the tickets -----------------------------------------------------------------


def project_tickets(cwd: Path, message: str) -> list[Thing]:
    """The tickets not done of the project at `cwd`, short of those the message names."""
    try:
        read = tracker.tracker_of(tracker.tracker_root(cwd))
    except tracker.Refused:
        return []

    def thing(t: "tracker.Ticket") -> Thing:
        whole = f"{t.slug} ({t.status}): {t.title}\n{line(t.brief, 1500)}"
        return Thing(t.slug, f"{t.slug} ({t.status}) | {line(t.title or '', 130)}", lambda: whole, lambda: f'The ticket "{t.title}", {t.status}: {t.path}')

    return [thing(t) for t in read.tickets.values() if t.status != "done" and t.slug not in message]


# ---- a permission ----------------------------------------------------------------


def permissions(directory: Path) -> str:
    """What the session whose notes in `directory` put questions to the user is told: which other session's question
    asks for the same permission. A question already looked for in these words is not looked for again."""
    if switched_off() or left_alone() or not (written := numbered(directory / NOTES)):
        return ""
    before = looked_for()
    new = {tag: card.text for tag, card in cards_of(written[-1].read_text()).items()
           if card.kind == "permission" and (f"{directory.name} {tag}", digest(card.text)) not in before}
    if not new:
        return ""

    def one(tag: str, text: str) -> str:
        def search() -> tuple[str, dict]:
            seen = look(QUESTIONS, f"# The question\n\n{text}", elsewhere.result)
            parts = banded(seen.found, f"{tag} asks for a permission another session asked for already:", f"{tag} may ask for a permission another session asked for:")
            return "\n\n".join(parts), {"picks": seen.picks, "cost": seen.cost, **({"failed": seen.failed} if seen.failed else {})}

        return logged("permissions.jsonl", f"{directory.name} {tag}", search, asked=digest(text))

    with ThreadPoolExecutor(4) as beside:
        elsewhere = beside.submit(asked_elsewhere, directory)
        found = [notice for notice in beside.map(one, new, new.values()) if notice]
    if not found:
        return ""
    return "\n\n".join([
        "mx looked for the permissions this turn asks for among other sessions' questions. The user has not seen this.",
        *found,
        "Before the turn ends, read each one named here and see whether it asks for the same step.\n"
        "- It does, and the user answered: read their own line where they typed it. Where it covers this step as it stands now, act on it.\n"
        "- It does, and it is open: one question is enough, so leave it where it is and say in the notes which question this waits on.\n"
        "- In both, take the question out of the notes and run `session-page narrate` again. Otherwise let it stand.",
    ])


def digest(text: str) -> str:
    return sha256(text.encode()).hexdigest()[:12]


def looked_for() -> set[tuple[str, str]]:
    log = LOGS / "permissions.jsonl"
    return {(e["key"], e["asked"]) for text in log.read_text().splitlines() if (e := entry(text)) and "failed" not in e} if log.is_file() else set()


def asked_elsewhere(directory: Path) -> list[Thing]:
    """The questions other sessions put to the user within WINDOW, the latest session's first. Those of the sessions
    this one continues are its own to ask again."""
    own, before = {directory.name}, directory
    while (named := predecessor(before)) and named not in own:
        own.add(named)
        before = before.parent / named
    return [thing for s in recent_sessions(directory.name) if s.id not in own for thing in questions_of(s)]


def questions_of(s: Earlier) -> Iterator[Thing]:
    for record in numbered(s.directory / "turns"):
        if "\n## Questions" not in record.read_text():
            continue
        try:
            turn = read_turn(record)
        except RecordError:
            continue  # the session it belongs to is sent back for it
        for q in turn.questions:
            if isinstance(q, Question):
                options = " / ".join(line(o.text, 45) for o in q.options)
                yield Thing(f"{s.id} {q.tag}", f"{turn.date} {line(s.title, 60)} | {line(q.headline, 170)} | {options}",
                            functools.partial(question_whole, s, q, turn.date), functools.partial(question_told, s, q, turn.date))


def question_whole(s: Earlier, q: Question, date: str) -> str:
    if not (became := became_of(s, q)):
        return ""
    options = [f"  ({o.letter}) {line(o.text, 250)}" for o in q.options]
    return "\n".join([f"asked {date} by the session {line(s.title, 120)!r}, in {place(s.cwd)}", f"question: {line(f'{q.headline} {q.detail}', 900)}",
                      *options, *([f"recap: {line(q.recap, 700)}"] if q.recap else []), became])


def question_told(s: Earlier, q: Question, date: str) -> str:
    return f'{q.tag} of "{s.title}", {s.state}, asked {date}: {q.headline} {became_of(s, q)}. {s.way}. What they typed is in {s.transcript}'


def became_of(s: Earlier, q: Question) -> str:
    """Whether the question waits or what the user answered; empty where neither holds: another question replaced it,
    or it was settled without his answer."""
    try:
        session = read_whole(s.directory, s.transcript)
    except RecordError:
        return ""
    how = session.settled.get(q.tag)
    named = next((a.named for t in session.turns for a in t.questions if a.handle == q.tag), None)
    if how is None and named and not named.open:
        return f"They answered on its ticket: {line(named.answer, 900)}" if named.ruled else ""
    if how is None:
        return "It still waits for their answer"
    picked = next((f" ({line(o.text, 250)})" for o in q.options if o.letter == how.value.partition(",")[0].strip()), "")
    return f"They answered: {line(how.value, 900)}{picked}" if how.how == "answered" else ""


@functools.cache
def read_whole(directory: Path, transcript: Path) -> Session:
    return read_session(directory, transcript)


# ---- text ------------------------------------------------------------------------


def entry(text: str) -> dict | None:
    """A line of a log or a transcript; None for one that is no JSON, as the one being written can be."""
    try:
        return json.loads(text)
    except ValueError:
        return None


def heading(record: Path) -> str:
    found = re.search(r"^# (.+)$", record.read_text(), re.M)
    return found[1].strip() if found else ""


def line(text: str, n: int) -> str:
    return re.sub(r"\s+", " ", message_text(text) or text).strip()[:n]


def place(cwd: str | Path) -> str:
    return str(cwd).replace(str(Path.home()), "~", 1)
