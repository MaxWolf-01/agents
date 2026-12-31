"""What the user typed in the contexts before, in their own words, with the turn records it led to: what a context that goes
on from another is brought beside the handoff (`pickup.py`).

The context right before is brought whole. Of those further back come the user's newest messages alone, FURTHER_BACK
characters of them in all contexts together, so that a chain of handoffs brings no more the longer it grows.
"""

import re
from bisect import bisect_right
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import accumulate
from pathlib import Path

from base_harness import read_transcript
from earlier import OWN
from left_open import contexts_from, transcript
from questions import CARRIED, CHAT_ID
from session_page import Question, RecordError, ToDo, numbered, prompted, read_turn, said, writes
from transcripts import ASKED_BY, JOB_SAYS

FURTHER_BACK = 20_000  # characters, about 5,000 tokens
# The line a pickup starts on, which the user pastes or the hub types.
PICKUP_LINE = re.compile(r"^Continue from .*\bfirst run\b.*\bpickup\.py\b.*\n?", re.M)
# A message of another session's as mx types it into a terminal (`mailbox.signed`), and what mx's prompt hook then adds
# where the prompt itself holds the message: its mark, with no text over it.
SIGNED = re.compile(r"\s*\[[^\]\n]+\] ")
MARK_ALONE = re.compile(r"(?:\A|\n\n)\[mx-mail:[^\]\s]+\](?=\n\n|\Z)")

ABOUT = """# What was said before

In the order it came: `<user>` holds what the user typed, whole, and `<record>` a turn record the agent left them, which says how things stood as it was written.
"""


@dataclass(frozen=True)
class Record:
    """A turn record of a session's page."""

    at: datetime
    path: Path
    text: str
    items: tuple[Question | ToDo, ...] = ()  # what it asks of the user; empty where it does not parse


def said_before(context: str) -> str:
    """What `context` and those before it said, as the text that goes before its handoff; empty where nobody said anything."""
    contexts = contexts_from(context)
    last = next(contexts)
    entries = entries_of(last)
    lines = [(at, typed_block(at, text)) for at, text in typed_in(entries)]
    lines += [(r.at, f'<record file="{r.path.name}" at="{clock(r.at)}">\n{r.text}\n</record>') for r in [*records_in(last, entries), *chats_in(last)] if r.path.name != CARRIED]
    before = further_back(contexts)
    if not lines and not before:
        return ""
    unheard = "" if transcript(last.name) else "\nIts transcript is not on this machine, so what the user typed in it is missing here."
    right_before = f"## The context right before this one, {last.name}\n\n{where(last)}{unheard}"
    return "\n\n".join([ABOUT.rstrip(), *before, right_before, *(block for _, block in sorted(lines, key=lambda line: line[0]))]) + "\n\n"


def further_back(contexts: Iterator[Path]) -> list[str]:
    """The newest of what the user typed in these contexts, given the newest first, and where the rest is; oldest first."""
    parts, room = [], FURTHER_BACK
    for directory in contexts:
        blocks = [typed_block(at, text) for at, text in reversed(typed_in(entries_of(directory)))]
        head = f"## Further back: what the user typed in {directory.name}\n\n{where(directory)}"
        room -= len(head)
        kept = blocks[:bisect_right([*accumulate(map(len, blocks))], room)]
        room -= sum(map(len, kept))
        if missing := len(blocks) - len(kept):
            head += f"\nLeft out for length: the {missing} oldest of its {len(blocks)} messages. `pickup.py --preview {directory.name}` prints them all."
        parts += [*kept, head]
        if missing or room <= 0:
            if older := next(contexts, None):
                parts.append(f"## Older contexts, left out for length\n\nThe newest of them is {older.name}. {where(older)}\n"
                             f"Its directory's `previous` names the one before it, and so on. `pickup.py --preview {older.name}` prints what was said in it.")
            break
    return parts[::-1]


def where(directory: Path) -> str:
    places = [("Its turn records", directory / "turns"), ("Its transcript", transcript(directory.name))]
    return " ".join(f"{what}: `{path}`." for what, path in places if path and path.exists())


def typed_block(at: datetime, text: str) -> str:
    return f'<user at="{clock(at)}">\n{text}\n</user>'


def clock(at: datetime) -> str:
    return f"{at.astimezone():%Y-%m-%d %H:%M}"


def entries_of(directory: Path) -> list[dict]:
    return read_transcript(there) if (there := transcript(directory.name)) else []


# ---- what the user typed ---------------------------------------------------------


def typed_in(entries: list[dict]) -> list[tuple[datetime, str]]:
    """What the user typed, with when, oldest first: short of the base harness's own commands, the line that picked a handoff
    up, and what mx typed into their terminal, which a transcript holds as theirs."""
    mail = set(mailed(entries))
    theirs = ((at, PICKUP_LINE.sub("", text).strip()) for at, text in said(entries) if not (at in mail and SIGNED.match(text)))
    return [(at, text) for at, text in theirs if text and not OWN.match(text) and not JOB_SAYS.match(text) and ASKED_BY not in text]


def mailed(entries: list[dict]) -> Iterator[datetime]:
    """When each prompt came that holds a message out of the session's mailbox."""
    prompt = None
    for entry in entries:
        if prompted(entry):
            prompt = entry.get("timestamp")
        elif entry.get("type") == "assistant":
            prompt = None
        elif prompt and any(MARK_ALONE.search(text) for text in added(entry)):
            yield datetime.fromisoformat(prompt)


def added(entry: dict) -> list[str]:
    """What the hooks added to a prompt."""
    content = (entry.get("attachment") or {}).get("content")
    return [text for text in (content if isinstance(content, list) else [content]) if isinstance(text, str)]


# ---- the turn records ------------------------------------------------------------


def records_in(directory: Path, entries: Iterable[dict]) -> list[Record]:
    """The numbered records of the session whose directory this is, `entries` its transcript's."""
    wrote = {target.name: when for when, target in sorted(writes(entries), reverse=True) if target.parts[-3:-1] == (directory.name, "turns")}
    return [record_at(path, wrote.get(path.name)) for path in numbered(directory / "turns")]


def record_at(path: Path, wrote: datetime | None) -> Record:
    """The record, from its stamp or the call that `wrote` it, whichever is earlier. The file's time comes last: in an agent repo it is the checkout's."""
    try:
        turn = read_turn(path)
    except (RecordError, UnicodeDecodeError):  # its text can be read all the same
        turn = None
    at = min(filter(None, (turn and turn.written, wrote)), default=None) or datetime.fromtimestamp(path.stat().st_mtime, UTC)
    items = (*turn.questions, *turn.todos) if turn else ()
    return Record(at, path, path.read_text(errors="replace").strip(), tuple(item for item in items if isinstance(item, Question | ToDo)))


def chats_in(directory: Path) -> list[Record]:
    """The replies the session gave in the chat, which its Stop hook recorded."""
    return [Record(datetime.strptime(path.stem, CHAT_ID).replace(tzinfo=UTC), path, path.read_text(errors="replace").strip())
            for path in sorted((directory / "turns").glob("chat-*.md"))]
