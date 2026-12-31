#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.14"
# dependencies = ["tyro", "pyyaml", "markdown-it-py[linkify]"]
# ///
"""File a ticket for each thread the user raised in a context that has no home as its handoff is picked up.

A model (READER.md is its system prompt) reads what the user typed in the context, the last thing the agent wrote before each
of those messages, the turn records of its session page, the handoff, each older handoff that one names, and the tracker of
every project the context touched: where it worked, the paths its tool calls name, and the paths the older handoffs name. Under each line that answers a question or a to-do of the page stands that item.
Of a ticket it sees the title and the opening of the brief, of the rest of a tracker the titles.
An older handoff is one of the same agent repo, read from git where it was picked up already. What it names in turn is not read.
A thread from there is quoted in that handoff's words where it has none of the user's, and the ticket says so.

Each thread it names becomes an open ticket in the tracker it belongs to, with the user's words, a priority and the reason for
it. Until somebody has looked whether the ticket should be there, the tracker lets nobody claim it (`tracker new --unchecked`).
Nothing of the user's work for an employer goes into another project's tracker. A context that ran in an employer's directory, or
on an employer's account in one that is gone or not known, gets tickets in the employer's projects alone. In any other, a thread is held back where the model takes it for that work or is in
doubt, or where the ticket as it would be written says so by what the user declares (`employers.py`). An older handoff whose
context ran at an employer's by that rule is not read, unless the agent repo is the employer's too.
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
import time
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, NamedTuple

import tyro

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / beside) for beside in ("skills/session-page", "skills/tracker", "adapters")]
import agent_repo  # noqa: E402
import employers  # noqa: E402
import found_threads  # noqa: E402
from agent_repo import TICKETS, tickets_at  # noqa: E402
from base_harness import by_context, homes, read_transcript, transcript_of  # noqa: E402
from earlier import OWN  # noqa: E402
from found_threads import THREADS, Thread  # noqa: E402
from session_dir import SESSIONS, pages_directory  # noqa: E402
from session_page import ANSWER_LINE, PAGE, Question, RecordError, ToDo, goes_on_in, numbered, read_turn, said, writes  # noqa: E402

INSTRUCTIONS = Path(__file__).with_name("READER.md")
MODEL_RUNS = Path(__file__).resolve().parents[1] / "model-runs" / "model-runs"
TRACKER = Path(__file__).resolve().parents[1] / "tracker" / "tracker.py"
MODEL, EFFORT = "claude-sonnet-5-6", "low"  # of the five tried in agent/prototypes/what-a-handoff-has-to-carry/ANSWER.md, in the agent repo
TIMEOUT_S = 300
REPLY = 1200  # characters of what the agent wrote before each message
OPENING = 260  # characters of a ticket's brief
RETIRED_DAYS = 40  # how long a ticket that left its tracker is still listed
PICKED_UP = "Continue from "  # what the line a pickup starts on opens with, which no user worded
HANDOFF = re.compile(r"[\w.-]+\.md\b")  # the name of one, wherever a text has it
SESSION = re.compile(r"\A---\n(?:(?!---$).*\n)*?session: *([\w-]+)", re.M)  # the one a handoff says wrote it
QUOTED = re.compile(r'"[^"\n]+"|“[^”]+”|^>.*', re.M)
WORD = re.compile(r"\w+")
GAP = 4  # words the model may leave out of a quote in one place, as many as "um, like, you know": a clause is longer. In all it may leave out half as many as it keeps, or a few words picked from a message would pass
NAMED = re.compile(r"(?<![\w.~/-])(?:~|/)[\w.@+/-]*[\w@+/-]")  # an absolute path in a text, short of the full stop of its sentence
DOUBTS = {"yes": "the model takes it for that", "unsure": "the model is in doubt", "no": ""}  # by what the model says of a thread and that work
HOME = re.compile(r"\$HOME(?=/)|\$\{HOME\}(?=/)")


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

    called: str  # the session, as `called` names it
    handoff: Handoff
    older: list[Handoff]  # those it names
    left_out: dict[str, str]  # why one it names was not read, by its name
    threads: list[dict]  # as READER.md lists their fields
    them: list[employers.Employer]
    ran_at: str  # what says that the session ran at an employer's; empty where it did not
    projects: dict[str, Path]  # each agent repo it was shown, by the name it was shown under
    held: dict[str, set[str]]  # the name of each ticket, ADR and research note there, and of each ticket that left, by that name
    unread: dict[str, str]  # why it was not shown a project's, by that name
    typed: list[tuple[datetime, str]]  # what the user typed
    cost: float


class Quote(NamedTuple):
    words: str  # as they stand there; empty where nobody said them
    who: str = ""
    users: bool = True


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
    return told(kept, found.unread, found.left_out)


def shown_again(directory: Path) -> None:
    from pickup import render

    for there in goes_on_in(directory).values():
        if (there / PAGE).exists():  # one with no page yet gets it as its first turn ends
            render(there)


# ---- what the model is given -----------------------------------------------------


def read_session_of(session: str, handoff: Handoff, at: float) -> Found:
    """What the model finds in the session as it stood at the time `at`, the trackers read as they stood then too."""
    home, transcript = next(((home, t) for home in homes() if (t := transcript_of(home, session))), (None, None))
    if transcript is None:
        raise RuntimeError(f"no transcript of {session} on this host")
    them = employers.employers()
    entries = [e for e in read_transcript(transcript) if "timestamp" not in e or datetime.fromisoformat(e["timestamp"]).timestamp() <= at]
    typed = typed_in(entries)
    named = older_than(handoff, int(at))
    left_out = {} if employers.owns(them, handoff.repo) else {h.name: why for h in named if (why := where_it_ran(h, them))}
    older = [h for h in named if h.name not in left_out]
    projects, trackers, unread = named_apart([handoff.repo, *touched(entries), *projects_of(paths_in(h.text for h in older))]), {}, {}
    for name, repo in projects.items():
        try:
            trackers[name] = tracker_of(repo, int(at))
        except Exception as e:  # it costs the reading no other project
            unread[name] = str(e)
    lines = conversation(talk(typed, replies(entries)), records_of(session, projects.values(), entries, at))
    given = "\n\n".join([*(tracker_text(*t) for t in trackers.items()), f"<handoff>\n{handoff.text.strip()}\n</handoff>",
                         *(f'<older-handoff name="{Path(h.name).name}">\n{h.text.strip()}\n</older-handoff>' for h in older), "<messages>\n" + "\n\n".join(lines) + "\n</messages>"])
    answer, cost = ask(given, list(trackers))
    ran_at = theirs(them, home, entries)
    held = {name: {*map(name_of, t.texts), *t.left} for name, t in trackers.items()}
    return Found(called(session), handoff, older, left_out, answer["threads"], them, ran_at, {name: projects[name] for name in trackers}, held, unread, typed, cost)


def handoff_at(repo: Path, commit: str, name: str) -> Handoff:
    return Handoff(repo, name, git(repo, "show", f"{commit}:{name}"))


def older_than(handoff: Handoff, at: int) -> list[Handoff]:
    """The handoffs of the same agent repo that this one names, each as a commit last held it by the time `at`."""
    names = {*HANDOFF.findall(handoff.text)} - {Path(handoff.name).name}
    if not names or not (commit := git(handoff.repo, "rev-list", "-1", f"--before={at}", "HEAD").strip()):
        return []
    wrote: dict[str, str] = {}  # the newest commit that wrote each
    for line in git(handoff.repo, "log", commit, "--diff-filter=AM", "--format=%H", "--name-only", "--no-renames", "--", "handoffs").splitlines():
        if line.startswith("handoffs/"):
            wrote.setdefault(line, commit)
        elif line:
            commit = line
    return [handoff_at(handoff.repo, commit, name) for name, commit in sorted(wrote.items()) if Path(name).name in names]


def where_it_ran(handoff: Handoff, them: list[employers.Employer]) -> str:
    """What says that the context that wrote the handoff ran at an employer's; empty where nothing on this host does."""
    ran = ((home, t) for session in SESSION.findall(handoff.text)[:1] for home in homes() if (t := transcript_of(home, session)))
    return next((theirs(them, home, read_transcript(t)) for home, t in ran), "")


def theirs(them: list[employers.Employer], home: Path, entries: list[dict]) -> str:
    """What says that a context on the account `home` ran at an employer's; empty where nothing does.

    The first directory it worked in that is an employer's or in a project decides, a worktree by the checkout it is of.
    The account decides only where that directory is gone, as a removed worktree is, or none is named: the user's own work runs on an employer's too."""
    places = worked_in(entries)
    for place in places:
        top = project_top(place)
        if employers.owns(them, place) or top and employers.owns(them, agent_repo.main_checkout(top) or top):
            return f"its session ran in {place}"
        if top:
            return ""
        if not os.path.isdir(place):
            break
    else:
        if places:
            return ""
    return employers.ran_at(them, home, "")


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


def records_of(session: str, repos: Iterable[Path], entries: list[dict], at: float) -> list[Record]:
    """The records of the session's page written by the time `at`, wherever its directory is: with an account, or in an agent repo it ended in."""
    places = [pages_directory(home, session) for home in homes()] + [repo / SESSIONS.name / session for repo in repos]
    paths = next((found for place in places if (found := numbered(place / "turns"))), [])
    wrote = {target.name: when for when, target in sorted(writes(entries), reverse=True) if target.parts[-3:-1] == (session, "turns")}
    return [record for path in paths if (record := record_at(path, wrote.get(path.name))).at.timestamp() <= at]


def record_at(path: Path, wrote: datetime | None) -> Record:
    """The record, from its stamp or the call that `wrote` it, whichever is earlier. The file's time comes last: in an agent repo it is the checkout's."""
    try:
        turn = read_turn(path)
    except (RecordError, UnicodeDecodeError):  # its text can be read all the same
        turn = None
    at = min(filter(None, (turn and turn.written, wrote)), default=None) or datetime.fromtimestamp(path.stat().st_mtime, UTC)
    items = (*turn.questions, *turn.todos) if turn else ()
    return Record(at, path.stem, path.read_text(errors="replace").strip(), tuple(item for item in items if isinstance(item, Question | ToDo)))


def conversation(spoken: list[tuple[datetime, str, str]], records: list[Record]) -> list[str]:
    """What was said and the records, as they came, each message with what the records before it asked."""
    lines = [(said[0], shown(said, {item.tag: item for record in records if record.at < said[0] for item in record.items})) for said in spoken]
    lines += [(r.at, f'<record turn="{r.name}" written="{r.at:%Y-%m-%dT%H:%M}">\n{r.text}\n</record>') for r in records]
    return [text for _, text in sorted(lines, key=lambda line: line[0])]


def beside(text: str, asked: dict[str, Question | ToDo]) -> str:
    """The user's message with the question or the to-do under each line that answers one."""
    lines = []
    for typed in text.split("\n"):
        lines.append(typed)
        if (answer := ANSWER_LINE.match(typed)) and (item := asked.get(answer[1])):
            lines.append(f"  [{answered(item, answer[2])}]")
    return "\n".join(lines)


def answered(item: Question | ToDo, answer: str) -> str:
    """The item as it was asked, with the option the answer picks, or all of them where it picks none."""
    options = item.options if isinstance(item, Question) else ()
    picked = [o for o in options if o.letter == answer.partition(",")[0].strip()]
    return line(" ".join([f"{item.tag} is: {item.headline} {item.detail}", *(f"({o.letter}) {o.text}" for o in picked or options)]))


def shown(line: tuple[datetime, str, str], asked: dict[str, Question | ToDo]) -> str:
    at, who, text = line
    if who == "USER":
        text = beside(text, asked)
    elif len(text) > REPLY:
        text = f"{text[:REPLY]} […]"
    return f"[{at:%Y-%m-%dT%H:%M}] {who}: {text}"


def touched(entries: list[dict]) -> list[Path]:
    """The agent repo of each project the session worked in or named a path of in a tool call, in the order it came to them."""
    return projects_of([*worked_in(entries), *paths_in(calls_in(entries))])


def projects_of(paths: Iterable[str]) -> list[Path]:
    """The agent repo of each project one of the paths is in, in their order."""
    tops = dict.fromkeys(top for path in paths if (top := project_top(path)))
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


def ask(given: str, projects: list[str]) -> tuple[dict, float]:
    return answer_to(given, INSTRUCTIONS.read_text(), schema(projects), "--site", "thread-reader", "--kind", "understand", "--because", "first")


def answer_to(given: str, instructions: str, shape: dict, *about: str) -> tuple[dict, float]:
    """What the model answers, and what that cost in USD. `about` tells `model-runs` what the run is."""
    done = subprocess.run(
        [str(MODEL_RUNS), "run", *about, "--model", MODEL, "--effort", EFFORT, "--bare", "--apart", "--unsaved", "--short-cache",
         "--timeout", str(TIMEOUT_S), "--json", "--schema", json.dumps(shape), "--system-prompt", instructions],
        input=given, capture_output=True, text=True, errors="replace")  # half a character, as a cut string ends in, is one no pipe takes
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
    title, (words, who, users) = line(thread["title"]), quoted(thread["words"], found)
    if not words:
        return Thread(title, line(thread["words"]), note="the user typed no such words, nor does a handoff hold them")
    ticket = ticket_for(thread, found)
    whose = "" if users else f". {who} says it so"
    if why := held_back(thread, found, ticket):
        return Thread(title, words, note=f"it touches your employer's work ({why}), which goes into no other tracker{whose}")
    try:
        path = file(ticket)
    except (RuntimeError, OSError) as e:
        return Thread(title, words, note=f"{e}{whose}")
    return Thread(title, words, path, f"priority {thread['priority']}: {line(thread['why_priority'])}{whose}")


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


def quoted(words: str, found: Found) -> Quote:
    """The words as they stand where they were said, and by whom: by the user as they typed them, else as the handoff has them in quotes,
    else as an older one has, and else by an older one itself."""
    def quotes(handoff: Handoff) -> list[str]:
        return [text.strip('"“”>') for text in QUOTED.findall(handoff.text)]

    for told in (
        [(text, f"The user, {at.astimezone():%Y-%m-%d}, {found.called}", True) for at, text in found.typed],
        [(text, f"The user, {found.called}", True) for text in quotes(found.handoff)],
        [(text, f"The user, in the older handoff `{Path(older.name).stem}`", True) for older in found.older for text in quotes(older)],
        [(text, f"The older handoff `{Path(older.name).stem}`", False) for older in found.older for text in older.text.splitlines()],
    ):
        if held := [Quote(quote, who, users) for text, who, users in told if (quote := stretch(words, text))]:
            return min(held, key=lambda q: len(WORD.findall(q.words)))
    return Quote("")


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
    words, who, _ = quoted(thread["words"], found)
    near = f"\nThe nearest ticket then was `{thread['nearest']}`: {line(thread['why_not'])}" if thread["nearest"] else ""
    return (f"{line(thread['thread'])}\n"
            f"{who}: \"{words}\"\n"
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


def told(kept: list[Thread], unread: dict[str, str], left_out: dict[str, str]) -> str:
    """What the context that picked the handoff up reads of it."""
    tickets, without = [t for t in kept if t.ticket], [t for t in kept if not t.ticket]
    parts = [] if kept else ["The context before left no thread of the user's without a home."]
    if tickets:
        parts.append("\n".join(["Filed, each a thread with no home, from the context before or from an older handoff that its handoff names:", "", *(f"- {Path(t.ticket).stem}, in {Path(t.ticket).parents[2]}" for t in tickets), "",
                                "Read each ticket. Where its thread is finished or has a home, take the ticket out, in the project it is in, with "
                                "`tracker drop <slug> --message \"drop <slug>: <why>\"`: this session's page shows the user that reason. "
                                "Else correct a title, brief or priority that is wrong, take out the line that opens with `Unchecked:`, and commit the file: "
                                "while that line stands, nobody can claim the ticket."]))
    if without:
        parts.append("\n".join(["Named, and not filed:", "", *(f"- {t.title}: \"{t.words}\" ({t.note})" for t in without), "",
                                "Give each its home (`/mx:tracker`), unless the reason stands."]))
    if unread:
        parts.append("\n".join(["Trackers that could not be read, so that a thread may have its home there and none was filed there:", "", *(f"- {name}: {why}" for name, why in unread.items())]))
    if left_out:
        parts.append("\n".join(["Older handoffs the handoff names that were not read for threads:", "", *(f"- {name}: {why}" for name, why in left_out.items())]))
    return "\n\n".join(parts)


if __name__ == "__main__":
    main()
