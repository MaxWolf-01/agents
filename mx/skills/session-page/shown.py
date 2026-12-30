#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# dependencies = ["tyro", "pyyaml", "markdown-it-py[linkify]"]
# ///
"""What the user was shown and what became of it: every page, prototype and build since a day, with the model, effort and
mx that made each round of it, what read it, their words on it, and whether they took it.

It joins the session pages' records and transcripts, the session-page log, the run log and the trackers' history of the
projects those sessions worked in. A page is an HTML file an agent made that a turn's record links, and one in an agent
repo's `prototypes/` is a prototype; a build is a ticket that reached review.

A page's round ends when it is shown again after a change, a build's when its ticket goes back to be worked on. Their words
on a page are what they said in its session until the next turn's record, whichever of that turn's pages they are about; a
model reads which, and what they come to, once per page and wording, where --read asks for it; until then the page counts as
not read yet. Only a run under the account a session ran under has its words read. On a build they are what its ticket
records as the user's.

What is read of transcripts, logs and trackers is kept in ~/.cache/mx/kept.sqlite and read on from there. A first run reads
everything, which takes minutes on a machine with many sessions, and says so on stderr.

`became`: `took`; `dropped`; `sent back`, where their last word asks for a change nobody has shown them yet; `landed`, a
build merged with no word of theirs on record; `waiting`, a build still in review; `lay`, a page they said nothing about.
A build's `sent_back` with no words on that round may be an agent's doing, so a comparison (--by) leaves it out of the user's.

JSON schema (--json):

    {"since": str, "unjoined": {<kind>: {<what is missing>: int}}, "unread_sessions": {<why>: int},
     "things": [{"kind": "page"|"prototype"|"build", "name": str, "where": str, "became": str,
                 "readers": [{"site": str, "model": str, "effort": str}], "tried": {<trial>: <side>}, "missing": [str],
                 "rounds": [{"at": str, "model": str, "effort": str, "mx": str, "skills": str, "words": [str], "sent_back": bool,
                             "remarks": int|null, "came_to": "accepted"|"amended"|"redone"|"dropped"|"", "by": str}]}]}

`where` is the session a page was first shown in, or a build's project. A field nothing on record gives is empty, and
`missing` says which and why. `skills` is a hash of the skills' text, kept since mx 1.2.7. `remarks` is how many separate
things they criticise on a page that round, null on a build. `came_to` says how a build's round ended and `by` who ended it,
`user` or `agent`. `tried` is the side of each trial the thing was on, once that trial is ended; `trials` compares them.

Examples:

    shown --by model
    shown --read --since 2026-12-01
    shown --by effort --kind build --since 2026-12-01
    shown --json | jq '.things[] | select(.became == "dropped") | .rounds[-1].words'
"""

import hashlib
import json
import os
import random
import re
import subprocess
import sys
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from concurrent.futures import Executor, ProcessPoolExecutor
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime, timedelta
from itertools import takewhile
from multiprocessing import get_context
from pathlib import Path
from statistics import mean
from typing import Annotated, Literal

sys.path[:0] = [str(Path(__file__).resolve().parent), *(str(Path(__file__).resolve().parents[2] / at) for at in ("adapters", "skills/model-runs"))]

import reading_store  # noqa: E402
import kept_transcripts  # noqa: E402
import model_call  # noqa: E402
import readings  # noqa: E402
import session_log  # noqa: E402
from base_harness import entries_from_the_start, home, homes  # noqa: E402
from front_end import homes_in  # noqa: E402
from session_page import (  # noqa: E402
    AGENT_REPO, PAGES, RecordError, Session, linked_by, made_page, read_session, said,
)
from session_dir import page_name  # noqa: E402
from transcripts import JOB_SAYS, SHELLS, WRITES  # noqa: E402
import trial  # noqa: E402

RUNS = Path(os.environ.get("MODEL_RUNS_LOG") or Path.home() / "logs" / "agent" / "runs.jsonl")  # the run log
WORKLOGS = Path.home() / ".local" / "state" / "dispatch"  # each worker's, by its orchestrator's checkout
COPIES = Path.home() / ".local" / "share" / "session-copies"  # the other hosts' sessions, `<host>/<user>/<account's directory>`

Kind = Literal["page", "prototype", "build"]
By = Literal["model", "effort", "mx", "skills", "reader", "kind"]


@dataclass(frozen=True)
class Reader:
    site: str
    model: str
    effort: str


@dataclass(frozen=True)
class Round:
    at: str  # in UTC
    model: str
    effort: str
    mx: str
    skills: str
    words: tuple[str, ...]
    sent_back: bool
    remarks: int | None = None
    came_to: str = ""  # a build's: accepted, amended (sent back to its worker), redone (begun anew) or dropped
    by: str = ""


@dataclass(frozen=True)
class Thing:
    kind: Kind
    name: str
    where: str
    became: str
    rounds: tuple[Round, ...]
    readers: tuple[Reader, ...]
    missing: tuple[str, ...]
    tried: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Call:
    """A tool call of a session or of a subagent of its."""

    at: datetime
    model: str
    effort: str
    tool: str
    given: dict


@dataclass(frozen=True)
class Showing:
    """One turn's record that links a page, with what its session's transcript and the log say of it."""

    page: str  # its path from the directory an agent's pages go in, the same from every worktree
    checkout: str  # the name of the directory whose agent repo holds it; empty for a page in none
    session: str
    account: Path  # the home its session ran under
    turn: int
    at: datetime
    headline: str
    words: tuple[str, ...]
    mx: str
    skills: str
    digest: str  # of its content; empty where the log has none
    path: str  # as the turn's record has it
    written: tuple[Call, ...]  # the calls that wrote it, up to `at`, oldest first


NO_MAKER = "no model: no call of the session that showed it, or of its subagents, wrote it"
NO_WORKER = "no model: no worker run of its ticket is in the run log"
NO_MX = "no mx version: neither a log nor its transcript names one"
NO_READER = "no reader: no line of the run log names it"
NOT_READ = "no outcome yet: no model has read their words, which --read has it do"
NO_READING = "no outcome: the model gave no reading of their words"
OTHERS_WORDS = "no outcome: their words are of another account's session, which only a run under that account has read"


def main() -> None:
    import tyro

    def command(
        since: Annotated[str, tyro.conf.arg(metavar="YYYY-MM-DD")] = "",
        kind: Kind | None = None,
        by: By | None = None,
        json: Annotated[bool, tyro.conf.FlagCreatePairsOff] = False,
        read: Annotated[bool, tyro.conf.FlagCreatePairsOff] = False,
    ) -> tuple[str, Kind | None, By | None, bool, bool]:
        """
        Args:
            since: What was first shown on or after this day; the last 30 days where not given.
            kind: Pages, prototypes or builds alone.
            by: Compare what a word of theirs or a landing settled, by who or what made its first round, or by its reader or kind.
            json: Print the whole record as one JSON object.
            read: Have a model read their words on each page it has not read them on yet, up to 90 s a page and 8 at a time.
        """
        return since, kind, by, json, read

    day, kind, what, as_json, read = tyro.cli(command, description=__doc__)
    record = on_record(moment(f"{day}T00:00:00+00:00") if day else datetime.now(UTC) - timedelta(days=30), read)
    things = [t for t in record["things"] if kind in (None, t.kind)]
    if as_json:
        missing: dict[str, Counter] = defaultdict(Counter)
        for t in things:
            missing[t.kind].update(t.missing)
        print(json.dumps(record | {"unjoined": missing, "things": [asdict(replace(t, tried=told_of(t.tried))) for t in things]}, ensure_ascii=False, indent=1))
    else:
        print(told(things, what) if what else counted(things))
        if not what:
            print(*(f"{n} sessions not read: {why}" for why, n in record["unread_sessions"].items()), sep="\n")
        if unread := sum(NOT_READ in t.missing for t in things):
            print(f"\n{unread} not read yet: `shown --read{day and ' --since '}{day}` has a model read their words on them")


def told_of(tried: dict[str, str]) -> dict[str, str]:
    """The sides that may be said: a thing's is kept back while its trial runs, so that nobody judges the thing by it."""
    return {name: side for name, side in tried.items() if trial.ending(name)}


def on_record(since: datetime, read: bool = False) -> dict:
    """`joined`, its transcripts read side by side."""
    with ProcessPoolExecutor(6, get_context("fork")) as pool:
        return joined(since, read, pool)


def joined(since: datetime, read: bool = False, pool: Executor | None = None) -> dict:
    """The whole record since a moment, as the JSON schema has it, its things as Things. What is not kept yet is read in
    `pool`; `read` has a model read their words where none has."""
    logged = logged_pages(reading_store.lines_of("log of pages shown", session_log.LOG, CODE, lambda line: "shown" in line))
    recorded = transcripts()
    runs = with_tickets(sorted(run_log(), key=lambda run: run["at"]), {session: path.parent.name for (_, session), path in recorded.items()})
    run_in = {session: path for (_, session), path in recorded.items()}
    unversioned = {str(run_in[run["session"]]) for run in runs if run["site"] == "worker" and not run.get("mx") and run["at"] >= stamp(since) and run["session"] in run_in}
    versions = reading_store.every("transcripts for the mx they name", {path: f"{kept_transcripts.CODE} {reading_store.stats([Path(path)])}" for path in unversioned}, first_version, pool)
    runs = [run | {"mx": {"version": versions[path]}} if (path := str(run_in.get(run["session"]))) in unversioned and not run.get("mx") else run for run in runs]
    directories = recent(since)
    forget_gone()
    found = shown_in_each({directory: recorded.get((directory.parent.parent, directory.name)) for directory in directories}, pool)
    agents = trackers(directories)
    projects = {run["repo"] for run in runs} | {agent.parent.name for agent in agents}
    by_page: dict[tuple[str, str], list[Showing]] = defaultdict(list)
    for one in sorted((with_log(one, logged) for held in found if not isinstance(held, str) for one in held if page_of(Path(one.path))), key=lambda one: one.at):
        by_page[project_of(one.checkout, projects), one.page].append(one)
    things = pages(by_page, runs, read)
    worklogs = begun(pool)
    for agent in agents:
        things += builds(agent.parent.name, steps_of(agent), runs, worklogs)
    things = sorted((t for t in things if t.rounds[0].at >= stamp(since)), key=lambda t: t.rounds[0].at)
    return {"since": stamp(since), "unread_sessions": Counter(held for held in found if isinstance(held, str)), "things": things}


def pages(by_page: dict[tuple[str, str], list[Showing]], runs: list[dict], read: bool) -> list[Thing]:
    """Each page as one thing. Those whose words no model has read yet say so, unless it is to `read` them now."""
    held, unread, own = readings.kept(), {}, home()
    of_page: dict[str, list[dict]] = defaultdict(list)  # the runs that may be of each page, by its ticket or its name
    for run in runs:
        of_page[run["ticket"] if run["site"] == "worker" else page_name(Path(run.get("about") or ""))].append(run)

    def thing(project: str, page: str) -> Thing:
        return page_thing(project, page, by_page[project, page], [*of_page[ticket_of(page)], *of_page[page]], reading)

    def reading(page: str, told: list[Showing]) -> dict | str:
        key, prompt = asked_of(page, told)
        if key in held:
            return held[key]
        if any(one.account != own for one in told):
            return OTHERS_WORDS
        unread[key] = lambda: read_by_model(key, page, prompt, len(told))
        return NOT_READ

    things = [thing(*of) for of in by_page]
    if read and unread:
        held |= {key: one or NO_READING for key, one in readings.read_now(unread, "pages").items()}
        things = [thing(*of) for of in by_page]
    return things


# ---- what is on this machine ------------------------------------------------


CODE = reading_store.code(*(Path(__file__).parent / name for name in ("shown.py", "session_page.py", "kept_transcripts.py")))


def run_log() -> list[dict]:
    """The run log's lines of what this joins and of what a trial put on a side."""
    return reading_store.lines_of("run log", RUNS, CODE, lambda line: line["site"] in ("worker", "review", "cold-read") or bool(line.get("tried")))


def begun(pool: Executor | None) -> list[dict]:
    """Every worker's start, oldest first."""
    found = reading_store.every("worklogs", {str(log): f"{CODE} {reading_store.stats([log])}" for log in WORKLOGS.glob("*/*.log")}, started, pool)
    return sorted((one | {"at": moment(one["at"])} for held in found.values() for one in held), key=lambda one: one["at"])


def started(log: str) -> list[dict]:
    return [one | {"at": stamp(one["at"])} for one in started_in(Path(log).read_text(errors="replace"))]


def shown_in_each(sessions: dict[Path, Path | None], pool: Executor | None) -> list[list[Showing] | str]:
    """The showings of each session's directory, or why they cannot be read."""
    marks = {json.dumps([str(directory), str(transcript)]): f"{CODE} {reading_store.stats([*read_of(directory), transcript, *subagents(transcript)])}"
             for directory, transcript in sessions.items() if transcript}
    found = reading_store.every("sessions", marks, shown_in, pool)
    return [held if isinstance(held, str) else [showing(one) for one in held] for held in found.values()] + ["its transcript is not on this machine"] * (len(sessions) - len(marks))


def forget_gone() -> None:
    """Drop the words of transcripts that are deleted by now."""
    reading_store.forget(kept_transcripts.KIND, lambda transcript: not Path(transcript).exists())
    reading_store.forget("sessions", lambda session: not Path(json.loads(session)[1]).exists())


def read_of(directory: Path) -> list[Path]:
    """The files of a session's directory that say what its turns showed and asked."""
    return [directory / "session.md", directory / AGENT_REPO, *sorted(directory.glob("turns/*.md"))]


def subagents(transcript: Path) -> list[Path]:
    return sorted(transcript.with_suffix("").glob("subagents/**/*.jsonl"))


def shown_in(session: str) -> list[dict] | str:
    """The showings of one session, as they are kept, or why they cannot be read."""
    directory, transcript = map(Path, json.loads(session))
    entries = kept_transcripts.cut_down(transcript)
    try:
        read = read_session(directory, transcript, entries=entries)
    except RecordError:
        return "a record of it does not parse"
    calls = [call for of in (entries, *map(kept_transcripts.cut_down, subagents(transcript))) for call in calls_in(of)]
    versions = [(moment(one["timestamp"]), one["mx"]) for one in entries if "mx" in one]
    return [asdict(one) | {"account": str(one.account), "at": one.at.isoformat(), "written": [asdict(call) | {"at": call.at.isoformat(), "given": {}} for call in one.written]}
            for one in showings(read, directory.parent.parent, entries, sorted(calls, key=lambda call: call.at), versions)]


def showing(held: dict) -> Showing:
    """A showing as it was before it was kept, but for what its calls were given."""
    return Showing(**held | {"account": Path(held["account"]), "at": datetime.fromisoformat(held["at"]), "words": tuple(held["words"]),
                             "written": tuple(Call(**call | {"at": datetime.fromisoformat(call["at"])}) for call in held["written"])})


def with_log(one: Showing, logged: dict[tuple[str, int, str], dict]) -> Showing:
    """With what the log says of it, which is content and version as they were."""
    line = logged.get((one.session, one.turn, one.path), {})
    mx = line.get("mx") or {}
    return replace(one, mx=mx.get("version") or one.mx, skills=mx.get("skills", ""), digest=line.get("digest", ""))


def logged_pages(log: list[dict]) -> dict[tuple[str, int, str], dict]:
    return {(line["session_id"], line["turn"], one["path"]): line | one for line in log for one in line.get("shown", ())}


def recent(since: datetime) -> list[Path]:
    """The directory of each session with a turn's record written since."""
    return sorted(d for one in dict.fromkeys(homes()) for d in (one / PAGES).glob("*") if any(r.stat().st_mtime >= since.timestamp() for r in d.glob("turns/[0-9]*.md")))


def git(agent: Path, *args: str, given: str = "") -> str:  # pragma: no cover: starts git, which test_the_command_reads_a_machines_sessions_and_a_trackers_history_as_git_prints_it holds
    return subprocess.run(["git", "-C", str(agent), *args], input=given, capture_output=True, text=True, errors="replace").stdout


def steps_of(agent: Path) -> list[Step]:
    """The changes to each ticket of a tracker, in the order of its history. A commit is read once."""
    head = f"{CODE} {git(agent, 'rev-parse', 'HEAD').strip()}"
    was = reading_store.get("tracker", str(agent))
    if was and was[0] == head:
        commits = was[1]
    else:
        held = dict(was[1]) if was and was[0].split()[0] == CODE else {}
        order = git(agent, "log", "--reverse", "--date-order", "--format=%H", "--", "tickets").split()
        new = "\n".join(commit for commit in order if commit not in held)
        log = git(agent, "log", "--no-walk=unsorted", "--stdin", "-p", "-U0", "--format=%x01%H %ct", "--", "tickets", given=new) if new else ""
        held |= dict.fromkeys(new.split(), []) | {commit[:commit.index(" ")]: [asdict(step) | {"at": step.at.timestamp()} for step in steps(f"\x01{commit.partition(' ')[2]}")] for commit in log.split("\x01")[1:]}
        commits = [[commit, held[commit]] for commit in order]
        reading_store.put("tracker", str(agent), head, commits)
    return [Step(**step | {"at": datetime.fromtimestamp(step["at"], UTC), "words": tuple(step["words"])}) for _, changes in commits for step in changes]


def trackers(directories: list[Path]) -> list[Path]:
    """The agent repos those sessions' projects have, but for one in a scratch directory."""
    repos = {Path((d / AGENT_REPO).read_text().strip()) for d in directories if (d / AGENT_REPO).exists()}
    return sorted(repo for repo in repos if (repo / "tickets").is_dir() and repo.is_relative_to(Path.home()))


def transcripts() -> dict[tuple[Path, str], Path]:
    """Every transcript on this machine by its home and session, the other hosts' copies among them."""
    return kept_transcripts.newest([*homes(), *(one for user in COPIES.glob("*/*/") for one in homes_in(user))])


def first_version(transcript: str) -> str:
    """The first mx version a transcript names, which is what a run that ends with its turn started on."""
    return next((version for _, version in versions_in(entries_from_the_start(Path(transcript)))), "")


# ---- pages ------------------------------------------------------------------


HEREDOC = re.compile(r"^(.*)<<-?\s*(['\"]?)(\w+)\2(.*)\n([\s\S]*?)^\s*\3$", re.MULTILINE)
RUNS_CODE = re.compile(r"\b(python3?|uv|node|bun)\b|[\w-]\.(py|ts|js|sh)\b")
WRITES_FILE = re.compile(r"write_text|writeFile|\.write\(|open\([^)\n]*,\s*['\"][wa]")
ONLY_LOOKS = re.compile(r"cold.read|render.lint|playwright|chromium|file://")


def showings(session: Session, home: Path, entries: list[dict], calls: list[Call], versions: list[tuple[datetime, str]]) -> list[Showing]:
    """Each page each turn of the session showed. `calls` are its and its subagents', oldest first, `versions` is each mx version its
    transcript names and when."""
    # a Claude Code transcript holds a job's messages as the user's
    told = [(at, text) for at, text in said(entries) if not JOB_SAYS.match(text)]
    ends = sorted(item.written for item in (*session.turns, *session.chats) if item.written)
    out = []
    for turn in session.turns:
        if turn.written is None or ".html" not in turn.path.read_text():  # rendering a record to find its links takes 15 ms
            continue
        at = turn.written.astimezone(UTC)
        until = next((end for end in ends if end > turn.written), datetime.max.replace(tzinfo=UTC))
        words = tuple(text for when, text in told if at < when <= until)
        for page, path in {page: str(path) for path in linked_by(session, turn, there=False) if path.suffix == ".html" and (page := page_name(path))}.items():
            out.append(Showing(
                page, checkout_of(path, page), session.id, home, turn.number, at, turn.headline, words,
                last(versions, at) or "", "", "", path,
                tuple(call for call in calls if call.at <= at and wrote(call, page))))
    return out


def last(dated: list[tuple[datetime, str]], at: datetime) -> str | None:
    """The newest of what is dated up to `at`."""
    return next((value for when, value in reversed(dated) if when <= at), None)


def calls_in(entries: list[dict]) -> Iterable[Call]:
    for entry in entries:
        if entry.get("type") == "assistant" and "timestamp" in entry:
            for block in entry["message"].get("content") or []:
                if isinstance(block, dict) and block.get("type") == "tool_use":
                    yield Call(moment(entry["timestamp"]), entry["message"].get("model") or "", entry.get("effort") or "", block["name"], block.get("input") or {})


def wrote(call: Call, page: str) -> bool:
    """Whether a tool call wrote the page: with a tool that writes, it or a script that writes it, or in a shell by a redirect into it, an edit in place,
    a copy onto it, a script given it, or code in the command that writes a file and names it."""
    if call.tool in WRITES:
        file, text = str(call.given.get(WRITES[call.tool], "")), str(call.given.get("content", ""))
        return file.endswith(f"/{page}") or bool(RUNS_CODE.search(file) and WRITES_FILE.search(text)) and names(text, page)
    command = str(call.given.get(SHELLS.get(call.tool, ""), ""))
    code = [f"{m[1]}\n{m[5]}" for m in HEREDOC.finditer(command) if RUNS_CODE.search(m[1])]
    typed = HEREDOC.sub(r"\1 <<\3 \4", command)  # what a heredoc holds is text, and may only mention the page
    if re.search(r"\s-[ce]\s", typed) and RUNS_CODE.search(typed):
        code.append(typed)
    return any(WRITES_FILE.search(one) and names(one, page) for one in code) or any(
        segment_writes(segment.strip(), page) for segment in re.split(r"&&|\|\||[;|\n]", typed))


def segment_writes(segment: str, page: str) -> bool:
    if any(names(into, page) for into in re.findall(r">\s*(\S+)", segment)):
        return True
    words = re.sub(r"\d?>>?\s*\S+", "", segment).split()
    match [word.rpartition("/")[2] for word in words[:1]]:
        case ["cp" | "mv" | "tee"]:
            into = words[-1].strip("\"'")
            return names(into, page) or into.endswith("/") and any(names(into + word.strip("\"'").rpartition("/")[2], page) for word in words[1:-1])
        case ["sed" | "perl"]:
            return names(segment, page) and any(re.match(r"-\w*i|--in-place", word) for word in words)
    return names(" ".join(words), page) and "<<" not in segment and bool(RUNS_CODE.search(segment)) and not ONLY_LOOKS.search(segment)


def names(text: str, page: str) -> bool:
    """Whether the text has a path to the page, as far as the path says: a bare name could be any directory's."""
    parts = page.split("/")
    for path in re.findall(rf"[^\s\"'`=<>()]*{re.escape(parts[-1])}(?![\w-])", text):
        pairs = zip(reversed(path.split("/")), reversed(parts))
        if all(given == part for given, part in takewhile(lambda pair: pair[0] not in ("", ".", "..", "~") and "$" not in pair[0], pairs)):
            return path.rpartition("/")[2] == parts[-1]
    return False


def versions_in(entries: Iterable[dict]) -> Iterable[tuple[datetime, str]]:
    """Each version of mx a transcript's entries name in a path of its install, with when."""
    return ((moment(e["timestamp"]), found[1]) for e in entries if "timestamp" in e and (found := kept_transcripts.MX_NAMED.search(json.dumps(e))))


def page_thing(project: str, page: str, told: list[Showing], runs: list[dict], reading: Callable[[str, list[Showing]], dict | str]) -> Thing:
    """The page as one thing, its showings over every session, oldest first, put into rounds. `reading`
    says what their words come to, or why nothing says so."""
    slug = ticket_of(page)
    works = [run for run in runs if slug and run["site"] == "worker" and run["ticket"] == slug and run["repo"] == project]
    merged: list[Showing] = []
    for one in told:
        if merged and not changed(merged[-1], one, works):
            merged[-1] = replace(merged[-1], words=merged[-1].words + one.words)
        else:
            merged.append(one)
    missing, rounds, before = [], [], datetime.min.replace(tzinfo=UTC)
    read = reading(page, merged) if any(one.words for one in merged) else {"became": "lay", "sent_back": [], "remarks": [0] * len(merged)}
    if isinstance(read, str):
        read = missing.append(read)
    for n, one in enumerate(merged):
        worker = next((run for run in reversed(works) if before < moment(run["at"]) <= one.at), None)
        own = one.written[-1] if one.written else None
        if own and (worker is None or moment(worker["at"]) < own.at):  # whoever began it
            made = named(own.model), own.effort, one.mx, one.skills
        elif worker:
            mx = worker.get("mx") or {}
            made = named(worker["model"], worker["ran"]), worker["effort"], mx.get("version", ""), mx.get("skills", "")
        else:
            made = "", "", one.mx, one.skills
            missing.append(NO_MAKER)
        missing += [NO_MX] * (not made[2])
        rounds.append(Round(stamp(one.at), *made, one.words, bool(read) and n in read["sent_back"], read and read["remarks"][n]))
        before = one.at
    reads = [run for run in runs if run["site"] == "cold-read" and is_of(run.get("about", ""), project, page)]
    readers = readers_of(reads)
    missing += [NO_READER] * (not readers)
    return Thing("prototype" if page.startswith("agent/prototypes/") else "page", page, told[0].session, read["became"] if read else "",
                 tuple(rounds), readers, tuple(dict.fromkeys(missing)), tried_by(reads))


def tried_by(runs: list[dict]) -> dict[str, str]:
    """The side of each trial that the runs on a thing name."""
    return {name: side for run in runs for name, side in (run.get("tried") or {}).items()}


def is_of(path: str, project: str, page: str) -> bool:
    return path.endswith(f"/{page}") and (not project or project_of(checkout_of(path, page), [project]) == project)


def changed(before: Showing, now: Showing, works: list[dict]) -> bool:
    """Whether the page was another one by the second showing: by its content where the log has both, else by a call or a
    worker's run between them."""
    if before.digest and now.digest:
        return before.digest != now.digest
    return any(before.at < call.at for call in now.written) or any(before.at < moment(run["at"]) <= now.at for run in works)


def readers_of(runs: list[dict]) -> tuple[Reader, ...]:
    return tuple(dict.fromkeys(Reader(run["site"], named(run["model"], run["ran"]), run["effort"]) for run in runs))


# ---- their words, read --------------------------------------------------------

READ = """You are given one page or prototype a coding agent showed to its user, round by round: what the turn that showed it was about, and what the user said until the next turn. A turn may show several things, and what they say may be about none of them.
For each round count their remarks on this page: the separate things about the page itself that they call bad, ask to have changed, redone, cut or explained better, or say they cannot make sense of. A verdict on the whole in a word or two ("cut it", "shorter", "crammed", "follow the show skill") is one remark. The same thing said twice is one. Praise, an answer to a question the page puts to them, and a new wish for other work are none.
For each round say also whether they sent this page back: `true` only where they ask for something about this page itself to be changed, redone or explained better, or say it is bad. A new wish for other work is not that.
Then say what became of the page in the end:
- took: they approved it, used it, decided something on it or built on it
- dropped: they rejected it or the idea it shows
- sent back: their last word on it asks for a change, and no later round shows one
- lay: nothing they said is about it
Answer with one JSON object: {"remarks":[<how many, one number for each round>],"sent_back":[<the numbers of the rounds they sent back, from 1>],"became":"took"|"dropped"|"sent back"|"lay"}"""
OUTCOMES = ("took", "dropped", "sent back", "lay")


def asked_of(page: str, told: list[Showing]) -> tuple[str, str]:
    """What a model is asked of their words on the page, and the key its reading is kept by."""
    rounds = "\n\n".join(f"Round {n}, {stamp(one.at)}\nThe turn: {one.headline}\nHe said:\n" + ("\n---\n".join(one.words)[:4000] or "(nothing)")
                         for n, one in enumerate(told, 1))
    prompt = f"The page: {page}\n\n{rounds}"
    return hashlib.sha256(f"{model_call.MODELS['shown']}\0{READ}\0{prompt}".encode()).hexdigest()[:16], prompt


def read_by_model(key: str, page: str, prompt: str, rounds: int) -> dict | None:
    """What the model reads in their words on the page, `sent_back` counted from 0; None where it gave no reading."""
    try:
        reply = model_call.answer(READ, prompt, site="shown", effort="low", timeout_s=90)
        given = json.loads(reply[reply.index("{"):reply.rindex("}") + 1])
        given = {"became": given["became"], "sent_back": [int(n) - 1 for n in given["sent_back"]], "remarks": [int(n) for n in given["remarks"]]}
    except (*model_call.FAILED, ValueError, KeyError, TypeError):
        return None
    if given["became"] not in OUTCOMES or len(given["remarks"]) != rounds:
        return None
    readings.keep(key, model_call.MODELS["shown"], page=page, **given)
    return given


# ---- builds -----------------------------------------------------------------


@dataclass(frozen=True)
class Step:
    """What one commit changed of one ticket."""

    at: datetime
    slug: str
    status: str  # the one it set; empty where it set none
    gone: bool  # whether it took the file out
    words: tuple[str, ...]  # the user's, as the lines it added record them


THEIRS = re.compile(r"\*\*\d{4}-\d\d-\d\d(?: [\d:]+)?, max\b")  # a comment that records what the user said
RULED = re.compile(r"^\s*- Ruled \d{4}-\d\d-\d\d")


def steps(log: str) -> list[Step]:
    """The changes to each ticket in `git log --reverse -p -U0 --format=%x01%ct`, oldest first."""
    out = []
    for commit in log.split("\x01")[1:]:
        at, _, diff = commit.partition("\n")
        for part in re.split(r"^diff --git ", diff, flags=re.MULTILINE)[1:]:
            if not (path := re.match(r"a/tickets/([\w.-]+)\.md ", part)):
                continue
            added = [line[1:] for line in part.split("\n") if line.startswith("+") and not line.startswith("+++")]
            top = re.search(r"^@@ -\S+ \+\d(?:,\d+)? @@.*\n(?:[-+].*\n)*?\+status: (.*)", part, re.MULTILINE)  # a body may quote a status
            status = top[1].strip() if top else ""
            words = (*their_comments("\n".join(added)), *(line.strip() for line in added if RULED.match(line)))
            out.append(Step(datetime.fromtimestamp(int(at), UTC), path[1], status, "\ndeleted file mode" in part, words))
    return out


def their_comments(added: str) -> list[str]:
    """What they said in each comment of theirs: the paragraph that opens it, the next where that is a heading alone, and
    what is quoted right below. An agent's reading of it follows in the same comment."""
    out, takes = [], ""
    for paragraph in re.split(r"\n\s*\n", added):
        text = paragraph.strip()
        if THEIRS.match(text):
            out.append(text)
            takes = "any" if re.fullmatch(r"\*\*[^*]*\*\*[.:]?", text) else ">"
        elif takes and (takes == "any" or text.startswith(">")):
            out[-1] += f"\n\n{text}"
            takes = ">"
        else:
            takes = ""
    return out


def builds(project: str, changes: list[Step], runs: list[dict], worklogs: list[dict]) -> list[Thing]:
    """Each ticket that reached review, or was done with no review, as one thing."""
    by_slug: dict[str, list[Step]] = defaultdict(list)
    for step in changes:
        by_slug[step.slug].append(step)
    return [thing for slug, told in by_slug.items() if (thing := build(project, slug, told, runs, worklogs))]


def build(project: str, slug: str, told: list[Step], runs: list[dict], worklogs: list[dict]) -> Thing | None:
    ends, words, sent, status = [], [], [], ""  # `sent` holds how each round went back, empty for one that did not
    for step in told:
        if step.status == "review" and status != "review" or step.status == "done" and status not in ("review", "done"):
            ends.append(step.at)
            words.append([])
            sent.append("")
        elif step.status in ("claimed", "open") and status in ("review", "done"):
            sent[-1] = "redone" if step.status == "open" else "amended"
        if ends:
            words[-1] += step.words
        status = "dropped" if step.gone and status != "done" else step.status or status
    if not ends:
        return None
    spoke = any(words)
    became = {"done": "took" if spoke else "landed", "review": "waiting", "dropped": "dropped"}.get(status, "sent back")
    missing, rounds, before = [], [], datetime.min.replace(tzinfo=UTC)
    works = [run for run in runs if run["site"] == "worker" and run["ticket"] == slug and run["repo"] == project]
    sent[-1] = sent[-1] or {"took": "accepted", "landed": "accepted", "dropped": "dropped"}.get(became, "")
    for end, said, came_to in zip(ends, words, sent, strict=True):
        worker = next((run for run in reversed(works) if before < moment(run["at"]) <= end), None)
        started = next((one for one in reversed(worklogs) if one["slug"] == slug and before < one["at"] <= end), {})
        if worker is None and not started:
            missing.append(NO_WORKER)
        model, effort = (named(worker["model"], worker["ran"]), worker["effort"]) if worker else (named(started.get("model", "")), started.get("effort", ""))
        mx = (worker or {}).get("mx") or {}
        version = mx.get("version") or started.get("mx", "")
        missing += [NO_MX] * (not version)
        rounds.append(Round(stamp(end), model, effort, version, mx.get("skills", ""), tuple(said), came_to in ("amended", "redone"),
                            came_to=came_to, by=came_to and ("user" if said else "agent")))
        before = end
    readers = readers_of([run for run in runs if run["site"] == "review" and run["ticket"] == slug])  # of its listed repos too
    missing += [NO_READER] * (not readers)
    return Thing("build", slug, project, became, tuple(rounds), readers, tuple(dict.fromkeys(missing)), tried_by(works))


def with_tickets(runs: list[dict], ran_in: dict[str, str]) -> list[dict]:
    """The runs, each review that names no ticket given the one it was for: the one whose worktree its transcript's
    directory is named after, else the one another review of the same range was for. `ran_in` is those directories' names
    by session."""
    slugs = sorted({run["ticket"] for run in runs if run["site"] == "worker" and run["ticket"]}, key=len, reverse=True)

    def by_directory(run: dict) -> str:
        name = ran_in.get(run["session"] or "", "") + "-"
        return next((slug for slug in slugs if f"-{slug}-" in name), "")

    known = [run | {"ticket": by_directory(run)} if run["site"] == "review" and not run["ticket"] else run for run in runs]
    ranges = {run["range"]: run["ticket"] for run in known if run["site"] == "review" and run["ticket"] and run.get("range")}
    return [run | {"ticket": ranges.get(run.get("range"), "")} if run["site"] == "review" and not run["ticket"] else run for run in known]


STARTED = re.compile(r"^(\S+Z) runner: started (\S+) on (\S+) at (\S+) effort with .* and mx (\S+) \(", re.MULTILINE)


def started_in(text: str) -> list[dict]:
    """The worker's start its worklog opens with."""
    return [{"at": moment(at), "slug": slug, "model": model, "effort": effort, "mx": mx} for at, slug, model, effort, mx in STARTED.findall(text)]


# ---- what it adds up to -----------------------------------------------------


def by(things: list[Thing], what: By) -> dict[str, list[Thing]]:
    """The things a word of theirs or a landing settled a round of, by who or what made their first round."""
    def of(thing: Thing) -> str:
        if what == "reader":
            return ", ".join(sorted({f"{r.model} {r.effort}".strip() for r in thing.readers})) or "nobody"
        return thing.kind if what == "kind" else getattr(thing.rounds[0], what)

    groups: dict[str, list[Thing]] = defaultdict(list)
    for thing in things:
        if settled(thing):
            groups[of(thing) or "not on record"].append(thing)
    return dict(sorted(groups.items(), key=lambda g: -len(g[1])))


def settled(thing: Thing) -> bool:
    """Whether a word of theirs or a landing settled a round of it."""
    return thing.became in ("took", "landed", "dropped") or back(thing)


def back(thing: Thing) -> bool:
    """Whether they sent it back: an agent sends a build back too, and then no word of theirs is on that round."""
    return any(r.sent_back and r.words for r in thing.rounds)


def remarks(things: list[Thing]) -> list[int]:
    """How many remarks of theirs each thing got over its rounds, of those they were counted on."""
    return [sum(r.remarks for r in t.rounds) for t in things if None not in [r.remarks for r in t.rounds]]


def wilson(hits: int, n: int) -> tuple[float, float]:
    """The 95% interval of a share, which holds for few cases and for none or all of them."""
    z = 1.96
    middle, reach = hits / n + z * z / (2 * n), z * ((hits / n * (1 - hits / n) + z * z / (4 * n)) / n) ** 0.5
    return max(0.0, (middle - reach) / (1 + z * z / n)), min(1.0, (middle + reach) / (1 + z * z / n))


def by_chance(a: list[float], b: list[float], shuffles: int = 10_000) -> float:
    """How often two groups of these sizes differ by as much in their means where the grouping says nothing: a
    permutation test, which leans on no shape of the numbers and holds for few of them."""
    apart, both, draw = abs(mean(a) - mean(b)) - 1e-9, [*a, *b], random.Random(0)
    hits = 0
    for _ in range(shuffles):
        draw.shuffle(both)
        hits += abs(mean(both[:len(a)]) - mean(both[len(a):])) >= apart
    return (hits + 1) / (shuffles + 1)


def told(things: list[Thing], what: By) -> str:
    groups = by(things, what)
    rows = [("made by " + what if what in ("model", "effort", "mx", "skills") else what, "things", "rounds", "user's remarks", "user sent back", "95%", "took")]
    for name, held in groups.items():
        n, sent, took = len(held), sum(map(back, held)), sum(t.became in ("took", "landed") for t in held)
        low, high = wilson(sent, n)
        counts = remarks(held)
        rows.append((name, str(n), f"{mean(len(t.rounds) for t in held):.2f}", f"{mean(counts):.2f}" if counts else "-", f"{sent / n:.0%}", f"{low:.0%}-{high:.0%}", f"{took / n:.0%}"))
    first, *others = [max(map(len, column)) for column in zip(*rows, strict=True)]
    lines = ["  ".join([name.ljust(first), *(cell.rjust(width) for cell, width in zip(cells, others, strict=True))]) for name, *cells in rows]
    known = [(name, held) for name, held in groups.items() if name != "not on record"][:2]
    if len(known) == 2:
        (one, a), (other, b) = known
        lines += ["", f"{one} and {other}: by chance alone, rounds would differ this much in {by_chance([len(t.rounds) for t in a], [len(t.rounds) for t in b]):.0%} "
                      f"of cases, and the share the user sent back in {by_chance([float(back(t)) for t in a], [float(back(t)) for t in b]):.0%}"]
    return "\n".join(lines)


def counted(things: list[Thing]) -> str:
    out = []
    for kind in ("page", "prototype", "build"):
        if held := [t for t in things if t.kind == kind]:
            became = ", ".join(f"{n} {name or 'unread'}" for name, n in Counter(t.became for t in held).most_common())
            out.append(f"{len(held)} {kind}s: {became}")
            out += [f"  {n} with {why}" for why, n in Counter(why for t in held for why in t.missing).most_common()]
    return "\n".join(out)


# ---- names ------------------------------------------------------------------


def named(model: str, ran: Iterable[str] = ()) -> str:
    """One name for a model, whether a status line, an alias or an id gives it: `opus 5.6`."""
    full = model if re.search(r"\d", model) else next((one for one in ran if one and model in one), model)
    words = re.sub(r"\[.*?\]", "", full.lower()).removeprefix("claude-").replace("-", " ").strip()
    return re.sub(r"(?<=\d) (?=\d+\b)", ".", words)


def page_of(path: Path) -> str:
    """The page a path names, empty for a file that is none an agent made."""
    return page_name(path) if made_page(path) else ""


def checkout_of(path: str, page: str) -> str:
    """The name of the directory whose agent repo holds the page at the path; empty for a page in none."""
    return Path(path.removesuffix(page)).name if page.startswith("agent/") else ""


def project_of(checkout: str, projects: Iterable[str]) -> str:
    """The project a checkout is of, a worktree's directory being named after its project and its ticket."""
    return max((one for one in projects if one and f"{checkout}-".startswith(f"{one}-")), key=len, default=checkout)


def ticket_of(page: str) -> str:
    """The ticket whose directory the page is in; empty for a session's own page."""
    m = re.match(r"agent/(?:show|prototypes)/([^/]+)/", page)
    return m[1] if m else ""


def moment(at: str) -> datetime:
    return datetime.fromisoformat(at).astimezone(UTC)


def stamp(at: datetime) -> str:
    return at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


if __name__ == "__main__":  # pragma: no cover: run by its path, which the same check holds
    main()
