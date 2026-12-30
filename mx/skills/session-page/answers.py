"""What became of each design question a trial put on a side: whether the user's answer took none of its options, from this
machine's session-page log, records and transcripts.

An answer that is an option's letter, or opens on one and a punctuation mark, took that option; a model reads every
other one, once, where the caller asks for it."""

import hashlib
import json
import re
import sys
from collections.abc import Collection
from concurrent.futures import Executor, ProcessPoolExecutor
from dataclasses import asdict, dataclass
from datetime import datetime
from multiprocessing import get_context
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1] / "model-runs")]

import reading_store  # noqa: E402
import kept_transcripts  # noqa: E402
import model_call  # noqa: E402
import readings  # noqa: E402
import session_log  # noqa: E402
from session_page import ANSWER_LINE, Question, RecordError, Session, Turn, read_session, said  # noqa: E402

# The study's `label` and its card, word for word, so these shares stand beside its 82 of 259 for December:
# agent/prototypes/which-of-maxs-answers-are-predictable/study.py, in the agent repo.
LABEL = """You label questions that coding-agent sessions put to one person (max), and his answers. Judge from what is written.
kind, from the question alone:
- go: permission for a step already made or fully described: merge, release, deploy, send, delete, spend, close
- scope: whether something gets built or done at all, how far it goes, what comes first
- architecture: how a system is shaped: where data lives, what talks to what, which tool or mechanism
- taste: how something looks, reads, is named or feels to use
- fact: something only he knows or has: his life, accounts, hardware, habits, what happened
undo: true where a wrong choice could be undone with one commit and nobody but him would have noticed.
picked, from his answer: the letter of the option he took (also where he took it with changes or in other words), or "other" where he took none: a counter-question, "I don't understand", a different idea, a mix that is no option.
adds, from his answer, a list of every one that applies, empty for a bare pick: "condition" (changes or limits what he picked), "reason", "new_idea" (a wish or design thought the question did not hold), "complaint" (the question, page or work was bad), "asks" (he asks something back), "fact" (information the session did not have).
Answer with one JSON object: {"kind":…,"undo":…,"picked":…,"adds":[…]}"""
# The study's also took a letter before a space, and so read "a better way" as option (a).
LETTER = re.compile(r"\(?([a-z])(?:\)|(?=$|[,.;:!\-–(]))")


@dataclass(frozen=True)
class Answer:
    session: str
    question: str
    side: str
    picked: str = ""  # an option's letter, or `other`
    why: str = ""  # why nothing says what was picked
    failed: bool = False  # whether the critic it was to have gave none


@dataclass(frozen=True)
class Asked:
    """A question as its session's records and transcript have it."""

    tag: str
    card: str
    letters: list[str]  # its options'
    typed: str  # the user's answer
    replaces: list[str]  # the tags of the questions it was asked again in place of


NOT_READ = "not read yet: no model has read the user's words"
NO_READING = "no reading of the answer from the model"
CODE = reading_store.code(__file__, *(Path(__file__).parent / name for name in ("session_page.py", "kept_transcripts.py")))


def answers(trial: str, read: bool = False) -> list[Answer]:
    """Each question the trial put on a side, once: one asked again in place of one already counted says so. `read` has a
    model read the answers none has read."""
    with ProcessPoolExecutor(6, get_context("fork")) as pool:
        return joined(trial, read, pool)


def joined(trial: str, read: bool = False, pool: Executor | None = None) -> list[Answer]:
    lines = reading_store.lines_of("log of questions tossed for", session_log.LOG, CODE, lambda line: "critic" in line)
    tosses = {(e["session_id"], e["question"]): e for e in lines if side(e, trial)}
    now = {(e["session_id"], e["question"]): e["now"] for e in lines if e.get("critic") == "weighed"}
    sessions = questions_of({id: Path(toss["notes"]).parent.parent for (id, _), toss in tosses.items()}, pool)
    held, unread = readings.kept(), {}

    def answer(key: tuple[str, str]) -> Answer:
        asked = sessions[key[0]].get(key[1])
        picked, why = "", why_none(asked, key, tosses.keys(), now.get(key))
        if asked and not why:
            picked = letter_in(asked)
            if not picked and (one := held.get(name := key_of(asked), NOT_READ)) in (NOT_READ, NO_READING):
                why, unread[name] = one, lambda: picked_by_model(name, asked)
            elif not picked:
                picked = one["picked"]
        return Answer(*key, side(tosses[key], trial), picked, why, tosses[key].get("critic") == "failed")

    found = [answer(key) for key in tosses]
    if read and unread:
        held |= {name: one or NO_READING for name, one in readings.read_now(unread, "answers").items()}
        found = [answer(key) for key in tosses]
    return found


def side(line: dict, trial: str) -> str:
    """The side of the trial a log's line puts its question on; empty for a line on none. The lines of the critic's first days
    name it by what became of the critic."""
    ran = line.get("critic") in ("ran", "failed")
    early = "with" if ran else "without" if line.get("why") == "coin" else ""
    return (line.get("tried") or {}).get(trial, "") or (early if trial == "critic" and not line.get("tried") else "")


def why_none(asked: Asked | None, key: tuple[str, str], tossed: Collection[tuple[str, str]], now: str | None) -> str:
    """Why nothing says what the user's answer to a question took; empty where the answer does."""
    if now == "":
        return "taken out by the session after its critic"
    if asked is None:
        return "no transcript or record of it here"
    if any((key[0], old) in tossed for old in asked.replaces):
        return "asked again in place of one counted"
    return "" if asked.typed else "not answered"


def questions_of(sessions: dict[str, Path], pool: Executor | None) -> dict[str, dict[str, Asked]]:
    """Each session's questions by their tag, none where this machine has not both its records and its transcript."""
    there = kept_transcripts.newest({directory.parent.parent for directory in sessions.values()})
    transcripts = {id: there[at] for id, directory in sessions.items() if (at := (directory.parent.parent, directory.name)) in there}
    keys = {id: json.dumps([str(sessions[id]), str(transcript)]) for id, transcript in transcripts.items()}
    marks = {keys[id]: f"{CODE} {reading_store.stats([sessions[id] / 'session.md', *sorted(sessions[id].glob('turns/*.md')), transcript])}" for id, transcript in transcripts.items()}
    found = reading_store.every("sessions' questions", marks, asked_in, pool)
    return {id: {one["tag"]: Asked(**one) for one in found[keys[id]]} if id in keys else {} for id in sessions}


def asked_in(session: str) -> list[dict]:
    directory, transcript = map(Path, json.loads(session))
    entries = kept_transcripts.cut_down(transcript)
    try:
        read = read_session(directory, transcript, entries=entries)
    except RecordError:
        return []
    words = said(entries)
    return [asdict(Asked(q.tag, card(read, turn, q), [o.letter for o in q.options], typed_to(read, words, turn, q),
                         [old for t in read.turns for old, new in t.superseded.items() if new == q.tag]))
            for turn in reversed(read.turns) for q in turn.questions if isinstance(q, Question)]


def typed_to(session: Session, words: list[tuple[datetime, str]], turn: Turn, question: Question) -> str:
    """The user's answer: the line of theirs that names the question's tag, or what a later record says they answered."""
    lines = [value for at, text in words if turn.written is None or at > turn.written
             for tag, value in ANSWER_LINE.findall(text) if tag == question.tag]
    return lines[0] if lines else next((t.answered[question.tag] for t in session.turns if question.tag in t.answered), "")


def letter_in(asked: Asked) -> str:
    """The option the answer names by its letter; empty where it is in other words."""
    return m[1] if (m := LETTER.match(asked.typed.strip())) and m[1] in asked.letters else ""


def prompt_of(asked: Asked) -> str:
    return f"{asked.card}\n\nHis answer:\n{asked.typed[:4000]}"


def key_of(asked: Asked) -> str:
    return hashlib.sha256(f"{model_call.MODELS['answers']}\0{LABEL}\0{prompt_of(asked)}".encode()).hexdigest()[:16]


def picked_by_model(key: str, asked: Asked) -> dict | None:
    """The letter of the option the answer took, or `other`; None where the model gave no reading of it."""
    try:
        label = model_call.answer(LABEL, prompt_of(asked), site="answers", effort="low", timeout_s=60)
        pick = json.loads(label[label.index("{"):label.rindex("}") + 1]).get("picked")
    except (*model_call.FAILED, ValueError):
        return None
    if pick not in (*asked.letters, "other"):
        return None
    readings.keep(key, model_call.MODELS["answers"], picked=pick)
    return {"picked": pick}


def card(session: Session, turn: Turn, q: Question) -> str:
    lines = [f"Session: {session.title}", f"Asked: {turn.date}", f"Question: {q.headline} {q.detail}".strip()]
    for o in q.options:
        lines += [f"({o.letter}) {o.text}", *(f"    {name}: {text}" for name, text in (("Leads to", o.leads), ("Gives", o.gives), ("Costs", o.costs)) if text)]
    return "\n".join([*lines, *([f"Recap: {q.recap[:3000]}"] if q.recap else [])])
