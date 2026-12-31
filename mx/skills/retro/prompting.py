"""How the user prompts, as a retro reads it: their messages of the month, each with what stood around it, which
`read_messages.py` has models sort; the part of the page drawn from what they said, and the same as the later stages read it;
the conversations the prompting stage reads; and what a prompting finding has to hold before it reaches them.

Every function here goes from values to values. `retro_collect.py` hands over the sessions, and `report_page.py` draws
what `month` returns.
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import date, datetime, timedelta
from pathlib import Path
from statistics import median

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "adapters"))
import report_page  # noqa: E402
from transcripts import PICKUP_LINE  # noqa: E402
from report_page import CHARTS  # noqa: E402, F401  in the run directory, and beside the report once a run is committed

BATCHES = "prompting/batches.json"
PATTERNS = "prompting/patterns.md"
REPLAYED = "prompting/replayed.json"
MESSAGES = "prompting/messages.jsonl"  # what `messages` returns of every session, a line each
ANSWERS = "prompting/answers.json"  # their answers to the session page's questions
READINGS = "prompting/readings.jsonl"  # what the models said, kept as it came (`read_messages.py`)
HANDED_ON = "prompting/evidence.md"  # the month as every stage after the reading has it
READ = timedelta(days=30)  # how far back a run reads their messages
FEWEST_MESSAGES = 20  # a week with fewer has no bar: one message would move it by more than five points
FEWEST_ANSWERS = 5
MOST = 4  # prompting findings in a report
CLIP = 600  # characters of a message the page shows
CASES = 3  # messages the later stages get of a line or a chart
CHANGED = "changed"  # the verdict of a replay in which the other wording did better

OFF = re.compile(r"\bwait[ ,]*what\b|\bwdym\b|\bwhat do you mean\b|\btl;?d?f?r\b", re.I)
# What stands in a transcript as typed by them and is not: a slash command, and the line `job` types when a job ends.
NOT_WORDS = re.compile(r"\s*(/|Job \S+ (ended|is still running|lost its runner)\b)")
UNANSWERED = re.compile(r"\s*(withdrawn|not ruled)\b")  # what a record holds of a question they gave no answer to
LETTER = re.compile(r"\(?([a-z])(?:\)|(?=$|[,.;:!\-–(]| (?:but|and)\b))", re.I)
KINDS = ("as it stood", "added to", "none")  # what they did with a question's options
SWEARING = re.compile(r"\b(fuck\w*|shit\w*|bullshit|damn|crap|wtf|stupid\w*|idiot\w*|trash|braindead|bruh|jesus|goddamn|ass|piss\w*)\b", re.I)

# What a reader says of a message; `read_messages.py` tells it what each word means.
DOES = ("asks", "answers", "supplies", "idea", "starts", "corrects", "go", "taste", "clarify")
LEVELS = ("detail", "design", "intent", "none")
MOODS = ("pleased", "neutral", "annoyed", "angry")
STEERS = ("better", "same", "worse", "unclear", "none")
GUESSED = ("no", "part", "same")
SORTED = {"annoyed": lambda m: m["mood"] in ("annoyed", "angry"), "supplies": lambda m: "supplies" in m["does"], "again": lambda m: m["again"]}
"""The messages a reader sorts once more into groups of its own finding, by what they share."""

Talk = Sequence[Sequence[str]]
"""A session's conversation: when, in UTC, who, `USER…` or `A`, and the text."""


# ── the user's messages ──────────────────────────────────────────────────────


def took(typed: str, recorded: str, letters: Iterable[str]) -> str:
    """Which of KINDS an answer is, from the line they typed and from what the session's record says they answered, which
    names the option where their own words do not. Either may be empty. A question that lost them took none, whatever the
    agent then settled."""
    for words in (typed, "" if OFF.match(typed.strip()) else recorded):
        if (m := LETTER.match(words.strip())) and m[1].lower() in letters:
            return KINDS[0] if (typed or recorded).strip(" ().") == m[1] else KINDS[1]
    return KINDS[2]


def own(text: str) -> str:
    """The part of a message that is their own words."""
    return "" if NOT_WORDS.match(text) else PICKUP_LINE.sub("", text).strip()


def monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


def clip(text: str) -> str:
    return text if len(text) <= CLIP else f"{text[:CLIP].rstrip()} […]"


def messages(sid: str, talk: Talk, since: datetime) -> list[dict]:
    """Their messages of a session from `since` on, each with the end of what the agent wrote before it and the four turns
    that followed."""
    def told(who: str, text: str) -> str:
        return f"{'USER' if who.startswith('USER') else 'AGENT'}: {text[:300]}"

    return [{"at": at, "session": sid, "text": words, "before": next((t for _, w, t in reversed(talk[:i]) if w == "A"), "")[-700:],
             "after": "\n".join(told(w, t) for _, w, t in talk[i + 1:i + 5] if t)}
            for i, (at, who, text) in enumerate(talk)
            if who.startswith("USER") and (words := own(text)) and datetime.fromisoformat(at) >= since]


# ── the part of the page ─────────────────────────────────────────────────────


def month(read: Sequence[dict], answers: Iterable[dict], again: Mapping[int, dict], guesses: Mapping[int, dict],
          groups: Mapping[str, dict], unread: int = 0) -> dict:
    """What the page draws. `read` is their messages, each with what the small model said of it; `again` what the
    stronger one said and `guesses` an agent's guess at the message and how near it came, by the message's place in
    `read`; `groups` the grouping of each of SORTED, by the places in its own list."""
    weeks: dict[str, list[dict]] = {}
    for m in read:
        weeks.setdefault(week_of(m), []).append(m)
    per_week = {w: len(held) for w, held in sorted(weeks.items())}
    weeks = {w: held for w, held in sorted(weeks.items()) if len(held) >= FEWEST_MESSAGES}
    asked: dict[str, list[dict]] = {}
    for a in answers:
        asked.setdefault(week_of(a), []).append(a)

    def share(key: str, test: Callable[[dict], object], of: Mapping[str, list[dict]] = weeks, fewest: int = 1) -> dict:
        bars = [(held, [m for m in held if test(m)]) if len(held := of.get(w, [])) >= fewest else None for w in weeks]
        return {"key": key, "bars": [bar and {"value": round(100 * len(bar[1]) / len(bar[0]), 1), "of": len(bar[0]),
                                             "opens": [quote(m) for m in sorted(bar[1], key=lambda m: m["at"])]} for bar in bars]}

    def typical(held: list[dict]) -> dict:
        middle = median(length(m) for m in held)
        return {"value": middle, "of": len(held), "opens": [quote(m) for m in sorted(held, key=lambda m: abs(length(m) - middle))[:5]]}

    def lines(field: str, keys: Iterable[str], of: Mapping[int, dict]) -> list[dict]:
        out = []
        for key in keys:
            held = [i for i, said in of.items() if key in (said[field] if isinstance(said[field], list) else [said[field]])]
            # those both readers sorted alike first, then those short enough to read, then the newest
            best = sorted(held, key=lambda i: (again.get(i, {}).get(field) == read[i].get(field), 30 <= len(read[i]["text"]) <= 200, read[i]["at"]), reverse=True)
            cases = [quote(read[i]) | ({"guess": guesses[i]["guess"]} if field == "hit" else {}) for i in best[:CASES]]
            out.append({"key": key, "n": len(held), "weeks": Counter(week_of(read[i]) for i in held), "example": cases[0] if cases else None, "cases": cases})
        return out

    said = dict(enumerate(read))
    return {
        "from": min((m["at"] for m in read), default="")[:10], "to": max((m["at"] for m in read), default="")[:10],
        "messages": len(read), "unread": unread, "weeks": list(weeks), "per_week": per_week,
        "small": [share("annoyed", SORTED["annoyed"]), share("swearing", lambda m: SWEARING.search(m["text"])),
                  share("pleased", lambda m: m["mood"] == "pleased"), {"key": "words", "bars": [typical(held) for held in weeks.values()]},
                  share("off", lambda m: OFF.search(m["text"])), share("none", lambda a: a["took"] == KINDS[2], asked, FEWEST_ANSWERS)],
        "does": sorted(lines("does", DOES, said), key=lambda line: -line["n"]), "steer": lines("steer", STEERS[:-1], said),
        "level": lines("level", LEVELS[:-1], said), "guessed": lines("hit", GUESSED, guesses),
        "marked": {key: marked(test, read, again) for key, test in SORTED.items()},
        "groups": {key: grouped([m for m in read if test(m)], groups[key]) for key, test in SORTED.items() if key in groups},
        "agree": agreement([(read[i], other) for i, other in again.items()])}


def week_of(m: dict) -> str:
    return monday(date.fromisoformat(m["at"][:10])).isoformat()


def marked(test: Callable[[dict], object], read: Sequence[dict], again: Mapping[int, dict]) -> dict:
    """How many messages `test` holds of, by week, and of those sorted twice, of how many by both readers and by one alone:
    of a mark few messages bear, two readers agree nearly always, whatever they say of the few."""
    twice = [bool(test(read[i])) + bool(test(other)) for i, other in again.items()]
    held = [m for m in read if test(m)]
    return {"n": len(held), "weeks": Counter(map(week_of, held)), "both": twice.count(2), "one": twice.count(1)}


def grouped(held: Sequence[dict], sort: dict) -> list[dict]:
    """The groups a reader found among `held`, most messages first, each with its clearest case and its newest. What it
    held for no case is in none of them."""
    def newest(g: dict) -> list[int]:
        return sorted(g["ids"], key=lambda i: held[i]["at"], reverse=True)

    return [{"name": g["name"], "n": len(g["ids"]), "weeks": Counter(week_of(held[i]) for i in g["ids"]), "example": quote(held[g["best"]]),
             "fetchable": bool(g.get("fetchable")), "cases": [quote(held[i]) for i in dict.fromkeys([g["best"], *newest(g)])][:5]}
            for g in sorted(sort["groups"], key=lambda g: -len(g["ids"]))]


def agreement(pairs: Sequence[tuple[dict, dict]]) -> dict:
    """How often two readers said the same of a message, in percent; of what it does, where they share one thing."""
    def same(field: str) -> int:
        return round(100 * sum(bool(set(a[field]) & set(b[field])) if field == "does" else a[field] == b[field] for a, b in pairs) / len(pairs))

    return {"of": len(pairs), **{field: same(field) for field in ("mood", "does", "steer", "level")}} if pairs else {}


def quote(m: dict) -> dict:
    return {"at": m["at"], "session": m["session"][:8], "text": clip(m["text"]), **{k: m[k] for k in ("question", "typed") if k in m}}


def length(m: dict) -> int:
    return len(m["text"].split())


def evidence(drawn: dict) -> str:
    """The month as the stages after the reading have it: every reading with its numbers by week, how far two readers
    agreed on it, and cases."""
    if not drawn["messages"]:
        return "# The user wrote no message in the month\n"
    weeks, agree = drawn["per_week"], drawn["agree"]

    def table(rows: Iterable[tuple[str, object, Mapping[str, object]]], empty: object = 0) -> str:
        return "".join(f"| {' | '.join(map(str, row))} |\n" for row in (
            ("", "all", *weeks), ("---",) * (len(weeks) + 2), *((name, total, *(by.get(w, empty) for w in weeks)) for name, total, by in rows)))

    def cases(named: Iterable[tuple[str, Sequence[dict]]]) -> str:
        return "".join(f"\n{name}:\n\n" + "".join(map(case, held)) for name, held in named if held)

    def case(q: dict) -> str:
        around = (f', to the question "{flat(q["question"])}"' if "question" in q else "") + (f'; an agent guessed: "{flat(q["guess"])}"' if "guess" in q else "")
        return f'- "{flat(q["text"])}" ({q["session"]}, {q["at"][:10]}){around}\n'

    def lines(title: str, part: str, note: str, of: str = "messages read") -> str:
        named = [(report_page.LINES[part][line["key"]], line) for line in drawn[part]]
        total = {w: sum(line["weeks"].get(w, 0) for _, line in named) for w in weeks} if of != "messages read" else weeks
        return (f"## {title}\n\n{note}\n\n" + table([(of, sum(total.values()), total), *((name, line["n"], line["weeks"]) for name, line in named)])
                + cases((name, line["cases"]) for name, line in named))

    def twice(field: str) -> str:
        return f"Two readers said the same of it in {agree[field]} % of {agree['of']} messages." if agree else "No message was sorted twice."

    def groups(title: str, key: str, mark: str) -> str:
        whole, found = drawn["marked"][key], drawn["groups"].get(key, [])
        named = [(g["name"], g) for g in found]  # the reader was told to say in a name whether an agent could have fetched it
        sure = f"Of {agree['of']} messages sorted twice, both readers marked {whole['both']} so, and one alone {whole['one']}." if agree else "No message was sorted twice."
        return (f"## {title}\n\n{sure} One model made the groups, and left out what on reading was no case.\n\n"
                + table([("messages read", drawn["messages"], weeks), (mark, whole["n"], whole["weeks"]), *((name, g["n"], g["weeks"]) for name, g in named)])
                + cases((name, g["cases"]) for name, g in named))

    charts = [(report_page.SMALL[chart["key"]], chart) for chart in drawn["small"] if chart["key"] != "annoyed"]  # its group below has it
    shares = [(label, "", {w: f"{bar['value']:g}{f' {unit}' if unit else ''} of {bar['of']}" for w, bar in zip(drawn["weeks"], chart["bars"]) if bar})
              for (label, unit), chart in charts]
    return "\n".join((
        f"# A month of the user's messages, {drawn['from']} to {drawn['to']}\n\n"
        f"{drawn['messages']} messages, each sorted by a small model from the few turns around it; {drawn['unread']} more could not be read.\n"
        "The numbers are context: how much of something there is, and since when.\n"
        "None is a target, and the order of a list ranks nothing: what a stage takes up, it takes up by the weighing, on cases it has read in their sessions.\n"
        "A column is the week from that Monday, the first and the last cut short, so read a number against the messages read that week.\n"
        "The groups are found anew by each run, so no earlier run's compare with them, and their names speak to the user as \"you\".\n"
        "Under each group stand its clearest case and its newest, under the other readings those both readers sorted alike first; the conversation around one is `prompting/<session>*.md`, where `NOT THE USER'S WORDS` marks what the user sent and did not write.\n",
        groups("What set the user off", "annoyed", "annoyed or angry"),
        groups("What the user had to bring", "supplies", "brought something the agent lacked"),
        groups("What the user had to say again", "again", "said before, or a rule the agent had"),
        lines("What became of the user's steering", "steer", f"{twice('steer')} Read from the next four turns alone: what the user took back days later is not in it.", "steering messages"),
        lines("Whether an agent could have guessed it", "guessed", "Of the steering messages sorted twice: an agent's guess from what stood before, held against what the user said by one model, unchecked.", "guessed at"),
        lines("What the user's messages do", "does", f"{twice('does')} A message may do two things."),
        lines("At which level the user talks", "level", twice("level")),
        "## The rest, by week\n\nCounted by script but for pleased, on which a mood's agreement bears: " + twice("mood")
        + "\nThe last is of the user's answers to questions with options, not of their messages; `-` stands where a week holds too few.\n\n" + table(shares, "-")
        + cases((label, sorted((q for bar in chart["bars"] if bar for q in bar["opens"]), key=lambda q: q["at"], reverse=True)[:CASES])
                for (label, _), chart in charts if chart["key"] != "words")))


def misquoted(read: Callable[[str], str | None]) -> list[str]:
    """Each quote of the page's part that no message of the user's holds, in the session and on the day it names."""
    drawn, held = json.loads(read(CHARTS) or "{}"), {path.rpartition("/")[2][:8]: path for batch in json.loads(read(BATCHES) or "[]") for path in batch["digests"]}
    quotes = [q for chart in drawn.get("small", []) for bar in chart["bars"] if bar for q in bar["opens"]]
    quotes += [q for part in ("does", "steer", "level", "guessed") for line in drawn.get(part, []) for q in line["cases"]]
    quotes += [q for groups in drawn.get("groups", {}).values() for g in groups for q in g["cases"]]
    wrong = []
    said: dict[tuple[str, str], str] = {}
    for q in quotes:
        where = q["session"], q["at"][:10]
        if where not in said:
            said[where] = "\n".join(flat(words) for words in THEIRS.findall(on_day(read(held.get(where[0], "")) or "", where[1])))
        if q.get("typed", True) and flat(q["text"].removesuffix(" […]")) not in said[where]:
            wrong.append(f'the page quotes "{q["text"]}", which no message of the user\'s in session {where[0]} holds on {where[1]}')
    return wrong


# ── what the stage reads ─────────────────────────────────────────────────────


def conversation(sid: str, project: str, talk: Talk, since: datetime) -> str:
    """A session's conversation from `since` on, under a heading per day; empty where they wrote nothing in it. A message's
    further lines are indented, so that a log or a heading pasted in one is not read as the next message or day."""
    kept = [one for one in talk if datetime.fromisoformat(one[0]) >= since]
    if not any(who.startswith("USER") and own(text) for _, who, text in kept):
        return ""
    lines, day = [f"# session {sid}", f"project: {project}"], ""
    for at, who, text in kept:
        if at[:10] != day:
            day = at[:10]
            lines.append(f"\n## {day}\n")
        if who.startswith("USER") and text:
            who, text = (who, words) if (words := own(text)) else ("NOT THE USER'S WORDS", text)
        lines.append(f"[{at[11:16]}] {who}{f': {text}' if text else ''}".replace("\n", "\n  "))
    return "\n".join(lines) + "\n"


# ── what a prompting finding has to hold ─────────────────────────────────────

EVIDENCE = re.compile(r'^\s*- "(.+)" \(([0-9a-f]{8}), (\d{4}-\d\d-\d\d)\)\s*$', re.M)
THEIRS = re.compile(r"^\[\d\d:\d\d\] USER[^:\n]*: (.*?)(?=^\[\d\d:\d\d\] |\Z)", re.M | re.S)
QUOTED = re.compile(r'"([^"\n]+)"|“([^”\n]+)”|^> ?(.+)$', re.M)


def findings(report: str) -> list[report_page.Entry]:
    return [e for e in report_page.load(report)[4] if report_page.of_prompting(e)]


def problems(read: Callable[[str], str | None], where: str) -> list[str]:
    """What keeps the prompting findings of the file `where` names from the user: more of them than MOST; a quote that is
    not in a message of the user's of the session and the day it names; words quoted above the evidence that the evidence lacks; and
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
            if not any(flat(quote) in flat(words) for words in THEIRS.findall(on_day(text, day))):
                wrong.append(f'{e.id} quotes "{quote}", which no message of the user\'s in session {sid} holds on {day}')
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
