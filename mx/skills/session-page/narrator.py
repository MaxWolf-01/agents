"""The narrator: a model call that writes a turn's record from the notes the session's agent left for it.

The agent writes `notes/NN.md` in the session's directory (RULES.md, The notes); `narrate` has a model write
`turns/NN.md` from the newest of them. The model reads the session as its page shows it (`page_so_far`), the notes of
every turn beside their records, and never a tool call. NARRATOR.md is its system prompt.

The model's text is the record or, after a line `ASK`, questions for the agent. Questions are added to the notes under
ASKED, where the agent answers them, so the notes hold the whole exchange, and a turn gets one round of it.
Critics (critic.py) read the turn's design questions while the model writes that first answer, and what they would
change comes back to the agent in the same round.
Whatever the model wrote, a record parses, passes the checks a record gets as it is written
(`session_page.check_written`), asks what the notes ask and links only what the narrator was shown
(`check_against_notes`). One that fails goes back to the model with the error, ATTEMPTS calls in all.
"""

import os
import re
import sys
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "adapters"))

import critic  # noqa: E402
import model_call  # noqa: E402
import session_log  # noqa: E402
from installed import mx_at  # noqa: E402
from session_page import (  # noqa: E402
    BLIND, FRONTMATTER, NOTES, PICK, STAMP, TICKET, Chat, Link, Question, RecordError, Session, ToDo, Turn, check_linked, check_links,
    check_new_tags, check_ticket_questions, check_written, file_part, held_in_tickets, in_order, local_file, numbered, read_frontmatter, read_session,
    read_transcript, said, sent, settle, settled_in, tracker, turn_of, turn_starts, write_whole,
)

HERE = Path(__file__).resolve().parent
INSTRUCTIONS = HERE / "NARRATOR.md"
EFFORT = "low"
TIMEOUT_S = 90  # for one call
ATTEMPTS = 2
ASKED = "## Asked by the narrator"
CARD_SECTIONS = ("Questions", "To do")
CARD_ITEM = re.compile(r"- \[([QA]\d+)\]")
KIND = re.compile(r"Kind:\s*(\S+)")
MATTERS_ITEM = re.compile(r"matters:\s*(\S.*)", re.I)
WHY_ITEM = re.compile(r"why:\s*(\S.*)", re.I)
UNBLOCKS_ITEM = re.compile(r"unblocks:\s*(\S.*)", re.I)
OPTION_ITEM = re.compile(r"\s+- \(([a-z])\)")
MARK = "*my pick*"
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
    log_weighed(session, notes)
    asked_before = any(heading in notes.read_text() for heading in (ASKED, critic.HEADING))
    found, early, why_none = beside_critics(session, notes, prompt, asked_before, transcript)
    if found:
        return asked(session, notes, record, critic.section(found), asks(early), why_none)
    draft = why = ""
    for _ in range(ATTEMPTS):
        try:
            text = early or drafted(prompt + (again(draft, why) if why else ""), TIMEOUT_S, "checks" if why else "cut-off" if why_none else "first")
        except model_call.FAILED as e:
            why = str(e)
            break
        early = ""
        questions = asks(text)
        if questions and not asked_before:
            return asked(session, notes, record, "", questions)
        draft = text
        try:
            if questions:
                raise RecordError(record, None, "the notes hold the agent's answers already, so this answer has to be the record")
            check_against_notes(record, text, notes.read_text(), prompt)
            write_whole(record, framed(front, text))
            now = read_session(directory, transcript)
            turn = next(t for t in now.turns if t.path == record)
            check_written(now, {record.resolve()}, turn)
            check_matters(turn, notes.read_text())
            return logged(session, Narration("written", notes, record, text))
        except RecordError as e:
            why = str(e)
            restore(record, before)
    return logged(session, Narration("failed", notes, record, draft, why))


def drafted(prompt: str, timeout_s: int, because: str = "first") -> str:
    """What the narrating model answers to `prompt`."""
    return unfenced(model_call.answer(INSTRUCTIONS.read_text(), prompt, site="narrator", effort=EFFORT, timeout_s=timeout_s, because=because))


def asked(session: Session, notes: Path, record: Path, criticism: str, questions: str, why: str = "") -> Narration:
    """Put to the agent, in its notes, the critic's section and the narrator's questions, whichever there are; `why` is
    why the narrator had no say."""
    text = "\n\n".join(part for part in (criticism, questions and f"{ASKED}\n\n{questions}") if part)
    write_whole(notes, f"{notes.read_text().rstrip()}\n\n{text}\n")
    return logged(session, Narration("asked", notes, record, text, why))


# ---- the critic's part ------------------------------------------------------


def beside_critics(session: Session, notes: Path, prompt: str, asked_before: bool, transcript: Path) -> tuple[dict[str, critic.Found], str, str]:
    """What critics would change in the questions the notes ask anew, by tag, and the narrator's answer to `prompt`
    given meanwhile, or why there is none. The narrator gets the critics' time and no more, so that the turn never waits
    longer for the two than for one critic; where there is no critic it is not asked here.
    Each question gets one line of the log, whatever kept a critic from it."""
    past = {e["question"]: e["critic"] for e in session_log.entries() if e["session_id"] == session.id and e.get("critic") not in (None, "weighed")}
    replaced = {new: old for turn in (*session.turns, turn_from(notes, session.root)) for old, new in turn.superseded.items()}

    def kept_from(tag: str, card: Card) -> str:
        line = asked_as(tag, replaced)
        if card.blind or card.kind != "design":
            return "blind" if card.blind else card.kind
        if any(past.get(earlier) == "ran" for earlier in line):
            return "criticised before"
        if asked_before:
            return "added after the round"
        tosses[tag] = critic.tossed(session.id, line[-1], session.root)
        return "" if tosses[tag].value else "coin" if tosses[tag].tried else "no trial"

    tosses: dict[str, critic.trial.Toss] = {}
    cards = {tag: card for tag, card in cards_of(notes.read_text()).items() if tag.startswith("Q") and tag not in past}
    why = {tag: kept_from(tag, card) for tag, card in cards.items()}
    theirs = everything_said(session, notes, transcript) if not all(why.values()) else []
    found: dict[str, critic.Found] = {}
    early = why_none = ""
    with ThreadPoolExecutor(len(cards) + 1) as pool:
        calls = {tag: pool.submit(critic.read, card.text, artefacts_of(card.text, session), theirs) for tag, card in cards.items() if not why[tag]}
        narrating = pool.submit(drafted, prompt, critic.TIMEOUT_S) if calls else None
    for tag, card in cards.items():
        entry = {"critic": "not run", "why": why[tag]}
        if tag in calls:
            try:
                found[tag] = critic.Found(card.options, calls[tag].result())
                entry = {"critic": "ran", "said": found[tag].answers}
            except model_call.FAILED as e:
                entry = {"critic": "failed", "why": str(e)}
        side = {"tried": tosses[tag].tried, "mx": mx_at()} if tag in tosses and tosses[tag].tried else {}
        session_log.log(session.id, **entry, **side, question=tag, notes=str(notes), asked=card.text)
    if narrating:
        try:
            early = narrating.result()
        except model_call.FAILED as e:
            why_none = str(e)
    return found, early, why_none


def everything_said(session: Session, notes: Path, transcript: Path) -> list[str]:
    """The user's messages up to the turn `notes` are for, oldest first."""
    earlier = in_order([t for t in session.turns if t.number < int(notes.stem)], list(session.chats))
    return [*(m for t in earlier for m in t.messages), *since(earlier, transcript)[0]]


def asked_as(tag: str, replaced: dict[str, str]) -> list[str]:
    """The tags one question has gone by, newest first: its own, then each it superseded."""
    line = [tag]
    while (old := replaced.get(line[-1])) and old not in line:
        line.append(old)
    return line


def artefacts_of(question: str, session: Session) -> dict[str, Path]:
    """The files a question's sub-items name, by the path they are named under."""
    named = {path: local_file(file_part(path), session.root, session.directory)
             for line in question.split("\n")[1:] if line.strip().startswith("- ") and (path := path_of(line.strip()[2:]))}
    return {path: file for path, file in named.items() if os.path.isfile(file)}


def log_weighed(session: Session, notes: Path) -> None:
    """What the session made of the critic's answers: its account, and the question as it now stands, empty where it is gone."""
    text = notes.read_text()
    cards = cards_of(text)
    for tag, weighed in critic.weighed_in(text).items():
        session_log.log(session.id, critic="weighed", question=tag, notes=str(notes), account=weighed.account,
                        now=cards[tag].text if tag in cards else "")


# ---- what the narrator reads ------------------------------------------------


def page_so_far(session: Session, notes: Path, transcript: Path) -> str:
    """The session up to the turn `notes` are for, as its page shows it, then that turn's messages, the plan and its
    notes."""
    number = int(notes.stem)
    earlier = in_order([t for t in session.turns if t.number < number], list(session.chats))
    parts = [f"<title>{session.title}</title>"]
    for t in earlier:
        parts += messages(t.messages, [(s.who, s.text) for s in t.sent])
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
    """What the user and others said in the turns after the newest of the `earlier` records, which is what the
    page will show above the record now written (`session_page.bucket`)."""
    entries = read_transcript(transcript)
    starts = sorted(turn_starts(entries))
    newest = max((t.written for t in earlier if t.written), default=None)

    def later(at: datetime) -> bool:
        return newest is None or turn_of(starts, at) > turn_of(starts, newest)

    return [m for at, m in said(entries) if later(at)], [(s.who, s.text) for at, s in sent(entries) if later(at)]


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
    return FRONTMATTER.match(text)[1] or ""


def framed(front: str, text: str) -> str:
    """The record as its file holds it: the headline and sections `text` under the frontmatter."""
    now = datetime.now(UTC)
    return f"---\ndate: {now.astimezone():%Y-%m-%d}\n{front}{STAMP}: {now.isoformat()}\n---\n\n{text}\n"


def restore(path: Path, text: str | None) -> None:
    if text is None:
        path.unlink(missing_ok=True)
    else:
        write_whole(path, text)


@dataclass(frozen=True)
class Card:
    """What the user's answer to a question or to-do is read by, which the narrator keeps as the notes have it."""

    options: tuple[str, ...] = ()
    picks: tuple[str, ...] = ()  # the options marked as the agent's pick
    ticket: str = ""
    blind: str = ""
    # the notes' alone: which kind of question it is, and the item as they write it
    kind: str = field(default="", compare=False, repr=False)
    text: str = field(default="", compare=False, repr=False)
    matters: str = field(default="", compare=False, repr=False)
    why: str = field(default="", compare=False, repr=False)  # in each one's own words, as is what it unblocks
    unblocks: str = field(default="", compare=False, repr=False)


def cards_of(text: str) -> dict[str, Card]:
    """Each question and to-do of notes or a record, by tag."""
    lines: dict[str, list[str]] = {}
    section, tag = "", ""
    for line in text.split("\n"):
        if heading := re.match(r"##\s+(.+?)\s*$", line):
            section, tag = heading.group(1), ""
        elif section in CARD_SECTIONS and (item := CARD_ITEM.match(line)):
            tag = item.group(1)
            lines[tag] = [line]
        elif tag:
            lines[tag].append(line)

    def one(pattern: re.Pattern, under: list[str], pick: Callable[[re.Match], str]) -> str:
        return next((pick(m) for line in under if (m := pattern.fullmatch(line.strip().removeprefix("- ")))), "")

    def picks(under: list[str]) -> tuple[str, ...]:
        options = re.split(r"^\s+- ", "\n".join(under), flags=re.M)
        return tuple(o[1] for o in options if re.match(r"\([a-z]\)", o) and PICK.search(o))

    return {tag: Card(tuple(m.group(1) for line in under if (m := OPTION_ITEM.match(line))), picks(under),
                      one(TICKET, under, lambda m: f"{m.group(1)} {m.group(2)}"), one(BLIND, under, lambda m: m.group(1)),
                      one(KIND, under, lambda m: m.group(1)), "\n".join(under).strip(), one(MATTERS_ITEM, under, lambda m: m.group(1)),
                      one(WHY_ITEM, under, lambda m: m.group(1)),
                      one(UNBLOCKS_ITEM, under, lambda m: m.group(1)))
            for tag, under in lines.items()}


def links_in(text: str) -> list[str]:
    """The path or URL of each item under the `## Links` of notes or a record: a markdown link's, or the item's first word."""
    section = re.search(r"^## Links\s*\n(.*?)(?=^## |\Z)", text, re.S | re.M)
    items = [line[2:] for line in section.group(1).split("\n") if line.startswith("- ")] if section else []
    return [path_of(i) for i in items if i.strip()]


def path_of(item: str) -> str:
    """The path or URL an item of the notes or a record opens with: a markdown link's, or its first word."""
    return m.group(1) if (m := LINK_TARGET.search(item)) else item.split()[0].strip("`").rstrip(":").strip("`")


def check_notes(session: Session, notes: Path) -> None:
    """What a record takes from its notes as they stand holds: its tags, what they settle, its tickets and its artefacts."""
    turn = turn_from(notes, session.root)
    cards = cards_of(notes.read_text())
    for tag, card in cards.items():
        if not tag.startswith("Q") or card.blind:
            continue
        if card.kind not in critic.KINDS:
            raise RecordError(notes, None, f"{tag} needs a `  - Kind: <kind>` line under it: {', '.join(critic.KINDS)}, which {HERE / 'RULES.md'} tells apart")
        if not card.matters:
            raise RecordError(notes, None, f"{tag} needs a `  - Matters: <whether the choice matters, and what hangs on it>` line under it. Where little hangs on it, "
                                           "the call may be yours to make")
        if len(card.options) < 2:
            raise RecordError(notes, None, f"{tag} needs at least two options, each a `  - (a) …` line under it, or a `  - Blind: <path>` line")
        if len(card.picks) > 1:
            raise RecordError(notes, None, f"{tag} marks {len(card.picks)} options `{MARK}`: mark the one you would take")
        if not card.why and (card.picks or card.kind != "fact"):
            raise RecordError(notes, None, f"{tag} needs a `  - Why: <one line>` line under it: why you would take the option you mark `{MARK}`, "
                                           "or, where you truly have no pick, why you have none")
    for tag, weighed in critic.weighed_in(notes.read_text()).items():
        if not weighed.account:
            raise RecordError(notes, None, f"{tag} has nothing after `{critic.WEIGHED[2:]}`. {critic.TO_WEIGH}")
        if tag in cards and (unnamed := [f"({letter})" for letter in weighed.drops if f"({letter})" not in weighed.account]):
            raise RecordError(notes, None, f"{tag}'s `{critic.WEIGHED[2:]}` does not say what became of {', '.join(unnamed)}, which the critic would take out. {critic.TO_WEIGH}")
        if tag in cards and (now := len(cards[tag].options)) > weighed.options:
            raise RecordError(notes, None, f"{tag} has {now} options and had {weighed.options} before the critic: a new one takes the place of a weaker one")
    settle([*(t for t in session.turns if t.number < turn.number), turn])
    check_new_tags(session, turn)
    check_ticket_questions(session.root, turn)
    check_links(session.root, session.directory, turn)
    leaned = (Link("", path, "") for card in cards.values() for path in artefacts_of(card.text, session))
    check_linked(session, replace(turn, links=(*turn.links, *leaned)))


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
        if card.why and not written[tag].why:
            raise RecordError(record, None, f"the notes say why the agent would take its pick on {tag}, or has none, and the record has no `- Why:` line for it")
        if card.unblocks and not written[tag].unblocks:
            raise RecordError(record, None, f"the notes say what {tag} unblocks and the record has no `- Unblocks:` line for it")
    if unlinked := [path for path in links_in(notes) if path not in links_in(text)]:
        raise RecordError(record, None, f"the notes list {unlinked[0]} under ## Links and the record does not list it there")
    linked = set(LINK_TARGET.findall(text))
    if invented := sorted(path for path in linked if not path.startswith("#") and path not in shown):
        raise RecordError(record, None, f"{invented[0]} is a path neither the notes nor the page holds")


def check_matters(turn: Turn, notes: str) -> None:
    """Each question says what the notes' `Matters:` line does, before its options."""
    cards = cards_of(notes)
    for q in turn.questions:
        if isinstance(q, Question) and cards[q.tag].matters and not q.detail:
            raise RecordError(turn.path, None, f"nothing after {q.tag}'s question says whether the choice matters and what hangs on it, which the notes' `Matters:` line has")


def logged(session: Session, n: Narration) -> Narration:
    session_log.log(session.id, narrated=n.how, notes=str(n.notes), record=str(n.record), text=n.text, **({"why": n.why} if n.why else {}))
    return n
