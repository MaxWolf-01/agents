"""The narrator: a model call that writes a turn's record from the notes the session's agent left for it.

The agent writes `notes/NN.md` in the session's directory (RULES.md, The notes); `narrate` has a model write
`turns/NN.md` from the newest of them. The model reads the session as its page shows it (`page_so_far`), the notes of
every turn beside their records, and never a tool call. NARRATOR.md is its system prompt.

`answer` is the one place that knows which model narrates and how it is reached. It takes a system prompt and a prompt
and gives back text, so a narrator on another base harness changes nothing else here.

The model's text is the record or, after a line `ASK`, questions for the agent. Questions are added to the notes under
ASKED, where the agent answers them, so the notes hold the whole exchange, and a turn gets one round of it.
Whatever the model wrote, a record parses, passes the checks a record gets as it is written
(`session_page.check_written`), asks what the notes ask and links only what the narrator was shown
(`check_against_notes`). One that fails goes back to the model with the error, ATTEMPTS calls in all.
"""

import os
import re
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

import session_log
from session_page import (
    BLIND, NOTES, STAMP, TICKET, Chat, Link, Question, RecordError, Session, ToDo, Turn, check_links, check_ticket_questions,
    check_written, held_in_tickets, in_order, numbered, read_frontmatter, read_session, read_transcript, said, sent, settle, settled_in,
    tracker, turn_of, turn_starts,
)

HERE = Path(__file__).resolve().parent
INSTRUCTIONS = HERE / "NARRATOR.md"
MODEL_RUNS = HERE.parent / "model-runs" / "model-runs"  # every model run goes through it, one line each in its log
MODEL, EFFORT = "claude-opus-5-6", "low"
TIMEOUT_S = 90  # for one call
ATTEMPTS = 2
ASKED = "## Asked by the narrator"
CARD_SECTIONS = ("Questions", "To do")
CARD_ITEM = re.compile(r"- \[([QA]\d+)\]")
OPTION_ITEM = re.compile(r"\s+- \(([a-z])\)")
LINK_TARGET = re.compile(r"\]\(([^()\s]+)\)")


@dataclass(frozen=True)
class Narration:
    """What narrating a turn came to."""

    how: Literal["written", "asked", "failed"]
    notes: Path
    record: Path
    text: str = ""  # the record as written, the questions, or the last draft that failed its checks
    why: str = ""  # why it failed


class Refused(Exception):
    """Nothing to narrate, or notes no record can be written from: the agent's to fix, in these words."""


def narrate(directory: Path, transcript: Path) -> Narration:
    """Write the record of the newest notes in the session's `directory`. Raises Refused before any model call where
    there are none, their record is an earlier turn's, or they are wrong themselves."""
    if not (written := numbered(directory / NOTES)):
        raise Refused(f"no notes in {directory / NOTES}")
    notes = written[-1]
    record = directory / "turns" / notes.name
    before = record.read_text() if record.exists() else None
    session = read_session(directory, transcript)
    own = next((t for t in session.turns if t.path == record), None)
    if own and own.written and session.began and own.written < session.began:
        raise Refused(f"{record} is an earlier turn's record. This turn's notes go in a file of their own, which `session-page` names")
    try:  # what only the agent can put right, found before a model is paid to write
        front = settled_by(notes)
        check_notes(session, notes)
    except RecordError as e:
        raise Refused(str(e)) from None
    record.parent.mkdir(exist_ok=True)

    prompt = page_so_far(session, notes, transcript)
    asked_before = ASKED in notes.read_text()
    draft = why = ""
    for _ in range(ATTEMPTS):
        try:
            text = unfenced(answer(INSTRUCTIONS.read_text(), prompt + (again(draft, why) if why else "")))
        except (RuntimeError, OSError, subprocess.TimeoutExpired) as e:
            why = str(e)
            break
        questions = asks(text)
        if questions and not asked_before:
            notes.write_text(f"{notes.read_text().rstrip()}\n\n{ASKED}\n\n{questions}\n")
            return logged(session, Narration("asked", notes, record, questions))
        draft = text
        try:
            if questions:
                raise RecordError(record, None, "the notes hold the agent's answers already, so this answer has to be the record")
            check_against_notes(record, text, notes.read_text(), prompt)
            record.write_text(framed(front, text))
            now = read_session(directory, transcript)
            check_written(now, {record.resolve()}, next(t for t in now.turns if t.path == record))
            return logged(session, Narration("written", notes, record, text))
        except RecordError as e:
            why = str(e)
            restore(record, before)
    return logged(session, Narration("failed", notes, record, draft, why))


def answer(system: str, prompt: str) -> str:
    """What the narrating model answers to `prompt` under `system`. Raises RuntimeError with the reason where it
    gave no whole answer."""
    done = subprocess.run(
        [str(MODEL_RUNS), "run", "--site", "narrator", "--timeout", str(TIMEOUT_S), "--bare", "--",
         "claude", "-p", "--model", MODEL, "--effort", EFFORT, "--system-prompt", system],
        input=prompt, capture_output=True, text=True, timeout=TIMEOUT_S + 10,
        # FORCE_PROMPT_CACHING_5M (undocumented in Claude Code 2.1.309) writes the cache at the 5-minute rate, 1.25x
        # input instead of the 1-hour 2x; turns come further apart than either.
        env={**os.environ, "FORCE_PROMPT_CACHING_5M": "1"},
    )
    if done.returncode != 0:
        ended = f"ran past {TIMEOUT_S}s" if done.returncode == 124 else f"exited {done.returncode}"
        raise RuntimeError(f"the narrator's model {ended}: {(done.stderr.strip() or done.stdout.strip())[:300]}")
    return done.stdout


# ---- what the narrator reads ------------------------------------------------


def page_so_far(session: Session, notes: Path, transcript: Path) -> str:
    """The session up to the turn `notes` are for, as its page shows it, then that turn's messages, the plan and its
    notes."""
    number = int(notes.stem)
    earlier = in_order([t for t in session.turns if t.number < number], list(session.chats))
    parts = [f"<title>{session.title}</title>"]
    for t in earlier:
        parts += messages(t.messages, [(s.name, s.text) for s in t.sent])
        if isinstance(t, Chat):
            parts.append(fenced("reply", t.reply))
            continue
        if (theirs := notes.parent / t.path.name).exists():
            parts.append(fenced("notes", theirs.read_text(), f' turn="{t.key}"'))
        parts.append(fenced("record", t.path.read_text(), f' turn="{t.key}"'))
    parts += messages(*since(earlier, transcript))
    if (plan := session.directory / "plan").is_file():
        parts.append(fenced("plan", plan.read_text()))
    parts.append(fenced("notes", notes.read_text(), f' turn="{notes.stem}" now="yes"'))
    return "\n\n".join(parts)


def since(earlier: list[Turn | Chat], transcript: Path) -> tuple[list[str], list[tuple[str, str]]]:
    """What the user and other sessions said in the turns after the newest of the `earlier` records, which is what the
    page will show above the record now written (`session_page.bucket`)."""
    entries = read_transcript(transcript)
    starts = sorted(turn_starts(entries))
    newest = max((t.written for t in earlier if t.written), default=None)

    def later(at: datetime) -> bool:
        return newest is None or turn_of(starts, at) > turn_of(starts, newest)

    return [m for at, m in said(entries) if later(at)], [(s.name, s.text) for at, s in sent(entries) if later(at)]


def messages(said_: tuple[str, ...] | list[str], sent_: list[tuple[str, str]]) -> list[str]:
    return [fenced("user", m) for m in said_] + [fenced("session", text, f' name="{name}"') for name, text in sent_]


def fenced(tag: str, text: str, attributes: str = "") -> str:
    return f"<{tag}{attributes}>\n{text.strip()}\n</{tag}>"


def again(draft: str, why: str) -> str:
    return (f"\n\n{fenced('draft', draft)}\n\n<error>\n{why}\n</error>\n\n"
            "Your draft above was refused for that error. Answer with the whole record again, the error fixed.")


# ---- what the narrator answered ---------------------------------------------


def unfenced(text: str) -> str:
    """The answer without a code fence around the whole of it."""
    text = text.strip()
    whole = re.fullmatch(r"```\w*\n(.*)\n```", text, re.S)
    return whole.group(1).strip() if whole else text


def asks(text: str) -> str:
    """The questions of an answer that asks, one item per line; empty for a record."""
    first, _, rest = text.partition("\n")
    return rest.strip() if first.strip().strip(":*`") == "ASK" else ""


def settled_by(notes: Path) -> str:
    """The notes' frontmatter lines, which the record takes as they stand: what the turn answered and superseded."""
    text = notes.read_text()
    if not text.startswith("---\n"):
        return ""
    read_frontmatter(notes, required=set(), allowed={"answered", "superseded"})
    return text[4:text.index("---\n", 4)]


def framed(front: str, text: str) -> str:
    """The record as its file holds it: the headline and sections `text` under the frontmatter."""
    now = datetime.now(UTC)
    return f"---\ndate: {now.astimezone():%Y-%m-%d}\n{front}{STAMP}: {now.isoformat()}\n---\n\n{text}\n"


def restore(path: Path, text: str | None) -> None:
    if text is None:
        path.unlink(missing_ok=True)
    else:
        path.write_text(text)


@dataclass(frozen=True)
class Card:
    """What the user's answer to a question or to-do is read by, which the narrator keeps as the notes have it."""

    options: tuple[str, ...] = ()
    ticket: str = ""
    blind: str = ""


def cards_of(text: str) -> dict[str, Card]:
    """Each question and to-do of notes or a record, by tag."""
    lines: dict[str, list[str]] = {}
    section, tag = "", ""
    for line in text.split("\n"):
        if heading := re.match(r"##\s+(.+?)\s*$", line):
            section, tag = heading.group(1), ""
        elif section in CARD_SECTIONS and (item := CARD_ITEM.match(line)):
            tag = item.group(1)
            lines[tag] = []
        elif tag:
            lines[tag].append(line)

    def one(pattern: re.Pattern, under: list[str], pick: Callable[[re.Match], str]) -> str:
        return next((pick(m) for line in under if (m := pattern.fullmatch(line.strip().removeprefix("- ")))), "")

    return {tag: Card(tuple(m.group(1) for line in under if (m := OPTION_ITEM.match(line))),
                      one(TICKET, under, lambda m: f"{m.group(1)} {m.group(2)}"), one(BLIND, under, lambda m: m.group(1)))
            for tag, under in lines.items()}


def links_in(text: str) -> list[str]:
    """The path or URL of each item under the `## Links` of notes or a record: a markdown link's, or the item's first word."""
    section = re.search(r"^## Links\s*\n(.*?)(?=^## |\Z)", text, re.S | re.M)
    items = [line[2:] for line in section.group(1).split("\n") if line.startswith("- ")] if section else []
    return [m.group(1) if (m := LINK_TARGET.search(i)) else i.split()[0].strip("`").rstrip(":").strip("`") for i in items if i.strip()]


def check_notes(session: Session, notes: Path) -> None:
    """What a record takes from its notes as they stand holds: its tags, what they settle, its tickets and its artefacts."""
    turn = turn_from(notes, session.root)
    for tag, card in cards_of(notes.read_text()).items():
        if tag.startswith("Q") and not card.blind and len(card.options) < 2:
            raise RecordError(notes, None, f"{tag} needs at least two options, each a `  - (a) …` line under it, or a `  - Blind: <path>` line")
    settle([*(t for t in session.turns if t.number < turn.number), turn])
    check_ticket_questions(session.root, turn)
    check_links(session.root, session.directory, turn)


def turn_from(notes: Path, root: Path) -> Turn:
    """The turn its notes describe, as far as they fix it: every word of it is still to be written."""
    text = notes.read_text()
    front = read_frontmatter(notes, set(), {"answered", "superseded"})[0] if text.startswith("---\n") else {}
    cards = cards_of(text)
    turn = Turn(
        number=int(notes.stem), path=notes, date="", headline="",
        questions=tuple(Question(tag, "", "", blind=card.blind, ticket=card.ticket) for tag, card in cards.items() if tag.startswith("Q")),
        todos=tuple(ToDo(tag, "") for tag in cards if tag.startswith("A")),
        links=tuple(Link("", path, "") for path in links_in(text)),
        **settled_in(notes, front),
    )
    return held_in_tickets([turn], root / tracker.TICKETS)[0]


def check_against_notes(record: Path, text: str, notes: str, shown: str) -> None:
    """The record puts to the user exactly what the notes do, lists every artefact they list, and links nothing the
    narrator was not shown."""
    wanted, written = cards_of(notes), cards_of(text)
    if left := [tag for tag in wanted if tag not in written]:
        raise RecordError(record, None, f"the notes put {', '.join(left)} to the user and the record does not")
    if added := [tag for tag in written if tag not in wanted]:
        raise RecordError(record, None, f"the record puts {', '.join(added)} to the user and the notes do not")
    for tag, card in wanted.items():
        if written[tag] != card:
            raise RecordError(record, None, f"{tag} has {written[tag]} in the record and {card} in the notes; the user's answer is read by these")
    if unlinked := [path for path in links_in(notes) if path not in links_in(text)]:
        raise RecordError(record, None, f"the notes list {unlinked[0]} under ## Links and the record does not list it there")
    linked = set(LINK_TARGET.findall(text))
    if invented := sorted(path for path in linked if not path.startswith("#") and path not in shown):
        raise RecordError(record, None, f"{invented[0]} is a path neither the notes nor the page holds")


def logged(session: Session, n: Narration) -> Narration:
    session_log.log(session.id, narrated=n.how, notes=str(n.notes), record=str(n.record), text=n.text, **({"why": n.why} if n.why else {}))
    return n
