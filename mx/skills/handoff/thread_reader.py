#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.14"
# dependencies = ["tyro", "pyyaml", "markdown-it-py[linkify]"]
# ///
"""File a ticket for each thread the user raised in a context that has no home as its handoff is picked up.

A model (READER.md is its system prompt) reads what the user typed in the context, the last thing the agent wrote before each
of those messages, the turn records of its session page, with under each answer line the question it answers, the handoff, and the tracker of every project the context touched: where it worked, and the paths its tool
calls name. Of a ticket it sees the title and the opening of the brief, of the rest of a tracker the titles.

Each thread it names becomes an open ticket in the tracker it belongs to, with the user's words, a priority and the reason for
it. Until somebody has looked whether the ticket should be there, the tracker lets nobody claim it (`tracker new --unchecked`).
Nothing of the user's work for an employer goes into another project's tracker. A context that ran at an employer's gets
tickets in the employer's projects alone. In any other, a thread is held back where the model takes it for that work or is in
doubt, or where the ticket as it would be written says so by what the user declares (`employers.py`).
A thread that gets no ticket is kept with the reason.
What was found goes to stdout and into the context's directory (`found_threads.py`), from which the
page of each context that picked the handoff up shows it, and those pages are rendered again.

`pickup.py` starts it, once for a context. A reading that fails files nothing, exits 1 and can be run again; a context whose
reading succeeded is refused.

Examples:

    thread_reader.py ~/session-pages/46944b2a-c996-4889-b308-48c1d884a675 ~/lamp/agent 3f2a91c handoffs/2026-10-06-ledger.md
"""

import json
import os
import re
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import tyro

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / beside) for beside in ("skills/session-page", "skills/tracker", "adapters")]
import employers  # noqa: E402
import found_threads  # noqa: E402
from agent_repo import TICKETS, tickets_at  # noqa: E402
from base_harness import by_context, homes, read_transcript, transcript_of  # noqa: E402
from earlier import OWN  # noqa: E402
from found_threads import THREADS, Thread  # noqa: E402
from session_dir import SESSIONS, pages_directory  # noqa: E402
from session_page import ANSWER_LINE, PAGE, Question, RecordError, ToDo, goes_on_in, numbered, read_turn, said, written_at  # noqa: E402

INSTRUCTIONS = Path(__file__).with_name("READER.md")
MODEL_RUNS = Path(__file__).resolve().parents[1] / "model-runs" / "model-runs"
TRACKER = Path(__file__).resolve().parents[1] / "tracker" / "tracker.py"
MODEL = "claude-sonnet-5-6"  # of the five tried in agent/prototypes/what-a-handoff-has-to-carry/ANSWER.md, in the agent repo
TIMEOUT_S = 300
REPLY = 1200  # characters of what the agent wrote before each message
OPENING = 260  # characters of a ticket's brief
RETIRED_DAYS = 40  # how long a ticket that left its tracker is still listed
PICKED_UP = "Continue from "  # what the line a pickup starts on opens with, which no user worded
QUOTED = re.compile(r'"[^"\n]+"|“[^”]+”|^>.*', re.M)
WORD = re.compile(r"\w+")
OPENING_FILES = """
In the directory you run in, each tracker's files lie whole under its name (`<tracker>/tickets/<slug>.md`, `decisions/`, `research/`), and `replies.md` holds all the agent wrote.
Before you name a thread, open the tickets that come closest to it and search the replies for it, and leave out a thread that has a home there or was finished.
"""
GAP = 4  # words the model may leave out of a quote in one place, as many as "um, like, you know": a clause is longer. In all it may leave out half as many as it keeps, or a few words picked from a message would pass
NAMED = re.compile(r"(?<![\w.~/-])(?:~|/)[\w.@+/-]*[\w@+/-]")  # an absolute path in a text, short of the full stop of its sentence
DOUBTS = {"yes": "the model takes it for that", "unsure": "the model is in doubt", "no": ""}  # by what the model says of a thread and that work
HOME = re.compile(r"\$HOME(?=/)|\$\{HOME\}(?=/)")


@dataclass(frozen=True)
class Way:
    """How a session is read. `tools/thread_reader_check.py` holds other ways against this one."""

    effort: str = "low"
    records: bool = True  # whether the model is given the turn records, and the question under each answer line
    opens: bool = False  # whether it may open the trackers' files and the agent's replies whole


@dataclass(frozen=True)
class Handoff:
    repo: Path  # the agent repo that holds it
    name: str  # its path in the agent repo
    text: str


@dataclass(frozen=True)
class Tracker:
    texts: dict[str, str]  # each ticket, ADR and research note, by its path in the agent repo
    left: list[str]  # the slugs of the tickets that left it of late


@dataclass(frozen=True)
class Record:
    """A turn record of the session's page."""

    at: datetime
    name: str
    text: str
    items: tuple[Question | ToDo, ...]  # what it asks of the user; empty where it does not parse


@dataclass(frozen=True)
class Found:
    """What the model made of a session."""

    session: str
    handoff: Handoff
    threads: list[dict]  # as READER.md lists their fields
    them: list[employers.Employer]
    ran_at: str  # what says that the session ran at an employer's; empty where it did not
    projects: dict[str, Path]  # each agent repo it was shown, by the name it was shown under
    held: dict[str, set[str]]  # the name of each ticket, ADR and research note there, and of each ticket that left, by that name
    unread: dict[str, str]  # why it was not shown a project's, by that name
    typed: list[tuple[datetime, str]]  # what the user typed
    cost: float


@dataclass(frozen=True)
class Ticket:
    """One as `tracker` is told to file it."""

    repo: Path  # the agent repo it goes into
    args: tuple[str, ...]
    brief: str


@dataclass(frozen=True)
class Args:
    directory: Annotated[Path, tyro.conf.Positional]
    """The directory of the session that wrote the handoff, which holds its page and is named by its id."""
    repo: Annotated[Path, tyro.conf.Positional]
    """The agent repo that holds the handoff."""
    commit: Annotated[str, tyro.conf.Positional]
    """A commit of it that has the handoff."""
    name: Annotated[str, tyro.conf.Positional]
    """The handoff's path in it."""


def main() -> None:
    args = tyro.cli(Args, description=__doc__)
    print(read_and_file(args.directory, args.repo, args.commit, args.name))


def read_and_file(directory: Path, repo: Path, commit: str, name: str) -> str:
    """What was made of the session's threads, as the session that picked the handoff up reads it."""
    session = directory.name
    before = found_threads.read(directory)
    if before and before.ended and not before.failed:
        sys.exit(f"thread_reader.py: session {session} was read already: {directory / THREADS}")
    try:
        found = read_session_of(session, handoff_at(repo, commit, name), time.time())
    except Exception as e:  # whatever went wrong is said where the user and the agent look
        found_threads.write(directory, [], failed=str(e) or repr(e))
        shown_again(directory)
        sys.exit(f"thread_reader.py: the threads of session {session} were not read: {e}")
    kept = [filed(t, found) for t in found.threads]
    found_threads.write(directory, kept)
    shown_again(directory)
    return told(kept, found.unread)


def shown_again(directory: Path) -> None:
    from pickup import render

    for there in goes_on_in(directory).values():
        if (there / PAGE).exists():  # one with no page yet gets it as its first turn ends
            render(there)


# ---- what the model is given -----------------------------------------------------


def read_session_of(session: str, handoff: Handoff, at: float, way: Way = Way()) -> Found:
    """What the model finds in the session as it stood at the time `at`, the trackers read as they stood then too."""
    home, transcript = next(((home, t) for home in homes() if (t := transcript_of(home, session))), (None, None))
    if transcript is None:
        raise RuntimeError(f"no transcript of {session} on this host")
    them = employers.employers()
    entries = [e for e in read_transcript(transcript) if "timestamp" not in e or datetime.fromisoformat(e["timestamp"]).timestamp() <= at]
    typed = typed_in(entries)
    projects, trackers, unread = named_apart([handoff.repo, *touched(entries)]), {}, {}
    for name, repo in projects.items():
        try:
            trackers[name] = tracker_of(repo, int(at))
        except Exception as e:  # it costs the reading no other project
            unread[name] = str(e)
    replied = replies(entries)
    lines = conversation(talk(typed, replied), records_of(session, home, projects.values(), entries, at) if way.records else [])
    given = "\n\n".join([*(tracker_text(*t) for t in trackers.items()), f"<handoff>\n{handoff.text.strip()}\n</handoff>", "<messages>\n" + "\n\n".join(lines) + "\n</messages>"])
    whole = {f"{name}/{f}": text for name, t in trackers.items() for f, text in t.texts.items()} | {"replies.md": "\n\n".join(f"[{at:%Y-%m-%dT%H:%M}] {text}" for at, text in replied)}
    answer, cost = ask(given, list(trackers), way.effort, whole if way.opens else {})
    ran_at = employers.ran_at(them, home, next(iter(worked_in(entries)), ""))
    held = {name: {*map(name_of, t.texts), *t.left} for name, t in trackers.items()}
    return Found(session, handoff, answer["threads"], them, ran_at, {name: projects[name] for name in trackers}, held, unread, typed, cost)


def handoff_at(repo: Path, commit: str, name: str) -> Handoff:
    return Handoff(repo, name, git(repo, "show", f"{commit}:{name}"))


def typed_in(entries: list[dict]) -> list[tuple[datetime, str]]:
    """What the user typed, short of the base harness's own commands and the line that picked a handoff up."""
    return [(at, text) for at, text in said(entries) if not OWN.match(text) and not text.startswith(PICKED_UP)]


def replies(entries: list[dict]) -> list[tuple[datetime, str]]:
    return [(datetime.fromisoformat(e["timestamp"]), b["text"].strip()) for e in entries
            if e.get("type") == "assistant" and not e.get("isSidechain") and "timestamp" in e
            for b in e["message"].get("content") or [] if isinstance(b, dict) and b.get("type") == "text" and b["text"].strip()]


def talk(typed: list[tuple[datetime, str]], replied: list[tuple[datetime, str]]) -> list[tuple[datetime, str, str]]:
    """The user's messages, each after the last thing the agent wrote before it, and the last thing it wrote at all."""
    lines = sorted([(at, "USER", text) for at, text in typed] + [(at, "AGENT", text) for at, text in replied], key=lambda line: line[0])
    return [line for line, (_, then, _) in zip(lines, [*lines[1:], (None, "USER", "")]) if "USER" in (line[1], then)]


def records_of(session: str, home: Path, repos: Iterable[Path], entries: list[dict], at: float) -> list[Record]:
    """The records of the session's page written by the time `at`, wherever its directory is: with an account, or in an agent repo it ended in."""
    places = [pages_directory(place, session) for place in (home, *homes())] + [repo / SESSIONS.name / session for repo in repos]
    directory = next((place for place in places if numbered(place / "turns")), None)
    records = [record_at(path, entries) for path in numbered(directory / "turns")] if directory else []
    return [record for record in records if record.at.timestamp() <= at]


def record_at(path: Path, entries: list[dict]) -> Record:
    try:
        turn = read_turn(path)
    except RecordError:  # its text can be read all the same
        return Record(datetime.fromtimestamp(path.stat().st_mtime, UTC), path.stem, path.read_text().strip(), ())
    # an older record has no stamp of its own, and one in an agent repo the time of the checkout
    told = [when for when in (turn.written, written_at(entries, path.parents[1], [turn]).get(turn.number)) if when]
    return Record(min(told, default=datetime.fromtimestamp(path.stat().st_mtime, UTC)), path.stem, path.read_text().strip(),
                  tuple(item for item in (*turn.questions, *turn.todos) if isinstance(item, Question | ToDo)))


def conversation(said: list[tuple[datetime, str, str]], records: list[Record]) -> list[str]:
    """What was said and the records, as they came."""
    asked = {item.tag: item for record in records for item in record.items}
    lines = [(line[0], shown(line, asked)) for line in said] + [(r.at, f'<record turn="{r.name}" written="{r.at:%Y-%m-%dT%H:%M}">\n{r.text}\n</record>') for r in records]
    return [text for _, text in sorted(lines, key=lambda line: line[0])]


def beside(text: str, asked: dict[str, Question | ToDo]) -> str:
    """The user's message with the question or the to-do under each line that answers one."""
    return "\n".join(f"{line}\n  [{answered(asked[found[1]], found[2])}]" if (found := ANSWER_LINE.match(line)) and found[1] in asked else line for line in text.split("\n"))


def answered(item: Question | ToDo, answer: str) -> str:
    """The item as it was asked, with the option the answer picks, or all of them where it picks none."""
    options = item.options if isinstance(item, Question) else ()
    picked = [o for o in options if o.letter == answer.partition(",")[0].strip()]
    return line(" ".join([f"{item.tag} is: {item.headline} {item.detail}", *(f"({o.letter}) {o.text}" for o in picked or options)]))


def shown(line: tuple[datetime, str, str], asked: dict[str, Question | ToDo]) -> str:
    at, who, text = line
    return f"[{at:%Y-%m-%dT%H:%M}] {who}: {beside(text, asked) if who == 'USER' else text[:REPLY] + ' […]' if len(text) > REPLY else text}"


def touched(entries: list[dict]) -> list[Path]:
    """The agent repo of each project the session worked in or named a path of in a tool call, in the order it came to them."""
    tops = dict.fromkeys(top for path in (*worked_in(entries), *paths_in(calls_in(entries))) if (top := project_top(path)))
    return list(dict.fromkeys(tickets.parent for top in tops if (tickets := tickets_at(top))))


def worked_in(entries: list[dict]) -> list[str]:
    return list(dict.fromkeys(e["cwd"] for e in entries if isinstance(e.get("cwd"), str) and os.path.isabs(e["cwd"])))


def calls_in(entries: list[dict]) -> list[str]:
    """The path or the command of each tool call, whatever else these hold."""
    contents = [m["content"] for e in entries if e.get("type") == "assistant" and isinstance(m := e.get("message"), dict) and isinstance(m.get("content"), list)]
    inputs = [block["input"] for content in contents for block in content if isinstance(block, dict) and isinstance(block.get("input"), dict)]
    return [str(given[key]) for given in inputs for key in ("file_path", "path", "command") if key in given]


def paths_in(texts: Iterable[str]) -> list[str]:
    """Each absolute path the texts name, wherever it leads."""
    # what a text names can be no path (`~` and a user who is not there, a name too long, a closed place), where pathlib raises and `os.path` answers
    named = (os.path.expanduser(path) for text in texts for path in NAMED.findall(HOME.sub("~", text)))
    return list(dict.fromkeys(filter(os.path.isabs, named)))


def project_top(path: str) -> Path | None:
    """The nearest directory at or above `path` that is a checkout or holds a tracker."""
    return next((d for d in (Path(path), *Path(path).parents) if os.path.exists(d / ".git") or os.path.isdir(d / TICKETS)), None)


def named_apart(repos: Iterable[Path]) -> dict[str, Path]:
    names: dict[str, Path] = {}
    for repo in dict.fromkeys(r.resolve() for r in repos):
        name = repo.parent.name.lstrip(".")
        names[str(repo.parent) if name in names else name] = repo
    return names


def tracker_of(repo: Path, at: int) -> Tracker:
    commit = git(repo, "rev-list", "-1", f"--before={at}", "HEAD").strip()
    if not commit:
        return Tracker({}, [])
    held = [f for f in git(repo, "ls-tree", "-r", "--name-only", commit, "--", "tickets", "decisions", "research").splitlines()
            if f.endswith(".md") and f.count("/") <= 2]
    texts = dict(zip(held, blobs(repo, [f"{commit}:{f}" for f in held]), strict=True))
    gone = git(repo, "log", commit, f"--since={at - RETIRED_DAYS * 86400}", "--diff-filter=D", "--name-only", "--no-renames", "--format=", "--", "tickets")
    return Tracker(texts, sorted({name_of(f) for f in gone.splitlines() if f.endswith(".md") and f not in texts}))


def name_of(file: str) -> str:
    return Path(file).stem


def tracker_text(name: str, tracker: Tracker) -> str:
    return "\n".join([
        f'<tracker name="{name}">', "## Tickets", *(ticket_line(f, text) for f, text in tracker.texts.items() if f.startswith("tickets/")),
        "## Tickets finished or dropped before", ", ".join(tracker.left),
        "## ADRs and research", *(f"- {f}: {heading(text)}" for f, text in tracker.texts.items() if not f.startswith("tickets/")), "</tracker>"])


def ticket_line(file: str, text: str) -> str:
    status = (re.search(r"^status:\s*(\S+)", text, re.M) or [0, "?"])[1]
    brief = re.search(r"^## (?:Brief|What|Problem)\b.*?\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    opening = " ".join((brief[1] if brief else re.sub(r"\A---.*?^---|^# .*?$", "", text, flags=re.S | re.M)).split())
    slug, title = name_of(file), heading(text)
    return f"- {slug} ({status}): {'' if slug_of(title).startswith(slug) else f'{title}. '}{opening[:OPENING]}"


def heading(text: str) -> str:
    return (re.search(r"^# (.+)", text, re.M) or [0, ""])[1]


def blobs(repo: Path, names: list[str]) -> Iterator[str]:
    out = subprocess.run(["git", "-C", str(repo), "cat-file", "--batch"], input="\n".join(names).encode(), capture_output=True, check=True).stdout
    at = 0
    for _ in names:
        end = out.index(b"\n", at)
        size = int(out[at:end].split()[-1])
        yield out[end + 1:end + 1 + size].decode(errors="replace")
        at = end + size + 2


def git(repo: Path, *args: str) -> str:
    done = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, errors="replace")
    if done.returncode:
        raise RuntimeError(f"git {args[0]} in {repo}: {done.stderr.strip()}")
    return done.stdout


# ---- the model -------------------------------------------------------------------


def ask(given: str, projects: list[str], effort: str, opens: dict[str, str]) -> tuple[dict, float]:
    """`opens` holds the texts the model may open, by the path it finds each under."""
    about = ("--site", "thread-reader", "--kind", "understand", "--because", "first")
    if not opens:
        return answer_to(given, INSTRUCTIONS.read_text(), schema(projects), *about, effort=effort)
    with tempfile.TemporaryDirectory(prefix="thread-reader-") as held:
        for name, text in opens.items():
            path = Path(held, name.lstrip("/"))
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, errors="replace")
        return answer_to(given, INSTRUCTIONS.read_text() + OPENING_FILES, schema(projects), *about, effort=effort, reads=held)


def answer_to(given: str, instructions: str, shape: dict, *about: str, effort: str = Way.effort, reads: str = "") -> tuple[dict, float]:
    """What the model answers, and what that cost in USD. `about` tells `model-runs` what the run is, `reads` is the one directory it may read."""
    may = ("--inherit", "nothing", "--no-hooks", "--reads", reads) if reads else ("--bare",)
    done = subprocess.run(
        [str(MODEL_RUNS), "run", *about, "--model", MODEL, "--effort", effort, *may, "--apart", "--unsaved", "--short-cache",
         "--timeout", str(TIMEOUT_S), "--json", "--schema", json.dumps(shape), "--system-prompt", instructions],
        input=given, capture_output=True, text=True, errors="replace", cwd=reads or None)  # half a character, as a cut string ends in, is one no pipe takes
    if done.returncode:
        raise RuntimeError(f"{MODEL} exited {done.returncode}: {(done.stderr.strip() or done.stdout.strip())[-500:]}")
    result = json.loads(done.stdout)
    if not (answer := result.get("structured_output")):
        raise RuntimeError(f"{MODEL} gave no answer in the shape asked for: {str(result.get('result'))[:300]}")
    return answer, result.get("total_cost_usd") or 0


def schema(projects: list[str]) -> dict:
    text = {"type": "string"}
    thread = {"thread": text, "words": text, "why": text, "employers_work": {"type": "string", "enum": list(DOUBTS)}, "nearest": {"type": ["string", "null"]}, "why_not": text,
              "tracker": {"type": "string", "enum": projects}, "title": text, "priority": {"type": "integer", "minimum": 1, "maximum": 5},
              "why_priority": text, "size": {"type": "string", "enum": ["XS", "S", "M", "L"]}}
    return {"type": "object", "required": ["threads"], "properties": {
        "threads": {"type": "array", "items": {"type": "object", "required": list(thread), "properties": thread}}}}


# ---- what becomes of a thread ----------------------------------------------------


def filed(thread: dict, found: Found) -> Thread:
    """The thread with the ticket made for it, or with why it got none."""
    title, (words, _) = line(thread["title"]), quoted(thread["words"], found)
    if not words:
        return Thread(title, line(thread["words"]), note="the user typed no such words, nor does the handoff quote them")
    ticket = ticket_for(thread, found)
    if why := held_back(thread, found, ticket):
        return Thread(title, words, note=f"it touches your employer's work ({why}), which goes into no other tracker")
    try:
        path = file(ticket)
    except (RuntimeError, OSError) as e:
        return Thread(title, words, note=str(e))
    return Thread(title, words, path, f"priority {thread['priority']}: {line(thread['why_priority'])}")


def held_back(thread: dict, found: Found, ticket: Ticket) -> str:
    """What says that the ticket would carry something of the user's work for an employer into another project; empty where nothing does."""
    if employers.owns(found.them, ticket.repo):
        return ""
    texts = [*ticket.args, ticket.brief]
    return found.ran_at or DOUBTS[thread["employers_work"]] or near_theirs(thread["nearest"], found) or employers.named(found.them, paths_in(texts), texts)


def near_theirs(nearest: str | None, found: Found) -> str:
    """A ticket's name tells of the employer's work even where it holds none of the declared words."""
    owned = {employers.owns(found.them, found.projects[name]) for name, held in found.held.items() if nearest and name_of(nearest) in held}
    return "its nearest ticket is the employer's" if owned == {True} else ""


def quoted(words: str, found: Found) -> tuple[str, datetime | None]:
    """The words as the user typed them, and when, or as the handoff has them in quotes; empty where neither holds them."""
    for told in ([(text, at) for at, text in found.typed], [(text.strip('"“”>'), None) for text in QUOTED.findall(found.handoff.text)]):
        if held := [(quote, at) for text, at in told if (quote := stretch(words, text))]:
            return min(held, key=lambda q: len(WORD.findall(q[0])))
    return "", None


def stretch(words: str, text: str) -> str:
    """The shortest stretch of the text that holds the words in their order and little beside them (`GAP`), as it stands there.

    The model leaves out filling and doubled words as it copies what the user dictated.
    Whatever it leaves out stands in the stretch again, a "not" too."""
    there, kept = list(WORD.finditer(text)), WORD.findall(words.lower())
    spans = {n: n for n, word in enumerate(there) if word[0].lower() == kept[0]} if kept else {}  # where the words so far can end: where they then begin
    for wanted in kept[1:]:
        spans = {n: max(begins) for n, word in enumerate(there) if word[0].lower() == wanted and (begins := [spans[b] for b in range(n - 1 - GAP, n) if b in spans])}
    end, begin = min(spans.items(), key=lambda s: s[0] - s[1], default=(0, 0))
    if not spans or end - begin + 1 - len(kept) > len(kept) // 2:
        return ""
    # from space to space, since a path loses its `~/` otherwise and a question its mark
    return " ".join(part[0] for part in re.finditer(r"\S+", text) if part.end() > there[begin].start() and part.start() < there[end].end())


def brief(thread: dict, found: Found) -> str:
    words, at = quoted(thread["words"], found)
    on = f"{at.astimezone():%Y-%m-%d}, " if at else ""
    near = f"\nThe nearest ticket then was `{thread['nearest']}`: {line(thread['why_not'])}" if thread["nearest"] else ""
    return (f"{line(thread['thread'])}\n"
            f"The user, {on}{called(found.session)}: \"{words}\"\n"
            f"Priority {thread['priority']}: {line(thread['why_priority'])}\n\n"
            f"The thread reader filed it, without asking the user, as the handoff `{Path(found.handoff.name).stem}` was picked up: {line(thread['why'])}{near}\n")


def called(context: str) -> str:
    """The context by its own id, which its transcript is found by, after what the user calls its session."""
    record = by_context(context)
    return f"{'session ' + record['code'] + ', ' if record else ''}context {context[:8]}"


def ticket_for(thread: dict, found: Found) -> Ticket:
    title = line(thread["title"])
    return Ticket(found.projects[thread["tracker"]], (
        "new", slug_of(title), "--status", "open", "--unchecked", "--priority", str(thread["priority"]), "--size", thread["size"], "--title", title, "--brief", "-"), brief(thread, found))


def file(ticket: Ticket) -> str:
    project = ticket.repo.parent
    done = subprocess.run([str(TRACKER), *ticket.args], cwd=project, input=ticket.brief, capture_output=True, text=True)
    if done.returncode:
        raise RuntimeError(f"`tracker new {ticket.args[1]}` in {project}: {(done.stderr.strip() or done.stdout.strip())[-300:]}")
    return done.stdout.strip().splitlines()[-1]


def slug_of(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", re.sub(r"['’`]", "", title.lower())).strip("-")


def line(text: str) -> str:
    return " ".join(text.split())


def told(kept: list[Thread], unread: dict[str, str]) -> str:
    """What the context that picked the handoff up reads of it."""
    tickets, without = [t for t in kept if t.ticket], [t for t in kept if not t.ticket]
    parts = [] if kept else ["The context before left no thread of the user's without a home."]
    if tickets:
        parts.append("\n".join(["Filed, each a thread the user raised in the context before that had no home:", "", *(f"- {Path(t.ticket).stem}, in {Path(t.ticket).parents[2]}" for t in tickets), "",
                                "Read each ticket. Where its thread is finished or has a home, take the ticket out, in the project it is in, with "
                                "`tracker drop <slug> --message \"drop <slug>: <why>\"`: this session's page shows the user that reason. "
                                "Else correct a title, brief or priority that is wrong, take out the line that opens with `Unchecked:`, and commit the file: "
                                "while that line stands, nobody can claim the ticket."]))
    if without:
        parts.append("\n".join(["Named, and not filed:", "", *(f"- {t.title}: \"{t.words}\" ({t.note})" for t in without), "",
                                "Give each its home (`/mx:tracker`), unless the reason stands."]))
    if unread:
        parts.append("\n".join(["Trackers that could not be read, so that a thread may have its home there and none was filed there:", "", *(f"- {name}: {why}" for name, why in unread.items())]))
    return "\n\n".join(parts)


if __name__ == "__main__":
    main()
