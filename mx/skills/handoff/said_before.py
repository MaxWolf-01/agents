"""What the user typed in the contexts before, with the turn records it led to: what a context that goes on from another is brought beside the handoff (`pickup.py`).

The context right before is brought whole.
Of those further back come the user's newest messages alone, FURTHER_BACK characters in all, so that a chain of handoffs brings no more the longer it grows.
"""

import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from base_harness import read_transcript
from earlier import OWN
from left_open import contexts_from, transcript
from questions import CARRIED, CHAT_ID
from session_page import Question, RecordError, ToDo, numbered, read_turn, said, writes
from transcripts import ASKED_BY, JOB_SAYS, PICKUP_LINE, TO_ANSWER

FURTHER_BACK = 20_000  # characters, about 5,000 tokens
SHOWS = f"{Path(__file__).resolve().with_name('pickup.py')} --preview"
# Another session's message as mx types it into a terminal: signed (`mailbox.signed`), and ending in how to answer it.
FROM_A_SESSION = re.compile(rf"\[[^\]\n]+\] .*{re.escape(TO_ANSWER).replace(re.escape('{}'), r'\S+(?: --wake)?')}", re.S)
FROM_A_JOB = re.compile(rf"(?:{JOB_SAYS.pattern}).*`job log \S+` shows its output\.[^\n]*", re.S)

ABOUT = """# What was said before

In the order it came: `<user>` holds what the user typed, whole, and `<record>` a turn record the agent left them, which says how things stood as it was written."""


@dataclass(frozen=True)
class Record:
    """A turn record of a session's page."""

    at: datetime
    path: Path
    text: str
    items: tuple[Question | ToDo, ...] = ()  # what it asks of the user; empty where it does not parse


@dataclass(frozen=True)
class Typed:
    """What the user typed in one context."""

    context: str
    where: str  # its files on this machine, and what is missing of them
    messages: tuple[str, ...]  # as they are printed, oldest first


def said_before(context: str) -> str:
    """What `context` and those before it said, as the text that goes before its handoff; empty where nobody said anything."""
    contexts = contexts_from(context)
    last = next(contexts)
    entries = entries_of(last)
    lines = [(at, typed_block(at, text)) for at, text in typed_in(entries)]
    lines += [(r.at, f'<record file="{r.path.name}" at="{clock(r.at)}">\n{r.text}\n</record>') for r in [*records_in(last, entries), *chats_in(last)] if r.path.name != CARRIED]
    before = further_back(Typed(d.name, where(d), tuple(typed_block(at, text) for at, text in typed_in(entries_of(d)))) for d in contexts)
    if not lines and not before and transcript(last.name):
        return ""
    right_before = f"## The context right before this one, {last.name}\n\n{where(last)}"
    return "\n\n".join([ABOUT, *before, right_before, *(block for _, block in sorted(lines, key=lambda line: line[0]))]) + "\n\n"


def further_back(contexts: Iterator[Typed]) -> list[str]:
    """The newest of what the user typed in these contexts, given the newest first, and where the rest is; oldest first."""
    parts, room = [], FURTHER_BACK
    for typed in contexts:
        head = f"## Further back: what the user typed in {typed.context}\n\n{typed.where}"
        room -= len(head)
        left = len(typed.messages)
        while left and len(typed.messages[left - 1]) <= room:
            left -= 1
            room -= len(typed.messages[left])
            parts.append(typed.messages[left])
        if left:
            head += f"\nLeft out for length: the {left} oldest of its {len(typed.messages)} messages. `{SHOWS} {typed.context}` prints them all."
        parts.append(head)
        if left or room <= 0:
            if older := next(contexts, None):
                parts.append(f"## Older contexts, left out for length\n\nThe newest of them is {older.context}. {older.where}\n"
                             f"Its directory's `previous` names the one before it, and so on. `{SHOWS} {older.context}` prints what was said in it.")
            break
    return parts[::-1]


def where(directory: Path) -> str:
    kept = transcript(directory.name)
    return " ".join(filter(None, [
        f"Its turn records: `{directory / 'turns'}`." if (directory / "turns").is_dir() else "",
        f"Its transcript: `{kept}`." if kept else "Its transcript is not on this machine, so what the user typed in it is missing here."]))


def typed_block(at: datetime, text: str) -> str:
    return f'<user at="{clock(at)}">\n{text}\n</user>'


def clock(at: datetime) -> str:
    return f"{at.astimezone():%Y-%m-%d %H:%M}"


def entries_of(directory: Path) -> list[dict]:
    return read_transcript(there) if (there := transcript(directory.name)) else []


def typed_in(entries: list[dict]) -> list[tuple[datetime, str]]:
    """What the user typed, with when, oldest first: short of the base harness's own commands and of what mx typed into their terminal, which a transcript holds as theirs."""
    theirs = ((at, PICKUP_LINE.sub("", text).strip()) for at, text in said(entries))
    return [(at, text) for at, text in theirs if text and not OWN.match(text) and not typed_by_mx(text)]


def typed_by_mx(text: str) -> bool:
    return bool(FROM_A_SESSION.fullmatch(text) or FROM_A_JOB.fullmatch(text) or text.startswith(f"/mx:handoff {ASKED_BY}"))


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
            for path in (directory / "turns").glob("chat-????????T??????Z.md")]
