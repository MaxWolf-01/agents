#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml", "markdown-it-py[linkify]"]
# ///
"""Find the questions the user asked to understand something, and what answered each: `find_questions.py <session
directory> <transcript>`, which the Stop hook starts as a turn ends and nothing waits for.

A model reads each turn nobody has read yet (FINDER.md), the oldest first, in the session's own context and in those it
goes on from, and the page is rendered again where that changed what it shows. What was found is `questions.py`'s.

A turn whose reading fails stays unread, so the next run reads it first, and what came after it waits, since a later turn
may hold its answer. After TRIES failures it holds up nothing any more and is read last. One run works on a context at a
time, whoever started it. What each call cost is `model-runs report --site questions`.

MX_QUESTION_FINDER=off turns it off.
"""

import contextlib
import fcntl
import json
import os
import re
import sys
import textwrap
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[2] / "adapters")]

import model_call  # noqa: E402
import session_log  # noqa: E402
from base_harness import transcript_of  # noqa: E402
from live_hook import locked  # noqa: E402
from questions import QUESTIONS_FOUND, Asked, Found, behind, dumped, questions_of, read, unread, with_failure, with_turn  # noqa: E402
from session_page import (  # noqa: E402
    FRONTMATTER, Chat, RecordError, Turn, block_id, contexts_of, in_order, read_session, write_page, write_whole,
)
from transcripts import JOB_SAYS  # noqa: E402

SITE = "questions"
FINDER = Path(__file__).with_name("FINDER.md")
CALL_S = 120
TRIES = 3
OFF = "MX_QUESTION_FINDER"
LOCK = "questions.lock"  # the finder's own: a render takes the directory's (`live_hook.locked`) and must not wait on a model


def main() -> None:
    if os.environ.get(OFF) == "off":
        return
    began = datetime.now(UTC)  # a turn that ends later is the run's that its own end starts
    directory, transcript = Path(sys.argv[1]), Path(sys.argv[2])
    contexts = contexts_of(directory)
    was = questions_of(contexts), behind(contexts)
    for n, context in enumerate(contexts, 1):
        with one_at_a_time(context):
            catch_up(context, transcript if context == directory else None, contexts[:n], began)
    if (questions_of(contexts), behind(contexts)) != was:
        with locked(directory):
            try:
                write_page(read_session(directory, transcript), datetime.now())
            except RecordError as e:  # a record being written: the turn that writes it renders the page
                session_log.log(directory.name, questions="page left as it was", why=str(e))


@contextlib.contextmanager
def one_at_a_time(context: Path) -> Iterator[None]:
    with (context / LOCK).open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def catch_up(context: Path, transcript: Path | None, contexts: list[Path], began: datetime) -> None:
    """Read the context's unread turns. `contexts` are those whose open questions a turn may answer, its own last."""
    if not (left := set(unread(context))):
        return
    found = read(context)
    try:
        if (transcript := transcript or transcript_of(context.parent.parent, context.name)) is None:
            raise FileNotFoundError("the session's transcript is not on this host")
        session = read_session(context, transcript)
    except (RecordError, OSError) as e:
        for turn in left:
            found = with_failure(found, turn, str(e)[:300])
        write_whole(context / QUESTIONS_FOUND, dumped(found))
        return session_log.log(context.name, questions="no turn read", why=str(e)[:300])
    turns = [t for t in in_order(list(session.turns), list(session.chats)) if block_id(t) in left and (t.written is None or t.written <= began)]
    tried = lambda t: found.failed.get(block_id(t), {}).get("times", 0) >= TRIES
    for turn in sorted(turns, key=tried):
        try:
            entry = look_through(turn, [q for q in questions_of(contexts) if not q.answer])
        except (*model_call.FAILED, ValueError) as e:
            found = with_failure(found, block_id(turn), str(e)[:300])
            session_log.log(context.name, questions="turn not read", turn=block_id(turn), why=str(e)[:300])
        else:
            found = with_turn(found, block_id(turn), entry)
        write_whole(context / QUESTIONS_FOUND, dumped(found))
        if block_id(turn) in found.failed and not tried(turn):
            break


def look_through(turn: Turn | Chat, waiting: list[Asked]) -> dict:
    """The turn's entry in the file. Raises ValueError where the model answered with something else twice, and what `model_call.answer` raises."""
    entry = {"at": turn.written.isoformat() if turn.written else turn.date, "asked": [], "answered": []}
    said = [m for m in turn.messages if not JOB_SAYS.match(m)]
    if not said and not waiting:
        return entry
    lines = lines_of(turn)
    prompt = prompt_of(said, lines, waiting)
    for because in ("first", "retry"):
        answer = model_call.answer(FINDER.read_text(), prompt, site=SITE, effort="low", timeout_s=CALL_S, because=because)
        try:
            return entry | entry_of(answer, lines, waiting)
        except ValueError as e:
            wrong = e
    raise wrong


def lines_of(turn: Turn | Chat) -> list[str]:
    """What the agent wrote in the turn: its record, then the notes the record was written from."""
    notes = turn.notes if isinstance(turn, Turn) else ""
    return FRONTMATTER.sub("", turn.path.read_text(), count=1).splitlines() + (["", "(the agent's notes)", *notes.splitlines()] if notes else [])


def prompt_of(said: list[str], lines: list[str], waiting: list[Asked]) -> str:
    return "\n\n".join([
        "<open>\n" + "\n".join(f"{n}. {q.title}" for n, q in enumerate(waiting, 1)) + "\n</open>",
        "<said>\n" + "\n\n".join(said) + "\n</said>",
        "<came>\n" + "\n".join(f"{n}: {line}" for n, line in enumerate(lines, 1)) + "\n</came>",
    ])


def entry_of(answer: str, lines: list[str], waiting: list[Asked]) -> dict:
    """What the model's answer says of the turn. Raises ValueError where it is not in the shape FINDER.md asks for."""
    if not (written := re.search(r"\{.*\}", answer, re.S)):
        raise ValueError(f"the model answered with no JSON object: {answer[:100]!r}")
    given = json.loads(written[0])
    try:
        asked = [{"title": worded(q["title"]), "words": worded(q["words"]), "answer": cut(lines, q.get("answer") or [])} for q in given["asked"]]
        answered = [{"question": waiting[a["open"] - 1].id, "answer": text} for a in given.get("answered") or []
                    if 0 < a["open"] <= len(waiting) and (text := cut(lines, a.get("answer") or []))]
    except (KeyError, TypeError, AttributeError, IndexError) as e:
        raise ValueError(f"the model's answer is not in the shape asked for: {e!r}") from None
    return {"asked": asked, "answered": answered}


def worded(text: object) -> str:
    if not isinstance(text, str) or not text.strip():
        raise ValueError(f"the model gave {text!r} where words belong")
    return text.strip()


def cut(lines: list[str], ranges: list[list[int]]) -> str:
    """The lines in the ranges as markdown, in the record's order, those that touch as one passage. An item's `[Q7]` loses its brackets, which only a record reads."""
    wanted = sorted({n for r in ranges for n in range(max(r[0], 1), min(r[-1], len(lines)) + 1)})
    passages: list[list[int]] = []
    for n in wanted:
        if passages and n == passages[-1][-1] + 1:
            passages[-1].append(n)
        else:
            passages.append([n])
    text = "\n\n".join(textwrap.dedent("\n".join(lines[n - 1] for n in passage)) for passage in passages)
    return re.sub(r"^(\s*- )\[([QA]\d+)\]", r"\1\2", text, flags=re.M).strip()


if __name__ == "__main__":
    main()
