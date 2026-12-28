#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.14"
# dependencies = ["tyro", "pyyaml", "markdown-it-py[linkify]"]
# ///
"""What the thread reader (mx/skills/handoff/thread_reader.py) finds in sessions of the past, held against verdicts given by hand.

Each session is read as it stood when its last handoff was committed, with the trackers as they stood then, and no ticket is
filed. The handoff is found by the session's id in the history of the agent repos the session touched. The texts go to Claude,
at about $0.25 a session.

The verdicts are a CSV: `session` (the first 8 characters of its id), `thread`, `verdict`, `evidence`, and a column per earlier
trial, counting in how many of its runs the thread was raised. A second model call pairs what was raised with a session's
verdicts. "Known" is a thread the verdict calls lost or carried, "for nothing" one at home or finished then, or no thread, and
"new" one that has no verdict, for a person to judge.

JSON schema (--json):

    [{"session": "str", "failed": "str", "ran_at": "str: what says that it ran at an employer's", "trackers": ["str"], "unread": {"tracker": "why"}, "cost_usd": 0.2, "seconds": 25.0,
      "missed": ["str"], "raised": [{"is": "known|for nothing|other|new", "verdict": "str|null", "users_words": bool, "held_back": "str: why it touches an employer's work",
      "thread": "str", "words": "str", "why": "str", "employers_work": "yes|unsure|no", "nearest": "str|null", "why_not": "str", "tracker": "str", "title": "str",
      "priority": 1, "why_priority": "str", "size": "str"}]}]

Examples:

    tools/thread_reader_check.py --verdicts agent/prototypes/what-a-handoff-has-to-carry/verdicts.csv
    tools/thread_reader_check.py --verdicts agent/prototypes/what-a-handoff-has-to-carry/verdicts.csv --no-records --runs 2
    tools/thread_reader_check.py 4b8eb158 46944b2a-c996-4889-b308-48c1d884a675
"""

import csv
import json
import statistics
import sys
import time
from collections import Counter
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

import tyro

MX = Path(__file__).resolve().parents[1] / "mx"
sys.path[:0] = [str(MX / beside) for beside in ("skills/handoff", "skills/session-page", "skills/tracker", "adapters")]
import thread_reader as reader  # noqa: E402
from base_harness import read_transcript, recorded_sessions  # noqa: E402
from checkpoint import continuation_of  # noqa: E402

KNOWN, NOTHING, OTHER, NEW = "known", "for nothing", "other", "new"
KINDS = {"lost or carried in the study": KNOWN, "at home or finished then": NOTHING, "no thread": NOTHING}
PAIRER = """A program read a session between a user and a coding agent and raised threads: things the user wants that nobody took up. Below are the threads it raised, then threads already judged for the same session.
Say for each raised thread which judged one it is: the same wish, question or idea, whatever the wording. Give the judged thread's number, or null where none is the same."""


@dataclass
class Args:
    sessions: Annotated[tuple[str, ...], tyro.conf.Positional] = ()
    """Ids of sessions, or the first characters of each. Every session of the verdicts where none is named."""
    verdicts: Path | None = None
    """The CSV of verdicts. Without it, all that is raised is new."""
    trial: str = "sonnet low, with replies (of 2)"
    """The verdicts' column to hold the numbers against."""
    runs: int = 1
    """How often each session is read."""
    effort: str = reader.Way.effort
    """The effort the model reads at."""
    records: bool = reader.Way.records
    """Whether the model is given the turn records, and the question under each answer line."""
    opens: bool = reader.Way.opens
    """Whether the model may open the trackers' files and the agent's replies whole."""
    json: bool = False
    """Print the result as JSON."""


def main() -> None:
    args = tyro.cli(Args, description=__doc__)
    verdicts = list(csv.DictReader(args.verdicts.open())) if args.verdicts else []
    if not (sessions := args.sessions or tuple(dict.fromkeys(row["session"] for row in verdicts))):
        sys.exit("name a session, or --verdicts")
    way = reader.Way(args.effort, args.records, args.opens)
    with ThreadPoolExecutor(5) as pool:
        checked = list(pool.map(lambda s: check(s, verdicts, way), sessions * args.runs))
    print(json.dumps(checked, ensure_ascii=False, indent=1) if args.json else "\n".join(report(checked, verdicts, args.trial, args.runs)))


def check(session: str, judged: list[dict], way: reader.Way = reader.Way()) -> dict:
    """What the reader finds in the session on this host whose id opens with `session`, held against those of the verdicts that are its."""
    try:
        whole, transcript = recorded(session)
        verdicts = [v for v in judged if whole.startswith(v["session"])]
        handoff, at = last_handoff(whole, reader.touched(read_transcript(transcript)))
        began = time.monotonic()
        found = reader.read_session_of(whole, handoff, at, way)
        seconds = round(time.monotonic() - began, 1)
        same = pair(found.threads, verdicts) if found.threads and verdicts else [None] * len(found.threads)
    except Exception as e:
        return {"session": session, "failed": str(e) or repr(e), "ran_at": "", "trackers": [], "unread": {}, "cost_usd": 0, "seconds": 0, "missed": [], "raised": []}
    raised = [{"is": NEW if n is None else kind(verdicts[n]), "verdict": None if n is None else verdicts[n]["thread"], "users_words": bool(reader.quoted(t["words"], found)[0]),
               "held_back": reader.held_back(t, found, reader.ticket_for(t, found)), **t}
              for t, n in zip(found.threads, same)]
    return {"session": whole, "failed": "", "ran_at": found.ran_at, "trackers": list(found.projects), "unread": found.unread, "cost_usd": found.cost, "seconds": seconds,
            "missed": [v["thread"] for n, v in enumerate(verdicts) if kind(v) == KNOWN and n not in same], "raised": raised}


def kind(verdict: dict) -> str:
    return KINDS.get(verdict["verdict"], OTHER)


def recorded(session: str) -> tuple[str, Path]:
    """The whole id and the transcript of the session on this host whose id opens with `session`."""
    found = {s.id: s.transcript for home in reader.homes() for s in recorded_sessions(home) if s.id.startswith(session)}
    if len(found) != 1:
        raise RuntimeError(f"{len(found) or 'no'} session{'s' * (len(found) > 1)} on this host with an id that opens with {session}")
    return next(iter(found.items()))


def last_handoff(session: str, repos: list[Path]) -> tuple[reader.Handoff, float]:
    """The version of the session's handoff committed last, and when."""
    found = []
    for repo in repos:
        try:
            names = reader.git(repo, "log", f"-Ssession: {session}", "--format=", "--name-only", "--no-renames", "--", "handoffs").split("\n")
        except RuntimeError:  # the reading says which tracker git does not read
            continue
        for name in filter(None, dict.fromkeys(names)):
            for line in reader.git(repo, "log", "--diff-filter=AM", "--no-renames", "--format=%H %ct", "--", name).splitlines():
                commit, at = line.split()
                handoff = reader.handoff_at(repo, commit, name)
                if continuation_of(handoff.text, session):
                    found.append((int(at), handoff))
                    break
    if not found:
        raise RuntimeError(f"no agent repo that session {session} touched ever held a handoff of it")
    at, handoff = max(found, key=lambda f: f[0])
    return handoff, at


def pair(raised: list[dict], verdicts: list[dict]) -> list[int | None]:
    """For each raised thread the index of the verdict on the same one."""
    listed = [f"[{n}] {t['thread']} The user's words: \"{t['words']}\"" for n, t in enumerate(raised)]
    judged = [f"[{n}] {v['thread']}. {v['evidence']}" for n, v in enumerate(verdicts)]
    shape = {"type": "object", "required": ["pairs"], "properties": {"pairs": {"type": "array", "items": {
        "type": "object", "required": ["raised", "judged"], "properties": {"raised": {"type": "integer"}, "judged": {"type": ["integer", "null"]}}}}}}
    answer, _ = reader.answer_to("\n".join(["# Raised", *listed, "", "# Judged", *judged]), PAIRER, shape, "--site", "thread-reader-check", "--kind", "check")
    pairs = {p["raised"]: p["judged"] for p in answer["pairs"]}
    return [n if (n := pairs.get(i)) is not None and 0 <= n < len(verdicts) else None for i in range(len(raised))]


def report(checked: list[dict], verdicts: list[dict], trial: str, runs: int) -> Iterator[str]:
    for c in checked:
        yield f"{c['session'][:8]}  {', '.join(c['trackers'])}  ${c['cost_usd']:.2f}  {c['seconds']:.0f} s  {c['ran_at']}".rstrip()
        yield from (f"  no tracker   {name}: {why}" for name, why in c["unread"].items())
        if c["failed"]:
            yield f"  not read     {c['failed']}"
        yield from (f"  missed       {thread}" for thread in c["missed"])
        for t in c["raised"]:
            yield f"  {t['is']:<12} {t['verdict'] or t['title']}  (priority {t['priority']}, {t['tracker']}){'' if t['users_words'] else '  NOT THE WORDS OF THE USER'}{t['held_back'] and '  HELD BACK: ' + t['held_back']}"
            if t["is"] == NEW:
                yield from (f"               {text}" for text in (f'"{t["words"]}"', t["why"], f"nearest: {t['nearest']}, {t['why_not']}"))
    read = [c for c in checked if not c["failed"]]
    count = Counter(t["is"] for c in read for t in c["raised"])
    held = [v for v in verdicts for c in read if c["session"].startswith(v["session"])]
    before = {is_: sum(int(v[trial]) for v in held if kind(v) == is_) / 2 for is_ in (KNOWN, NOTHING)}  # each trial's column counts two runs
    known = sum(kind(v) == KNOWN for v in held)
    yield ""
    yield f"{len(read)} readings of {len({c['session'] for c in read})} sessions, {len(checked) - len(read)} not read, {runs} a session, ${sum(c['cost_usd'] for c in read):.2f}, {statistics.median([c['seconds'] for c in read] or [0]):.0f} s in the median"
    if held:
        yield f"known threads found    {known - sum(len(c['missed']) for c in read)} of {known}; the trial found {before[KNOWN]:g} of them"
        yield f"raised for nothing     {count[NOTHING]}; the trial raised {before[NOTHING]:g}"
        yield f"other judged threads   {count[OTHER]}"
    yield f"new, to be judged      {count[NEW]}"
    yield f"words not the user's   {sum(not t['users_words'] for c in read for t in c['raised'])}"
    yield f"held back as employer's {sum(bool(t['held_back']) for c in read for t in c['raised'])}"
    yield f"sessions at employer's {sum(bool(c['ran_at']) for c in read)}"


if __name__ == "__main__":
    main()
