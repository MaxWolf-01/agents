"""What became of each design question a trial put on a side: whether the user's answer took none of its options, from this
machine's session-page log, records and transcripts.

An answer that is an option's letter, or opens on one and a punctuation mark, took that option; a model reads every
other one, once."""

import hashlib
import json
import re
import sys
from collections.abc import Collection
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1] / "model-runs")]

import model_call  # noqa: E402
import readings  # noqa: E402
import session_log  # noqa: E402
from session_page import ANSWER_LINE, Question, RecordError, Session, Turn, read_session, read_transcript, said, transcript_of  # noqa: E402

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


def answers(trial: str) -> list[Answer]:
    """Each question the trial put on a side, once: one asked again in place of one already counted says so."""
    lines = session_log.entries()
    tosses = {(e["session_id"], e["question"]): e for e in lines if side(e, trial)}
    now = {(e["session_id"], e["question"]): e["now"] for e in lines if e.get("critic") == "weighed"}
    sessions = {id: session_at(Path(toss["notes"]).parent.parent) for (id, _), toss in tosses.items()}

    def answer(key: tuple[str, str]) -> Answer:
        picked, why = picked_of(sessions[key[0]], key, tosses.keys(), now.get(key))
        return Answer(*key, side(tosses[key], trial), picked, why, tosses[key].get("critic") == "failed")

    with ThreadPoolExecutor(8) as pool:  # each waits on the model
        return list(pool.map(answer, tosses))


def side(line: dict, trial: str) -> str:
    """The side of the trial a log's line puts its question on; empty for a line on none. The lines of the critic's first days
    name it by what became of the critic."""
    ran = line.get("critic") in ("ran", "failed")
    early = "with" if ran else "without" if line.get("why") == "coin" else ""
    return (line.get("tried") or {}).get(trial, "") or (early if trial == "critic" and not line.get("tried") else "")


def picked_of(session: Session | None, key: tuple[str, str], tossed: Collection[tuple[str, str]], now: str | None) -> tuple[str, str]:
    """What the user's answer to a question took, or why nothing says so."""
    if now == "":
        return "", "taken out by the session after its critic"
    asked = next(((t, q) for t in session.turns for q in t.questions if q.tag == key[1]), None) if session else None
    if asked is None:
        return "", "no transcript or record of it here"
    if any(new == key[1] and (key[0], old) in tossed for t in session.turns for old, new in t.superseded.items()):
        return "", "asked again in place of one counted"
    if not (typed := typed_to(session, *asked)):
        return "", "not answered"
    pick = picked(session, *asked, typed)
    return pick, "" if pick else "no reading of the answer from the model"


def session_at(directory: Path) -> Session | None:
    """The session, where this machine still has its records and its transcript."""
    if (transcript := transcript_of(directory.parent.parent, directory.name)) is None:
        return None
    try:
        return read_session(directory, transcript)
    except RecordError:
        return None


def typed_to(session: Session, turn: Turn, question: Question) -> str:
    """The user's answer: the line of theirs that names the question's tag, or what a later record says they answered."""
    transcript = transcript_of(session.directory.parent.parent, session.id)
    lines = [value for at, text in said(read_transcript(transcript)) if turn.written is None or at > turn.written
             for tag, value in ANSWER_LINE.findall(text) if tag == question.tag]
    return lines[0] if lines else next((t.answered[question.tag] for t in session.turns if question.tag in t.answered), "")


def picked(session: Session, turn: Turn, question: Question, typed: str) -> str:
    """The letter of the option the answer took, or `other`; empty where the model gave no reading of it."""
    letters = [o.letter for o in question.options]
    if (m := LETTER.match(typed.strip())) and m[1] in letters:
        return m[1]
    prompt = f"{card(session, turn, question)}\n\nHis answer:\n{typed[:4000]}"
    key = hashlib.sha256(f"{model_call.MODELS['answers']}\0{LABEL}\0{prompt}".encode()).hexdigest()[:16]
    if kept := readings.kept().get(key):
        return kept["picked"]
    try:
        label = model_call.answer(LABEL, prompt, site="answers", effort="low", timeout_s=60)
        pick = json.loads(label[label.index("{"):label.rindex("}") + 1]).get("picked")
    except (*model_call.FAILED, ValueError):
        return ""
    if pick not in (*letters, "other"):
        return ""
    readings.keep(key, model_call.MODELS["answers"], picked=pick)
    return pick


def card(session: Session, turn: Turn, q: Question) -> str:
    lines = [f"Session: {session.title}", f"Asked: {turn.date}", f"Question: {q.headline} {q.detail}".strip()]
    for o in q.options:
        lines += [f"({o.letter}) {o.text}", *(f"    {name}: {text}" for name, text in (("Leads to", o.leads), ("Gives", o.gives), ("Costs", o.costs)) if text)]
    return "\n".join([*lines, *([f"Recap: {q.recap[:3000]}"] if q.recap else [])])
