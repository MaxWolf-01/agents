"""What the user asked a session to understand something, and what answered it, as the finder (`find_questions.py`) keeps it.

Each context keeps its own turns' questions in its directory, in `QUESTIONS_FOUND`. A question answered in a later
context has its answer in that context's file, so a context two sessions went on from has one answer in each of them.
"""

import json
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path

QUESTIONS_FOUND = "questions.json"
# Under a session's `turns/`, the record of what the page of the session before left open, which `pickup.py` writes and no
# turn of the session's own does. Its questions and to-dos keep their tags, so the session's own number on from them.
CARRIED = "00.md"
# The id of a chat turn's block, and its record's name without the ending: when it was written, in UTC, so that names sort as times do.
CHAT_ID = "chat-%Y%m%dT%H%M%SZ"


@dataclass(frozen=True)
class Place:
    """A turn, in the context whose directory holds it."""

    context: Path
    turn: str  # the id of its block on that context's page

    @property
    def number(self) -> str:
        """As the page numbers it; empty for a chat turn."""
        return self.turn[1:] if self.turn[1:].isdigit() else ""

    @property
    def ended(self) -> str:
        """When a chat turn ended, to the minute, which its block's id says."""
        return f"{datetime.strptime(self.turn, CHAT_ID).replace(tzinfo=UTC).astimezone():%Y-%m-%d %H:%M}"


@dataclass(frozen=True)
class Asked:
    id: str  # the same in every context that shows it
    place: Place  # where the user asked it
    at: str  # when that turn ended, in ISO form
    title: str
    words: str  # the user's own
    answer: str = ""  # as markdown; empty while nothing answered it
    answered: Place | None = None  # where


@dataclass(frozen=True)
class Found:
    """What one context's file holds, by the id of a turn's block."""

    turns: dict[str, dict]  # a turn that was read: `at`, `asked` (title, words, answer), `answered` (question, answer)
    failed: dict[str, int]  # how often a turn's reading has failed that has not succeeded since
    lost: bool = False  # the transcript of the context is not on this host, so its other turns cannot be read


def read(directory: Path) -> Found:
    try:
        return Found(**json.loads((directory / QUESTIONS_FOUND).read_text()))
    except FileNotFoundError:
        return Found({}, {})


def dumped(found: Found) -> str:
    return json.dumps(vars(found), ensure_ascii=False, indent=1) + "\n"


def with_turn(found: Found, turn: str, entry: dict) -> Found:
    return replace(found, turns=found.turns | {turn: entry}, failed={k: v for k, v in found.failed.items() if k != turn})


def with_failure(found: Found, turn: str) -> Found:
    return replace(found, failed=found.failed | {turn: found.failed.get(turn, 0) + 1})


def unread(directory: Path) -> list[str]:
    """The context's turns nobody has looked through for questions."""
    names = (path.stem for path in (directory / "turns").glob("*.md") if path.name != CARRIED)
    return sorted({f"t{name}" if name.isdigit() else name for name in names} - read(directory).turns.keys())


@dataclass(frozen=True)
class Behind:
    """What keeps the list of questions from being whole."""

    failed: tuple[Place, ...] = ()  # each turn that could not be read, and is tried again
    waiting: int = 0  # turns nobody has tried yet, where that is more than the one whose end starts the finder
    lost: tuple[Path, ...] = ()  # each context with turns nobody read, whose transcript is gone


def behind(contexts: Iterable[Path]) -> Behind:
    left = [(directory, read(directory), turns) for directory in contexts if (turns := unread(directory))]
    failed = tuple(Place(directory, turn) for directory, found, turns in left if not found.lost for turn in turns if turn in found.failed)
    untried = sum(len(turns) for _, found, turns in left if not found.lost) - len(failed)
    return Behind(failed, untried if untried > 1 else 0, tuple(directory for directory, found, _ in left if found.lost))


def questions_of(contexts: Iterable[Path]) -> tuple[Asked, ...]:
    """Every question asked in the contexts, in the order asked, with the first answer one of them gave."""
    read_turns = sorted(((Place(directory, turn), entry) for directory in contexts for turn, entry in read(directory).turns.items()),
                        key=lambda t: t[1]["at"])
    questions = {q.id: q for place, entry in read_turns for q in asked_by(place, entry)}
    for place, entry in read_turns:
        for a in entry["answered"]:
            if (q := questions.get(a["question"])) and not q.answer:
                questions[q.id] = replace(q, answer=a["answer"], answered=place)
    return tuple(questions.values())


def asked_by(place: Place, entry: dict) -> Iterator[Asked]:
    for n, q in enumerate(entry["asked"], 1):
        yield Asked(f"{place.context.name}/{place.turn}.{n}", place, entry["at"], q["title"], q["words"], q["answer"], place if q["answer"] else None)
