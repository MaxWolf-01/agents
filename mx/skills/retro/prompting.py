"""How max prompts, as a retro reads it: the two charts at the top of its page, by week; the conversations its
prompting stage reads; and what a prompting finding has to hold before it reaches him.

Every function here goes from values to values. `retro_collect.py` hands over the sessions, and `report_page.py` draws
what `charts` returns.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable, Sequence
from datetime import date, datetime, time, timedelta

import report_page
from report_page import CHARTS  # noqa: F401  in the run directory, and beside the report once a run is committed

BATCHES = "prompting/batches.json"
PATTERNS = "prompting/patterns.md"
REPLAYED = "prompting/replayed.json"
CHARTED = timedelta(weeks=12)
READ = timedelta(days=30)  # how far back the prompting stage reads
MOST = 4  # prompting findings in a report
CLIP = 600  # characters of a message the page shows
CHANGED = "changed"  # the verdict of a replay in which the other wording did better

OFF = re.compile(r"\bwait[ ,]*what\b|\bwdym\b|\bwhat do you mean\b|\btl;?d?f?r\b", re.I)
# What stands in a transcript as typed by him and is not: a slash command, and the line `job` types when a job ends.
NOT_WORDS = re.compile(r"\s*(/|Job \S+ (ended|is still running)\b)")
UNANSWERED = re.compile(r"\s*(withdrawn|not ruled)\b")  # what a record holds of a question he gave no answer to
# The line a handoff gives him to paste into a fresh session.
PICKUP = re.compile(r"^Continue from .*\bfirst run\b.*\bpickup\.py\b.*\n?", re.M)
LETTER = re.compile(r"\(?([a-z])(?:\)|(?=$|[,.;:!\-–(]| (?:but|and)\b))", re.I)
KINDS = tuple(report_page.TOOK)  # what he did with a question's options

Talk = Sequence[Sequence[str]]
"""A session's conversation: when, in UTC, who, `MAX…` or `A`, and the text."""


# ── the charts ───────────────────────────────────────────────────────────────


def took(typed: str, recorded: str, letters: Iterable[str]) -> str:
    """Which of KINDS an answer is, from the line he typed and from what the session's record says he answered, which
    names the option where his own words do not. Either may be empty. A question that lost him took none, whatever the
    agent then settled."""
    for words in (typed, "" if OFF.match(typed.strip()) else recorded):
        if (m := LETTER.match(words.strip())) and m[1].lower() in letters:
            return KINDS[0] if (typed or recorded).strip(" ().") == m[1] else KINDS[1]
    return KINDS[2]


def charts(talks: Iterable[tuple[str, Talk]], answers: Iterable[tuple[str, dict]], until: datetime) -> dict:
    """What the page draws, of each session's talk and of its answered questions, by the session's id: the weeks to
    `until`, oldest first, each with how many messages he wrote, those in which something was off for him, and his
    answers by KINDS."""
    first = charted_from(until).date()
    weeks: dict[str, dict] = {}

    def week(at: str) -> dict | None:
        day = date.fromisoformat(at[:10])
        if not first <= day <= until.date():
            return None
        return weeks.setdefault(monday(day).isoformat(), {"said": 0, "off": [], "answers": {kind: [] for kind in KINDS}})

    for sid, talk in talks:
        for at, who, text in talk:
            if who.startswith("MAX") and (words := own(text)) and (held := week(at)):
                held["said"] += 1
                if OFF.search(words):
                    held["off"].append({"at": at, "session": sid[:8], "text": clip(words)})
    for sid, a in answers:
        if held := week(a["at"]):
            held["answers"][a["took"]].append({"at": a["at"], "session": sid[:8], "question": a["question"], "text": clip(a["text"])})
    for held in weeks.values():
        for listed in (held["off"], *held["answers"].values()):
            listed.sort(key=lambda one: one["at"])
    return {"weeks": [{"week": w, **held} for w, held in sorted(weeks.items())]}


def own(text: str) -> str:
    """The part of a message that is his own words."""
    return "" if NOT_WORDS.match(text) else PICKUP.sub("", text).strip()


def charted_from(until: datetime) -> datetime:
    """When the oldest week the charts cover starts."""
    return datetime.combine(monday((until - CHARTED).date()), time(), until.tzinfo)


def monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


def clip(text: str) -> str:
    return text if len(text) <= CLIP else f"{text[:CLIP].rstrip()} […]"


# ── what the stage reads ─────────────────────────────────────────────────────


def conversation(sid: str, project: str, talk: Talk, since: datetime) -> str:
    """A session's conversation from `since` on, under a heading per day; empty where he wrote nothing in it."""
    kept = [one for one in talk if datetime.fromisoformat(one[0]) >= since]
    if not any(who.startswith("MAX") and own(text) for _, who, text in kept):
        return ""
    lines, day = [f"# session {sid}", f"project: {project}"], ""
    for at, who, text in kept:
        if at[:10] != day:
            day = at[:10]
            lines.append(f"\n## {day}\n")
        if who.startswith("MAX") and text:
            who, text = (who, words) if (words := own(text)) else ("NOT HIS WORDS", text)
        lines.append(f"[{at[11:16]}] {who}{f': {text}' if text else ''}")
    return "\n".join(lines) + "\n"


# ── what a prompting finding has to hold ─────────────────────────────────────

EVIDENCE = re.compile(r'^\s*- "(.+)" \(([0-9a-f]{8}), (\d{4}-\d\d-\d\d)\)\s*$', re.M)
HIS = re.compile(r"^\[\d\d:\d\d\] MAX[^:\n]*: (.*?)(?=^\[\d\d:\d\d\] |\Z)", re.M | re.S)
QUOTED = re.compile(r'"([^"\n]+)"|“([^”\n]+)”|^> ?(.+)$', re.M)


def findings(report: str) -> list[report_page.Entry]:
    return [e for e in report_page.load(report)[4] if report_page.of_prompting(e)]


def problems(read: Callable[[str], str | None], where: str) -> list[str]:
    """What keeps the prompting findings of the file `where` names from max: more of them than MOST; a quote that is
    not in a message of his of the session and the day it names; words quoted above the evidence that the evidence lacks; and
    advice that rests on no replay which changed something, and does not say it is a reading."""
    held = findings(read(where) or "")
    files = [path for batch in json.loads(read(BATCHES) or "[]") for path in batch["digests"]]
    replayed = json.loads(read(REPLAYED) or "{}")
    wrong = [f"{len(held)} prompting findings, and a report holds {MOST} at most"] if len(held) > MOST else []
    for e in held:
        top, *record = report_page.RECORD.split(e.body, maxsplit=1)
        evidence = EVIDENCE.findall(record[0]) if record else []
        if len(evidence) < 2:
            wrong.append(f'{e.id} has fewer than two evidence lines of the form - "<quote>" (<session>, <date>)')
        for quote, sid, day in evidence:
            text = next((read(f) or "" for f in files if f.rpartition("/")[2].startswith(sid)), "")
            if not any(flat(quote) in flat(his) for his in HIS.findall(on_day(text, day))):
                wrong.append(f'{e.id} quotes "{quote}", which no message of his in session {sid} holds on {day}')
        said = [flat(quote) for quote, _, _ in evidence]
        for words in (flat("".join(m)) for m in QUOTED.findall(f"{e.title}\n{top}")):
            if not any(words.strip('"“”') in quote for quote in said):
                wrong.append(f'{e.id} quotes "{words}" above its evidence, which holds no such words')
        replay = report_page.plain(e.fields.get("Replay", ""))
        if m := re.match(r"R\d+\b", replay):
            if (verdict := replayed.get(m[0], {}).get("verdict", "no result")) != CHANGED:
                wrong.append(f"{e.id} rests on {m[0]}, whose verdict is: {verdict}")
        elif not re.match(r"a reading\b", replay):
            wrong.append(f"{e.id}'s Replay names neither a replay nor `a reading`")
    return wrong


def on_day(conversation: str, day: str) -> str:
    return next((part for part in re.split(r"^## (?=\d{4}-\d\d-\d\d$)", conversation, flags=re.M) if part.startswith(day)), "")


def flat(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()
