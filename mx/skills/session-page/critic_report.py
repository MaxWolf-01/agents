#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# dependencies = ["tyro", "pyyaml", "markdown-it-py[linkify]"]
# ///
"""Does the critic help? The share of the user's answers that take none of a question's options, for the design questions
the coin gave a critic and for those it did not, from this machine's session-page log, records and transcripts.

A question counts on the side the coin put it, a critic that failed included, and once: one that replaces a question
already counted does not. An answer that is an option's letter,
or opens on one and a punctuation mark, took that option; a model reads every other one.

JSON schema (--json):

    {"with": {"answered": int, "none_taken": int, "share": float|null}, "without": {same},
     "difference": float|null, "interval": [float, float]|null,
     "critic_failed": int, "withdrawn": int, "asked_again": int, "unanswered": int, "unread": int,
     "questions": [{"session": str, "question": str, "critic": bool, "typed": str, "picked": str}]}

`difference` is with minus without, `interval` its 95% interval. `withdrawn` questions left the notes after their critic,
`unanswered` ones have no answer yet, `unread` ones have no transcript or record here, or no reading from the model.

Examples:

    critic-report
    critic-report --since 2027-01-01
    critic-report --json | jq '.questions[] | select(.critic and .picked == "other") | .typed'
"""

import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path
from typing import Annotated

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1] / "model-runs")]

import critic  # noqa: E402
import model_call  # noqa: E402
import session_log  # noqa: E402
import trial  # noqa: E402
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
    critic: bool  # whether the coin gave it one
    typed: str
    picked: str  # an option's letter, or `other`


def main() -> None:
    import tyro

    def command(
        since: Annotated[date | None, tyro.conf.arg(metavar="YYYY-MM-DD")] = None,
        json: Annotated[bool, tyro.conf.FlagCreatePairsOff] = False,
    ) -> tuple[date | None, bool]:
        """
        Args:
            since: Count the questions whose coin was tossed on or after this day, in UTC, as after a change to what the critic does.
            json: Print the counts and every answer read as one JSON object.
        """
        return since, json

    since, as_json = tyro.cli(command, description=__doc__)
    report = compared(since)
    print(json.dumps(report, ensure_ascii=False, indent=1) if as_json else told(report))


def compared(since: date | None = None) -> dict:
    """The report on the questions tossed since a day, as the JSON schema has it."""
    lines = session_log.entries()
    tosses = {(e["session_id"], e["question"]): e for e in lines if side(e)}
    now = {(e["session_id"], e["question"]): e["now"] for e in lines if e.get("critic") == "weighed"}
    left = dict.fromkeys(("withdrawn", "asked_again", "unanswered", "unread"), 0)
    answers: list[tuple[dict, Session, Turn, Question, str]] = []
    sessions: dict[str, Session | None] = {}
    of_then = {key: toss for key, toss in tosses.items() if since is None or toss["ts"] >= since.isoformat()}
    for key, toss in of_then.items():
        if now.get(key) == "":
            left["withdrawn"] += 1
            continue
        directory = Path(toss["notes"]).parent.parent
        if key[0] not in sessions:
            sessions[key[0]] = session_at(directory)
        session = sessions[key[0]]
        asked = next(((t, q) for t in session.turns for q in t.questions if q.tag == key[1]), None) if session else None
        if asked is None:
            left["unread"] += 1
        elif any(new == key[1] and (key[0], old) in tosses for t in session.turns for old, new in t.superseded.items()):
            left["asked_again"] += 1
        elif typed := typed_to(session, *asked):
            answers.append((toss, session, *asked, typed))
        else:
            left["unanswered"] += 1
    with ThreadPoolExecutor(8) as pool:
        picks = list(pool.map(lambda a: picked(*a[1:]), answers))
    read = [Answer(toss["session_id"], toss["question"], side(toss) == critic.WITH, typed, pick)
            for (toss, _, _, _, typed), pick in zip(answers, picks, strict=True) if pick]
    left["unread"] += len(answers) - len(read)
    had, had_none = none_taken(read)
    difference, interval = trial.apart(had, had_none)
    return {"with": counted(had), "without": counted(had_none),
            "difference": difference, "interval": interval,
            "critic_failed": sum(toss["critic"] == "failed" for toss in of_then.values()), **left, "questions": [asdict(a) for a in read]}


def side(line: dict) -> str:
    """The side the coin put a question on; empty for a line on none. The lines of the trial's first days name it by what became of the critic."""
    ran = line.get("critic") in ("ran", "failed")
    return trial.side_of(line, critic.TRIAL) or (critic.WITH if ran else critic.WITHOUT if line.get("why") == "coin" else "")


def none_taken(read: list[Answer]) -> tuple[list[bool], list[bool]]:
    """Of each answer whether it took none of the options, to the questions that had a critic and to those that had none."""
    return [a.picked == "other" for a in read if a.critic], [a.picked == "other" for a in read if not a.critic]


def counted(answers: list[bool]) -> dict:
    return {"answered": len(answers), "none_taken": sum(answers), "share": sum(answers) / len(answers) if answers else None}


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
    try:
        label = model_call.answer(LABEL, f"{card(session, turn, question)}\n\nHis answer:\n{typed[:4000]}", site="critic-report", effort="low", timeout_s=60)
        pick = json.loads(label[label.index("{"):label.rindex("}") + 1]).get("picked")
    except (*model_call.FAILED, ValueError):
        return ""
    return pick if pick in (*letters, "other") else ""


def card(session: Session, turn: Turn, q: Question) -> str:
    lines = [f"Session: {session.title}", f"Asked: {turn.date}", f"Question: {q.headline} {q.detail}".strip()]
    for o in q.options:
        lines += [f"({o.letter}) {o.text}", *(f"    {name}: {text}" for name, text in (("Leads to", o.leads), ("Gives", o.gives), ("Costs", o.costs)) if text)]
    return "\n".join([*lines, *([f"Recap: {q.recap[:3000]}"] if q.recap else [])])


def told(report: dict) -> str:
    def row(name: str, side: dict) -> str:
        share = "-" if side["share"] is None else f"{side['share']:.0%}"
        return f"{name:16}{side['answered']:>9}{side['none_taken']:>12}{share:>7}"

    lines = [f"{'':16}{'answered':>9}{'none taken':>12}{'share':>7}", row("with a critic", report["with"]), row("without", report["without"])]
    if difference := trial.told(*none_taken([Answer(**answer) for answer in report["questions"]]), points=True):
        lines.append(f"\ndifference {difference}")
    return "\n".join([*lines, f"\nnot counted: {report['withdrawn']} withdrawn after the critic, {report['asked_again']} asked again, {report['unanswered']} unanswered, "
                              f"{report['unread']} unread · the critic failed on {report['critic_failed']}"])


if __name__ == "__main__":
    main()
