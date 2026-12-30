"""What the user asked a session to understand something, and what answered it, as the finder (`find_questions.py`) keeps it.

Each context keeps its own turns' questions in its directory, in `QUESTIONS_FOUND`. A question answered in a later
context has its answer in that context's file, so a context two sessions went on from has one answer in each of them.
"""

import json
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, replace
from pathlib import Path

QUESTIONS_FOUND = "questions.json"
CARRIED = "00.md"  # under a session's `turns/`, the record a pickup writes, which is no turn of the session's own


@dataclass(frozen=True)
class Place:
    """A turn, in the context whose directory holds it."""

    context: Path
    turn: str  # the id of its block on that context's page

    @property
    def number(self) -> str:
        """As the page numbers it; empty for a chat turn."""
        return self.turn[1:] if self.turn[1:].isdigit() else ""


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
    failed: dict[str, dict]  # a turn whose reading failed and has not succeeded since: `times`, `why`


def read(directory: Path) -> Found:
    """A file that does not parse is as good as none: the finder reads the turns again."""
    try:
        held = json.loads((directory / QUESTIONS_FOUND).read_text())
        return Found(held["turns"], held["failed"])
    except (OSError, ValueError, KeyError, TypeError):
        return Found({}, {})


def dumped(found: Found) -> str:
    return json.dumps({"turns": found.turns, "failed": found.failed}, ensure_ascii=False, indent=1) + "\n"


def with_turn(found: Found, turn: str, entry: dict) -> Found:
    return Found(found.turns | {turn: entry}, {k: v for k, v in found.failed.items() if k != turn})


def with_failure(found: Found, turn: str, why: str) -> Found:
    return replace(found, failed=found.failed | {turn: {"times": found.failed.get(turn, {}).get("times", 0) + 1, "why": why}})


def unread(directory: Path) -> list[str]:
    """The context's turns nobody has looked through for questions."""
    names = (path.stem for path in (directory / "turns").glob("*.md") if path.name != CARRIED)
    return sorted({f"t{name}" if name.isdigit() else name for name in names} - read(directory).turns.keys())


@dataclass(frozen=True)
class Behind:
    """What keeps the list of questions from being whole."""

    failed: tuple[tuple[Place, str], ...] = ()  # each turn that could not be read, and why
    waiting: int = 0  # turns nobody has tried yet, where that is more than the one whose end starts the finder


def behind(contexts: Iterable[Path]) -> Behind:
    left = [(Place(directory, turn), read(directory).failed.get(turn)) for directory in contexts for turn in unread(directory)]
    untried = sum(failed is None for _, failed in left)
    return Behind(tuple((place, failed["why"]) for place, failed in left if failed), untried if untried > 1 else 0)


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
