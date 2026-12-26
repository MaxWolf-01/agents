#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# dependencies = ["tyro", "pyyaml", "markdown-it-py[linkify]"]
# ///
"""The look for what another session already holds: the earlier sessions on a new session's subject, which its page
lists for the user, and the other sessions' questions that ask for a permission this session is about to ask for,
which `session-page narrate` tells the session.

Both open with PICKER, which picks up to three things from a line each. The window and the prompt for picking sessions
come from agent/prototypes/earlier-sessions-on-a-subject-found-in-a-replay/ANSWER.md, which measured them on the first
message alone.

Earlier sessions: `earlier.py <session directory> <transcript>`, which the Stop hook starts as a session's first turn
ends and nothing waits for. WRITER reads the picked ones beside the user's first message and the agent's first answer
and writes the user a note on each that matters here. The notes go in the session's directory (`session_page.EARLIER`)
and the page is rendered again. The session is told nothing. The file is there, empty, from the start of the look, so a
session gets one look.

Permissions: READER says how likely each picked question asks for the same permission. That sets the wording: a finding
from FOUND up, "may ask" from NEAR up, and nothing under it.

MX_EARLIER_SESSIONS=off turns both off. A look that fails says so in its log alone. Each look is one JSON line under
LOGS, `first-messages.jsonl` or `permissions.jsonl`, and holds no text of the user's:
- `key`: the session, or the session and its question; `at`: when it began; `cost` in USD; `secs`; `failed`: why it did
  not finish.
- `picked` and `listed`, for a first message: the sessions WRITER read, and those on the page with their probability, the
  most relevant first.
- `picks`, for a permission: [question, probability, same|near|no], the likeliest first; `asked`: a digest of the
  question, by which the same words are looked for once.
What the user then did with a list is kept by the container hub with what they staged on the page, under `earlier`:
~/.local/state/container-hub/staged/<session>.json on the session's host, [when, opened|followed|copied, which] each.
Why a session got no look is a line of `session_log.LOG`.
Claude Code withholds an account token from its hooks, so a session started on one gets no list: its line says
"Not logged in".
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
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from typing import TypeVar

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[2] / "adapters")]

import front_end  # noqa: E402
import session_log  # noqa: E402
from base_harness import Session as Recorded, entries_from_the_start, live_sessions, own_homes, recorded_sessions, title as kept_title  # noqa: E402
from live_hook import locked  # noqa: E402
from narrator import cards_of  # noqa: E402
from session_dir import left_alone, pages_directory  # noqa: E402
from session_page import (  # noqa: E402
    CARRIED, EARLIER, FRONTMATTER, NOTES, PAGE, EarlierNote, Question, RecordError, Session, local_commands, located, message_text, numbered, own_records,
    predecessor, read_session, read_transcript, read_turn, registered_names, said, title_of, write_page,
)
from session_plan import read_plan  # noqa: E402
from stop_hook import hub_unit  # noqa: E402
from transcripts import parsed  # noqa: E402

MODEL_RUNS = Path(__file__).resolve().parent.parent / "model-runs" / "model-runs"
PICKER, READER, WRITER = "claude-haiku-5-5", "claude-sonnet-5-6", "claude-sonnet-5-6"
TIMEOUT_S = 25  # for one call
WRITER_TIMEOUT_S = 90
FOUND, NEAR = 60, 30  # percent
WINDOW = timedelta(days=30)  # since a session was last active
MOST = 3  # things read closely, and so named at most
RECORDS, RECORD = 12, 1500  # of an earlier session's turns, how many WRITER reads and how much of each, in characters
TAIL = 64 * 1024  # bytes at a transcript's end that hold the title Claude Code last wrote
LOGS = Path.home() / "logs" / "earlier-sessions"
LEFT_OUT = (Path.home() / "work", Path("/tmp"))  # whose sessions stay out of the others': work's words, and tests'
OFF = "MX_EARLIER_SESSIONS"

# A base harness's own commands, which open no matter.
OWN = re.compile(r"/(clear|model|effort|doctor|plugin|config|login|status|resume|rename|compact|context|usage|fast|mcp|hooks|permissions|reload-\w+|exit|cost)(?![\w-])")
# A handoff's frontmatter, as a transcript's JSON holds it: printed, or read with each line's number before it.
HANDED = re.compile(r"(?:\\[nt]|\d: )session: ([0-9a-f]{8}-[0-9a-f-]{27})\\n")

OTHERWISE = """- "near": the same area, tool or project, but another matter.
- "no": unrelated.
"""
PICK_SESSIONS = """A person opened a new session with a coding agent. Below are his first message and the agent's first answer, then earlier sessions of his.
Name the earlier sessions, at most 3, that already worked on the very thing the message takes up: the same problem, task, question or artefact, so that he could have gone on there, or this session needs what was found or decided there. The same tool, project or area with another matter does not count, nor does a recurring chore done anew. Most messages open something new, and then the list is empty.
Give each a probability from 0 to 100 that it is such a session.
Answer with one JSON object and nothing else: {"picks": [{"n": 12, "p": 80}]}"""
WRITE_SESSIONS = """A person opened a new session with a coding agent. Below are his first message and the agent's first answer, then earlier sessions of his that may already have worked on what the message takes up.
He alone reads what you write, beside the new session, to decide whether to open an earlier one or hand it to the agent.
Take each earlier session that holds something for this one: the same problem, task, question or artefact, or something found, built or decided there that this one needs. Leave out one that shares only a tool, project or area. Often none is left, and then the list is empty.
Write for each:
- "line": what that session came to on this matter, in one plain sentence of at most 15 words.
- "why": two to four sentences: what happened there, how it ended, and what of it may matter here. Name what was decided, rejected or left open, and what the new session is about to do again. Say only what the text below holds.
- "p": the probability from 0 to 100 that it matters here.
Write plainly, for someone who has forgotten that session, and speak to him as "you". Put file names and commands in backticks.
Put the most relevant first. Answer with one JSON object and nothing else: {"sessions": [{"n": 2, "p": 80, "line": "...", "why": "..."}]}"""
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
class Thing:
    id: str
    row: str  # the line PICKER chooses by
    whole: Callable[[], str]  # what is read closely; empty where it turns out to hold nothing any more


def picked(system: str, top: str, heading: str, things: list[Thing]) -> tuple[list[tuple[Thing, str]], float]:
    """The things PICKER takes for the matter `top` puts, each with its whole, and the cost."""
    if not things:
        return [], 0
    rows = "\n".join(f"[{n}] {thing.row}" for n, thing in enumerate(things, 1))
    answer, cost = ask(system, f"{top}\n\n# {heading}\n\n{rows}", PICKER)
    chosen = dict.fromkeys(things[int(x["n"]) - 1] for x in answer["picks"] if 0 < int(x["n"]) <= len(things))
    return [(thing, whole) for thing in list(chosen)[:MOST] if (whole := thing.whole())], cost


def numbered_wholes(read: list[tuple[Thing, str]]) -> str:
    return "\n\n".join(f"## {n}\n{whole}" for n, (_, whole) in enumerate(read, 1))


def ask(system: str, prompt: str, model: str, effort: str = "low", timeout_s: int = TIMEOUT_S) -> tuple[dict, float]:
    """The JSON object `model` answers with, and what the call cost in USD. Raises where it gave none."""
    done = subprocess.run(
        [str(MODEL_RUNS), "run", "--site", "earlier-sessions", "--kind", "understand", "--because", "first", "--json", "--timeout", str(timeout_s), "--model", model, "--effort", effort,
         "--system-prompt", system, "--bare", "--unsaved"],
        input=prompt, capture_output=True, text=True, timeout=timeout_s + 5,
    )
    out = entry(done.stdout) or {}
    text = out.get("result", "")
    if done.returncode != 0:
        raise RuntimeError(f"{model} exited {done.returncode}: {text or done.stderr.strip()}")
    return json.loads(text[text.index("{"):text.rindex("}") + 1]), out.get("total_cost_usd") or 0


T = TypeVar("T")


def logged(name: str, key: str, search: Callable[[dict], T], **more: object) -> T | None:
    """What `search` finds, its look written to the log `name` with what `search` noted of it by its end; None where it
    fails, since whatever it runs beside goes on without it."""
    began, entry = time.monotonic(), {"key": key, "at": datetime.now().astimezone().isoformat(timespec="seconds"), **more}
    about: dict = {}
    try:
        found = search(about)
    except Exception as e:
        found, about["failed"] = None, repr(e)[:500]
    try:
        LOGS.mkdir(parents=True, exist_ok=True)
        with (LOGS / name).open("a") as f:
            f.write(json.dumps({**entry, **about, "secs": round(time.monotonic() - began, 1)}) + "\n")
    except OSError:
        pass
    return found


def switched_off() -> bool:
    return os.environ.get(OFF) == "off"


# ---- the earlier sessions a page lists -----------------------------------------


def main() -> None:
    directory, transcript = Path(sys.argv[1]), Path(sys.argv[2])
    try:
        (directory / EARLIER).touch(exist_ok=False)
    except FileExistsError:
        return
    # a message sent as the turn ended is the next turn's
    ended = datetime.fromtimestamp(min(path.stat().st_mtime for path in own_records(directory)), UTC)
    entries = [e for e in read_transcript(transcript) if "timestamp" not in e or datetime.fromisoformat(e["timestamp"]) <= ended]
    cwd, _ = opening_of(transcript) or ("", "")
    if why := no_look(entries, cwd):
        return session_log.log(directory.name, look="none", why=why)
    if notes := list_earlier(directory, transcript, entries, cwd):
        part = (directory / EARLIER).with_suffix(".part")
        part.write_text(json.dumps({"sessions": [asdict(note) for note in notes]}, ensure_ascii=False, indent=1) + "\n")
        part.replace(directory / EARLIER)
        with locked(directory):
            try:
                write_page(read_session(directory, transcript), datetime.now())
            except RecordError as e:  # a record being written: the turn that writes it renders the page
                session_log.log(directory.name, look="page left as it was", why=str(e))


def no_look(entries: list[dict], cwd: str) -> str:
    """Why the session gets no look; empty where it gets one."""
    if switched_off():
        return "switched off"
    if not cwd:
        return "the user typed nothing"
    if left_out(cwd):
        return "a session of ~/work or /tmp"
    # a turn answered before the user's last message: a fork, which opens with another session's turns, or a session
    # older than its page
    spoke = said(entries)[-1][0]
    if any(e.get("type") == "assistant" and e.get("message", {}).get("stop_reason") == "end_turn" and datetime.fromisoformat(e["timestamp"]) < spoke
           for e in entries if not e.get("isSidechain")):
        return "not its first turn"
    return ""


def list_earlier(directory: Path, transcript: Path, entries: list[dict], cwd: str) -> list[EarlierNote] | None:
    """WRITER's note on each earlier session that matters to this one, the most relevant first, as `EARLIER` holds it."""
    message = "\n\n".join(text for _, text in said(entries) if not OWN.match(text))
    answer = "\n\n".join(FRONTMATTER.sub("", path.read_text(), count=1).strip() for path in own_records(directory))
    top = f"# His message, typed in {place(cwd)}\n\n{message[:3000]}\n\n# The agent's first answer\n\n{answer[:6000]}"

    def search(about: dict) -> list[EarlierNote]:
        names, came_from = registered_names(), {*line_before(directory), *HANDED.findall(transcript.read_text())}
        sessions = {s.id: s for s in recent_sessions(directory.name) if s.id not in came_from and not s.named_in(message, names)}
        read, about["cost"] = picked(PICK_SESSIONS, top, "Earlier sessions, the latest first: last active, directory, title, newest headline",
                            [s.thing for s in sessions.values()])
        about |= {"picked": [thing.id for thing, _ in read], "listed": []}
        if not read:
            return []
        written, more = ask(WRITE_SESSIONS, f"{top}\n\n# Earlier sessions, as they stand now\n\n{numbered_wholes(read)}", WRITER, "medium", WRITER_TIMEOUT_S)
        notes = [(read[int(x["n"]) - 1][0].id, x) for x in written["sessions"] if 0 < int(x["n"]) <= len(read)]
        about |= {"listed": [[one, x["p"]] for one, x in notes], "cost": about["cost"] + more}
        return [sessions[one].note(x["line"], x["why"]) for one, x in notes]

    return logged("first-messages.jsonl", directory.name, search)


def line_before(directory: Path) -> set[str]:
    """The sessions this one continues, over handoffs, one after another."""
    before: set[str] = set()
    while (named := predecessor(directory)) and named not in before:
        before.add(named)
        directory = located(directory, named) or directory
    return before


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

    @functools.cached_property
    def records(self) -> list[Path]:
        """The numbered records of its own turns."""
        return [path for path in numbered(self.directory / "turns") if path.name != CARRIED]

    @property
    def headlines(self) -> list[str]:
        return [heading(path) for path in self.records]

    @property
    def newest(self) -> str:
        return heading(self.records[-1]) if self.records else ""

    @property
    def thing(self) -> Thing:
        row = f"{self.last:%m-%d} {place(self.cwd)} | {line(self.title, 130)} | {line(self.newest or self.opened, 150)}"
        return Thing(self.id, row, self.whole)

    def note(self, line: str, why: str) -> EarlierNote:
        """What the page lists of it, with WRITER's words."""
        page, turns = self.directory / PAGE, self.directory / "turns"
        return EarlierNote(self.id, self.title, self.last.isoformat(timespec="minutes"), str(line), str(why),
                           str(page) if page.is_file() else "", str(turns if turns.is_dir() else self.transcript))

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
        records = [FRONTMATTER.sub("", path.read_text(), count=1).strip()[:RECORD] for path in self.records[-RECORDS:]]
        return "\n".join([f"{typed[0][0].astimezone():%Y-%m-%d %H:%M} to {self.last:%Y-%m-%d %H:%M}, in {place(self.cwd)}",
                          *(f"{name}: {text}" for name, text in parts.items() if text),
                          *(f"<turn>\n{text}\n</turn>" for text in records)])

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

    def one(tag: str, text: str) -> str | None:
        def search(about: dict) -> str:
            top = f"# The question\n\n{text}"
            read, about["cost"] = picked(PICK_QUESTIONS, top, "Other sessions' questions: date, the session's title, question, options", elsewhere.result())
            about["picks"] = []
            if not read:
                return ""
            answer, more = ask(READ_QUESTIONS, f"{top}\n\n# Other sessions' questions, as they stand now\n\n{numbered_wholes(read)}", READER)
            found = sorted(((read[int(n) - 1][0], float(x["p"]), str(x["is"])) for n, x in answer["questions"].items() if 0 < int(n) <= len(read)),
                           key=lambda f: -f[1])
            about |= {"picks": [(thing.id, p, what) for thing, p, what in found], "cost": about["cost"] + more}
            return banded(found, tag)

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


def banded(found: list[tuple["Asked", float, str]], tag: str) -> str:
    """What was found, under the heading of its band; nothing for what falls under both."""
    bands = ((f"{tag} asks for a permission another session asked for already:", [q for q, p, _ in found if p >= FOUND]),
             (f"{tag} may ask for a permission another session asked for:", [q for q, p, _ in found if NEAR <= p < FOUND]))
    return "\n\n".join(f"{heading}\n" + "\n".join(f"- {q.told()}" for q in held) for heading, held in bands if held)


def digest(text: str) -> str:
    return sha256(text.encode()).hexdigest()[:12]


def looked_for() -> set[tuple[str, str]]:
    log = LOGS / "permissions.jsonl"
    return {(e["key"], e["asked"]) for text in log.read_text().splitlines() if (e := entry(text)) and "failed" not in e} if log.is_file() else set()


@dataclass(frozen=True)
class Asked(Thing):
    """Another session's question."""

    told: Callable[[], str]  # its item in the notice


def asked_elsewhere(directory: Path) -> list[Asked]:
    """The questions other sessions put to the user within WINDOW, the latest session's first. Those of the sessions
    this one continues are its own to ask again, and one a later context took over is that context's, whose page has
    the answer."""
    own = line_before(directory)
    asked = [(s, record, tag, thing) for s in recent_sessions(directory.name) for record, tag, thing in questions_of(s)]
    taken_over = {(predecessor(s.directory), tag) for s, record, tag, _ in asked if record.name == CARRIED}
    return [thing for s, _, tag, thing in asked if s.id not in own and (s.id, tag) not in taken_over]


def questions_of(s: Earlier) -> Iterator[tuple[Path, str, Asked]]:
    """Each question a record of the session's page holds, by that record and its tag."""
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
                yield record, q.tag, Asked(f"{s.id} {q.tag}", f"{turn.date} {line(s.title, 60)} | {line(q.headline, 170)} | {options}",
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


if __name__ == "__main__":
    main()
