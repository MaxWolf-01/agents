#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# dependencies = ["tyro", "pyyaml", "markdown-it-py[linkify]"]
# ///
"""Render a session directory and its transcript into the session page, `index.html` in that directory.

The directory is `session-pages/<session-id>/` under `base_harness.home`, outside every checkout: a copy of it
pulled from another host never stands in the way of a `git pull` there. It holds `session.md`, one
`turns/NN.md` per turn the agent recorded and one `turns/chat-<time>.md` per turn the Stop hook
recorded from a chat reply, in the shape RULES.md gives them; `previous` and `turns/00.md` (`CARRIED`), which the
handoff skill's `pickup.py` writes where the session went on from an earlier context, and `handoff.md` (`HANDOFF`), the
handoff it went on from; `forked-from.json`
(`FORKED_FROM`), where the session forks a copy pulled from another host; `agent-repo`, the
agent repo whose `sessions/` the SessionEnd hook commits the records into, from which a record's
paths are read; and `account`, a file naming the account whose token the session runs on, where
whatever started the session named it (`note_account`). A directory inside an agent repo's `sessions/`,
as that commit leaves it, reads the same without `agent-repo`, and names no account. Any of the
records may be missing: a session's first turns are often chat turns alone, and `session.md` comes
with the first record. The page shows the
title, links to the page of the session it goes on in and to that of the session it forks, the questions no later turn
answered or superseded and the tickets' questions a turn put to the user that their tickets hold open, the user's
answers folded below them, then the turns newest first, each with the user's messages it answered and what others sent
meanwhile, read from the transcript, and where each context began, from which the page puts the turns of the one before
below its own (`context_ends`).
The page is laid out in panes that each scroll on their own: the turns under the title, with a scroll bar that marks each
turn and what came of it (`scroll_bar`), the question rail (`question_rail`) and the right rail (`right_rail`). Each turn's record, and the whole session's, copies as
the markdown it was written in. A turn's tool calls, and the thinking the transcript kept, open on
demand in a drawer over those, read from a file beside the page (`LOG`); the turn under
way's show there too as they come in, from the live hook's file (`LIVE`).

Run as a command, it prints where a session's directory is, and where its next record goes.
"""

import bisect
import html
import itertools
import json
import os
import re
import shutil
import sys
import textwrap
import urllib.parse
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from time import time_ns
from typing import Annotated, Literal, TypeVar

import yaml
from markdown_it import MarkdownIt
from markdown_it.common.normalize_url import validateLink
from markdown_it.rules_core import linkify
from markdown_it.rules_inline import linkify as linkify_inline
from markdown_it.token import Token

sys.path[:0] = [str(Path(__file__).resolve().parent.parent / beside) for beside in ("tracker", "show", "../adapters")]
import tracker  # noqa: E402  where a project's tickets are, and what a slug is
from cold_stamp import read_as  # noqa: E402  what a page says of its cold read
import qualified  # noqa: E402  what a ticket's qualified tag names, which the page shows its questions by and links
from base_harness import (  # noqa: E402  whose the session's directory is, and its transcript's entries
    account_of, by_context, holding, home as account, homes, live_sessions, loaded_json, named_account, origin_session, read_transcript, resume_command, session_id, statuses,
    title as kept_title, transcript_of,
)
from transcripts import JOB_FAILED, JOB_SAYS, WRITES, flat  # noqa: E402
from steps import Spent, Step, keep_images, shown, spent_of, steps_of  # noqa: E402  the tool calls each turn made, as the log shows them, and what it spent
from house_css import SCRIPTS, house_css  # noqa: E402
from live_hook import LIVE  # noqa: E402  the turn under way's tool calls, which the log polls
from session_dir import AGENT_REPO, ARTEFACTS, FORKED_FROM, MADE_IN, NOTES, PAGES, SESSIONS, agent_repo_at, agent_repo_of, pages_directory  # noqa: E402  where the session's directory sits
from found_threads import Thread, Threads, read as read_threads  # noqa: E402  what the context before left without a home
from questions import CARRIED, CHAT_ID, Asked, Behind, Place, behind, questions_of  # noqa: E402  what the user asked to understand something, as find_questions.py found it
from session_plan import PLAN, PlanStep, read_plan, walk  # noqa: E402  the session's plan, which the right rail draws

PAGE = "index.html"  # the rendered page, in the session's own directory
# The turns' tool calls, beside the page as a script setting `window.toolCalls`, which the page
# loads only once its log is first opened, so the page's own size never grows with them.
# The turn under way's, which no render holds, are the live hook's (`live_hook.LIVE`).
LOG = "tool-calls.js"
# In a session's directory, the id of the session whose handoff it picked up, which the
# handoff skill's `pickup.py` writes once. The link forward from that session's page is read from
# it, not written.
PREVIOUS = "previous"
CARRIED_ITEM = re.compile(r"^- \[([^\]]+)\]", re.M)  # the handle a question or a to-do of a record opens with
HANDOFF = "handoff.md"  # in a session's directory, the handoff its context began from, as `pickup.py` printed it
# Each `previous` this process has read, by path: the file's identity, size and change times as it
# was read, and the session it named. `successors` asks every session beside the one being read
# for its `previous`, so without it a process reading N sessions reads each of those files N times.
PREVIOUS_READ: dict[str, tuple[tuple[int, ...], str]] = {}


@dataclass(frozen=True)
class Following:
    """Per-place lookups used when reading many sessions in one pass.
    Each directory's `previous` is scanned once per place (`following_in`), and `homes` and `resolve` cache neighbourhood lookups for the pass."""

    before: Callable[[Path, str], str]
    after: Callable[[Path, str], tuple[str, ...]]
    homes: Callable[[], Iterable[Path]] = homes
    resolve: Callable[[Path], Path] = Path.resolve


FOLLOWING: ContextVar[Following | None] = ContextVar("FOLLOWING", default=None)
# A `previous` changed less than this long ago is read every time rather than remembered: a rewrite
# within one tick of the filesystem's clock can leave its size and times as they were. Two seconds
# is FAT's tick, the coarsest a local filesystem keeps; a network filesystem whose server's clock
# runs behind this host's by more can still hand back a stale read.
SETTLED = 2_000_000_000  # ns
BASE_LOADER = getattr(yaml, "CBaseLoader", yaml.BaseLoader)  # libyaml's, where PyYAML was built with it: 8 times faster, the same data
# In a session's directory, the earlier sessions on its subject, as earlier.py found them after its first turn: an object
# whose `sessions` are `EarlierNote`s, the most relevant first; empty while that look runs and where it found none.
EARLIER = "earlier.json"
# In a session's directory, the account `base_harness.named_account` gave as the Stop hook last rendered
# the page, so that a render from another session (a handoff's pickup) names it too. Without it, the account
# is the one whose directory the session's sits under (`account_name`).
ACCOUNT = "account"

QUESTIONS = "open-questions"  # the id of the block at the top: the questions waiting on the user
# The part of the right rail that lists every artefact the session's turns link, an `aside`, and the
# attribute each link to an artefact carries, wherever on the page it sits: the file it resolves to
# on this machine, or its URL. The container hub finds the links it marks by these two names, on a page an earlier mx drew too.
COLUMN = "artefacts"
ARTEFACT = "data-artefact"

HERE = Path(__file__).resolve().parent

CLI = """Make the directory this session's records go in, where it is not there yet, and print it:
`session-pages/<session-id>` under the directory of the account the session runs on, or, for a base
harness that keeps none per account, under ~/.local/state/mx, the same from every directory the
session works in. A new one is tied to the agent repo of the project the working directory
is in, where the records are committed as the session ends, or as each turn does.

A second line says where the next turn's notes and record go, the tags its first question and to-do take,
how many records this context has written, and whether session.md is written yet. Numbers and tags run on
from the contexts the session had before this one.

`narrate` has the narrator, a model that reads the page and the notes and nothing else, write the
newest notes' record, and prints the record. It takes up to a minute, and up to three where a first
draft does not parse.
Where a note is unclear it writes no record: its questions are added to the notes and printed, and
the next `narrate` writes the record from the notes as they then stand. The same goes for what a
critic, a model that reads one design question, its artefacts and the user's messages, would take out
of it or add to it; which design questions get one is a coin toss (`trials view critic` compares the two halves).
Where another session asked the user for a permission the notes ask for, that is printed last.

Exits 1, saying why, outside a session, where the session has no directory yet and
the working directory is in no project with an agent repo, or where `narrate` wrote no record; 3
where the narrator or a critic came back to the agent.

Examples:

    session-page
    session-page narrate
    session-page --id
    session-page --resume
"""


def main() -> None:
    import tyro

    @dataclass(frozen=True)
    class Args:
        do: Annotated[Literal["where", "narrate"], tyro.conf.Positional] = "where"
        """Print where the notes and records go, or have the newest notes narrated."""
        id: bool = False
        """Print the session's id alone, and make nothing."""
        resume: bool = False
        """Print the id of the session a page made here names, and on the next line the command that resumes it, and make nothing. In a subagent that is the session $MX_ORIGIN_SESSION names, the one that started it."""

    args = tyro.cli(Args, description=CLI)
    if not (session := origin_session() if args.resume else session_id()):
        sys.exit("no session id: run it inside a session")
    if args.resume:
        return print(f"{session}\n{resume_command(session)}")
    if args.id:
        return print(session)
    if (directory := make_session_directory(Path.cwd(), session)) is None:
        sys.exit(f"{Path.cwd()} is in no project with an agent repo")
    if args.do == "narrate":
        from concurrent.futures import ThreadPoolExecutor

        import earlier  # which imports this module

        with ThreadPoolExecutor(1) as beside:  # the look for the turn's permissions runs beside the narrator
            asked = beside.submit(earlier.permissions, directory)
            status = narrate(directory, session)
            if notice := asked.result():
                print(f"\n{notice}")
        sys.exit(status)
    print(f"{directory}\n{where_next(directory)}")


def narrate(directory: Path, session: str) -> int:
    """Have the newest notes narrated, say what came of it, and return the command's exit status."""
    import critic  # both import this module
    import narrator

    if (transcript := transcript_of(account(), session)) is None:
        print(f"no transcript of {session} under {account()}", file=sys.stderr)
        return 1
    try:
        n = narrator.narrate(directory, transcript)
    # by name: run as a command this module is `__main__`, and the narrator raises `session_page`'s own RecordError
    except (narrator.Refused, narrator.RecordError) as e:
        print(e, file=sys.stderr)
        return 1
    if n.how == "asked":
        print(f"No record is written yet. {n.notes} now ends on:\n\n{n.text}\n")
        if critic.HEADING in n.text:
            print(critic.TO_WEIGH)
        if narrator.ASKED in n.text:
            print("Answer each of the narrator's questions in the notes, indented under it.")
        print("Then run `session-page narrate` again, which writes the record from the notes as they then stand.")
        return 3
    if n.how == "failed":
        print(f"No record: {n.why}", file=sys.stderr)
        if n.text:
            print(f"The narrator's last draft:\n\n{n.text}")
        print(f"Write {n.record} yourself, in the shape {narrator.INSTRUCTIONS} gives under The record, "
              "below a frontmatter of the `date` (2026-09-28) and the notes' own fields.")
        return 1
    print(f"{n.record}\n\n{n.text}")
    return 0


def where_next(directory: Path) -> str:
    """Read from file names and the lines that open an item, so a record that does not parse still gets its successor's path."""
    contexts = contexts_of(directory)
    written = own_turns(directory)
    name = f"{max((int(p.stem) for d in contexts for p in numbered(d / 'turns')), default=0) + 1:02d}.md"
    question, todo = (next_tag(letter, used_in(contexts)) for letter in TAG_KINDS)
    described = "session.md written" if (directory / "session.md").exists() else "session.md not yet written"
    return (f"next notes: {directory / NOTES / name} · next record: {directory / 'turns' / name} · next question: {question} · "
            f"next to-do: {todo} · {len(written)} written · {described}")


def used_in(contexts: Iterable[Path]) -> set[str]:
    """The tag of every question and to-do the records of the `contexts` hold."""
    return {tag for d in contexts for p in numbered(d / "turns") for tag in CARRIED_ITEM.findall(p.read_text()) if TAG.fullmatch(tag)}


def next_tag(letter: str, used: set[str]) -> str:
    return f"{letter}{max((int(tag[1:]) for tag in used if tag[0] == letter), default=0) + 1}"


def note_account(directory: Path) -> None:
    """Record in the session's directory the account this process says the session runs on, or
    that it says none, since a session resumed on its profile's own login no longer runs on the
    account it named before."""
    if held := named_account():
        (directory / ACCOUNT).write_text(f"{held}\n")
    else:
        (directory / ACCOUNT).unlink(missing_ok=True)


def account_name(directory: Path) -> str:
    """The account `directory`'s session runs on, as the bar names it: the one
    `note_account` recorded, else the one the directory sits under. Empty for a directory under none
    (a session's directory still in its agent repo)."""
    try:
        return (directory / ACCOUNT).read_text().strip()
    except FileNotFoundError:
        pass
    return account_of(directory.parent.parent) if directory.parent.name == PAGES else ""


def make_session_directory(cwd: Path, session: str) -> Path | None:
    """The session's directory, made where it is not there yet and tied to the agent repo of the
    project `cwd` is in where it is not tied to one yet. None where it was not there and `cwd` is in
    no project with an agent repo."""
    carry_earlier_records(cwd, session)
    directory = pages_directory(account(), session)
    if (directory / AGENT_REPO).is_file():
        return directory
    if (agent := agent_repo_at(cwd)) is None:
        return directory if directory.is_dir() else None
    directory.mkdir(parents=True, exist_ok=True)
    (directory / AGENT_REPO).write_text(f"{agent}\n")
    return directory


def carry_earlier_records(cwd: Path, session: str) -> None:
    """Start the session's directory from its records in the agent repo's `sessions/<id>/`, where a
    session running since before mx kept them outside the checkout has them, if it has no directory
    yet. Its page there stays behind, since the next render writes the page anew."""
    directory = pages_directory(account(), session)
    if directory.exists() or (agent := agent_repo_at(cwd)) is None or not (earlier := agent / SESSIONS.name / session).is_dir():
        return
    shutil.copytree(earlier, directory, ignore=shutil.ignore_patterns(PAGE))
    (directory / AGENT_REPO).write_text(f"{agent}\n")


def render_session(directory: Path, transcript: Path, now: datetime | None = None) -> str:
    """The session page for `directory`: its title, the questions waiting on
    the user (`open_questions`), then the turns newest first.

    `now` is the clock the page is rendered against, the machine's by default; a check pins it so
    that two renders of the same records compare.
    """
    return page(read_session(directory, transcript), now or datetime.now())


def write_page(session: "Session", now: datetime, before: Callable[[str], object] = lambda rendered: None) -> None:
    """Write the session's page and its tool-call log (`LOG`), with the images it shows, into its
    directory, the page last, so a page the hub reloads as it is written finds the log rendered with it, and whatever
    `before` did with the rendered page. Each lands whole, so a render cut short leaves the page that stood."""
    rendered = page(session, now)
    before(rendered)
    keep_images((image for steps in session.log.values() for step in steps for image in step.images), session.directory)
    for name, text in ((LOG, log_script(session)), (PAGE, rendered)):
        write_whole(session.directory / name, text)


def write_whole(path: Path, text: str) -> None:
    """Write `path` in one step: a write cut short, by a disk that fills, leaves the file as it was."""
    part = path.with_name(f"{path.name}.part")
    try:
        part.write_text(text)
        part.replace(path)
    finally:
        part.unlink(missing_ok=True)


def read_session(
    directory: Path,
    transcript: Path,
    pending: tuple[dict, ...] = (),
    *,
    registered: dict[str, str] | None = None,
    resolve_tickets: Callable[[Path], Callable[[str, str], qualified.Named | None]] = qualified.resolver,
    entries: list[dict] | None = None,
) -> "Session":
    """The session `directory` holds, with each turn's messages read from `transcript`. `pending`
    is entries the transcript does not hold yet, read as though it ended on them: Claude Code writes
    a tool call there only after the call's PostToolUse hooks have run. `entries` is the transcript's
    where the caller has read it.

    Where there is no `session.md` yet, the title is the one the base harness keeps for the session;
    where it names no `repo`, the repo is the directory the session started
    in.

    Raises RecordError where a record does not parse.
    """
    # an older session.md may carry frontmatter and a `## Brief`, which parse, and the brief stays off the page
    front, title, _ = read_record(
        directory / "session.md", allowed={"session", "repo"}, sections={"Brief"},
    ) if (directory / "session.md").exists() else ({}, "", {})
    entries = (read_transcript(transcript) if entries is None else entries) + list(pending)
    agent = agent_repo_of(directory)
    # A directory tied to no agent repo is one made by hand: its paths are read from where the session
    # started, else from the directory itself, so its page renders with links that may lead nowhere.
    root = agent.parent if agent else started_in(entries) or directory
    turns = read_turns(directory / "turns")
    chats = read_chats(directory / "turns")
    turns = [replace(t, notes=notes_of(directory, t)) for t in held_in_tickets(turns, root / tracker.TICKETS, resolve_tickets)]
    written = written_at(entries, directory, turns)
    turns = [replace(t, written=min(filter(None, (written.get(t.number), t.written)), default=None)) for t in turns]
    spoken = said(entries)
    plan = read_plan(directory)
    after = goes_on_in(directory)
    took = took_over(after)
    taken = taken_over(took)
    settled = settle(turns, spoken, plan) | {handle: Settled("taken over", title_of(d) or f"session {d.name[:8]}", None) for handle, d in taken.items()}
    plan, steps_taken = plan_left(directory, plan, took)
    timeline = in_order(turns, chats)
    times = [t.written for t in timeline]
    starts = sorted(turn_starts(entries))
    messages, peers = pair(spoken, times, starts), bucket(sent(entries), times, starts)
    said_at = [when for when, _ in spoken]
    work = worked_for(timeline, said_at, steps_of(entries), starts)
    spent = {key: sum(pieces[1:], pieces[0]) for key, pieces in worked_for(timeline, said_at, spent_of(entries), starts).items() if pieces}
    paired = {t.path: replace(t, messages=tuple(said_before), sent=tuple(sent_before))
              for t, said_before, sent_before in zip(timeline, messages, peers)}
    session = str(front.get("session", directory.name))
    before = went_on_from(directory)
    forked = fork_of(directory)
    others = after | ({before.name: before} if before else {})
    return Session(
        id=session,
        name=(registered_names() if registered is None else registered).get(session, ""),
        called=record["code"] if (record := by_context(session)) else "",
        repo=Path(str(front["repo"])) if "repo" in front else started_in(entries) or root,
        title=title or kept_title(transcript, entries) or f"session {session[:8]}",
        turns=tuple(paired[t.path] for t in turns),
        chats=tuple(paired[c.path] for c in chats),
        settled=settled,
        began=turn_start(entries),
        spoke=spoke_in(entries),
        root=root,
        directory=directory,
        previous=before.name if before else "",
        following=tuple(sorted(other for other, d in others.items() if d != before)),
        forked=forked,
        titles={other: title_of(d) for other, d in others.items()},
        others=others,
        log=work,
        spent=spent,
        window=loaded_json(statuses() / f"{session}.json").get("context_window", 0),
        plan=plan,
        taken=taken,
        steps_taken=steps_taken,
        earlier=read_earlier(directory),
        threads=read_threads(before) if before else None,
    )


def read_earlier(directory: Path) -> tuple[EarlierNote, ...]:
    try:
        text = (directory / EARLIER).read_text()
    except FileNotFoundError:
        return ()
    return tuple(EarlierNote(**one) for one in json.loads(text)["sessions"]) if text else ()


def notes_of(directory: Path, turn: Turn) -> str:
    """The notes the turn's record was written from, short of their frontmatter, which the page shows as the turn's answers."""
    path = directory / NOTES / turn.path.name
    return re.sub(r"\A---\n.*?^---\n", "", path.read_text(), flags=re.S | re.M).strip() if path.exists() else ""


def held_in_tickets(
    turns: list[Turn],
    tickets: Path,
    make_resolver: Callable[[Path], Callable[[str, str], qualified.Named | None]] = qualified.resolver,
) -> list[Turn]:
    """Each turn with what the tracker at `tickets` holds under every ticket's question it asks: a
    tag that names no question there, a retired ticket's or a closing comment's detail entry, is
    held as none. A ticket's question put to the user in several turns stays with the latest, which
    is the one the user is reading."""
    resolve = make_resolver(tickets)
    latest = {q.handle: t.number for t in turns for q in t.questions if isinstance(q, TicketQuestion)}

    def held(q: Question | TicketQuestion) -> Question | TicketQuestion:
        if isinstance(q, Question) and not q.ticket:
            return q
        named = resolve(*q.ticket.split()) if isinstance(q, Question) else resolve(q.ticket, q.tag)
        return replace(q, named=named if named and named.kind == "question" else None)

    return [replace(t, questions=tuple(held(q) for q in t.questions if not isinstance(q, TicketQuestion) or latest[q.handle] == t.number))
            for t in turns]


def title_of(directory: Path) -> str:
    """The H1 of another session's `session.md`, which names its subject; empty where it has none."""
    try:
        heading = re.search(r"^# (.+)$", (directory / "session.md").read_text(), re.M)
    except OSError:
        return ""
    return heading[1].strip() if heading else ""


def predecessor(directory: str | os.PathLike) -> str:
    """The session `directory`'s `previous` names; empty where it names none. The file is read only
    where it changed since this process last read it (`PREVIOUS_READ`), or changed so recently that
    a rewrite may not show (`SETTLED`)."""
    path = os.path.join(directory, PREVIOUS)
    try:
        seen = os.stat(path)
        version = (seen.st_dev, seen.st_ino, seen.st_size, seen.st_mtime_ns, seen.st_ctime_ns)
        if (read := PREVIOUS_READ.get(path)) and read[0] == version:
            return read[1]
        with open(path) as f:
            named = f.read().strip()
    except OSError:
        return ""
    if time_ns() - seen.st_ctime_ns >= SETTLED:
        PREVIOUS_READ[path] = (version, named)
    return named


def sessions_before(directory: Path) -> Iterator[Path]:
    """The directories of the sessions `directory`'s goes on from, over handoffs, the last one first; that of one which has
    none here is where it would be beside the one it handed over to."""
    following, passed = FOLLOWING.get(), {directory.name}
    while (named := following.before(directory.parent, directory.name) if following is not None else predecessor(directory)) and named not in passed:
        passed.add(named)
        yield (directory := kept_in(directory, named))


def contexts_of(directory: Path) -> list[Path]:
    """The directories of the contexts the session has had up to this one, oldest first, short of those with none here."""
    return [*reversed([before for before in sessions_before(directory) if before.is_dir()]), directory]


def kept_in(directory: Path, session: str) -> Path:
    """The directory of another session as `located` finds it, else one without a page, else where it would be beside
    `directory`."""
    there = (d for place in neighbourhoods(directory) if (d := place / session).is_dir())
    return located(directory, session) or next(there, directory.parent / session)


def draws_pages(directory: Path) -> bool:
    """Whether the base harness whose session's directory this is draws session pages."""
    return "show" in holding("hook", directory.parent.parent).IMPLEMENTS


def went_on_from(directory: Path) -> Path | None:
    """The directory of the session `directory`'s goes on from: the last before it that has a page, since a handoff may
    have gone through a base harness that draws none."""
    return next((before for before in sessions_before(directory) if (before / PAGE).is_file()), None)


def goes_on_in(directory: Path) -> dict[str, Path]:
    """The directories of the sessions that go on from `directory`'s, by id, past those of a base harness that draws no
    page."""
    found = {}
    for name, there in successors(directory).items():
        found |= {name: there} if draws_pages(there) else goes_on_in(there)
    return {name: there for name, there in found.items() if name != directory.name}


def fork_of(directory: Path) -> "Fork | None":
    """The session `directory`'s session forks, from its `FORKED_FROM`; None where it has none, or
    one that does not parse or names the copy's directory by a relative path, which has no file
    URL. The copy need not be on this host: the record travels with the fork's directory."""
    try:
        record = json.loads((directory / FORKED_FROM).read_text())
        host, session, page = str(record["host"]), str(record["session"]), Path(record["page"])
    except (OSError, ValueError, TypeError, KeyError):
        return None
    if not page.is_absolute():
        return None
    try:
        pulled = datetime.fromisoformat(str(record["pulled"]))
    except (KeyError, ValueError):
        pulled = None
    return Fork(host=host, session=session, page=page / PAGE, title=title_of(page), pulled=pulled)


def following_in(place: Path, looked: Callable[[str], object] = lambda path: None) -> tuple[dict[str, str], dict[str, tuple[str, ...]]]:
    """Every `previous` directly under `place` in one pass: `{session: previous}` and `{previous: (session, ...)}`."""
    before: dict[str, str] = {}
    after: dict[str, list[str]] = {}
    try:
        with os.scandir(place) as entries:
            for entry in entries:
                if entry.is_dir() and (named := predecessor(entry.path)):
                    looked(os.path.join(entry.path, PREVIOUS))
                    before[entry.name] = named
                    if named != entry.name:
                        after.setdefault(named, []).append(entry.name)
    except OSError:
        return {}, {}
    return before, {k: tuple(sorted(v)) for k, v in after.items()}


def successors(directory: Path) -> dict[str, Path]:
    """The directories of the sessions whose `previous` names `directory`'s, by id, wherever they are
    (`neighbourhoods`), whether or not they hold a page yet: one handoff split into several has
    several."""
    found, following = {}, FOLLOWING.get()
    for place in reversed(neighbourhoods(directory)):  # the nearest place wins for a session found twice
        if following is not None:
            named = following.after(place, directory.name)
        elif place.is_dir():
            # by os's own calls on strings: this runs once for every session beside each one read
            with os.scandir(place) as entries:
                named = [e.name for e in entries if e.name != directory.name and e.is_dir() and predecessor(e.path) == directory.name]
        else:
            continue
        found |= {name: place / name for name in named}
    return found


def took_over(after: dict[str, Path]) -> list[Path]:
    """The directories of those of a session's successors whose page took over what its page left open (`CARRIED`)."""
    return [there for there in after.values() if (there / "turns" / CARRIED).is_file()]


def taken_over(took: list[Path], asked: frozenset[Path] = frozenset()) -> dict[str, Path]:
    """What the pages in the directories `took` took over, each item by its handle with the directory of the session
    whose page holds it now: the last, where one took over from another. That page alone knows what became of it."""
    held: dict[str, Path] = {}
    for there in took:
        if there not in asked:  # two sessions may each have picked up the other's handoff
            onward = taken_over(took_over(goes_on_in(there)), asked | {there})
            held |= {handle: onward.get(handle, there) for handle in carried_items(there) if handle not in held}
    return held


def carried_items(directory: Path) -> list[str]:
    """The handles of what the page in `directory` took over at its pickup."""
    record = directory / "turns" / CARRIED
    return CARRIED_ITEM.findall(record.read_text()) if record.is_file() else []


def came_from(directory: Path) -> dict[str, list[str]]:
    """The sessions before `directory`'s whose pages held what it took over, by id, the last one first, each with the
    handles its page held."""
    found, held = {}, carried_items(directory)
    for before in sessions_before(directory):
        if not held:
            break
        if not draws_pages(before):  # it took nothing over: what it was handed stayed on the page before it
            continue
        found[before.name] = held
        earlier = set(carried_items(before))
        held = [h for h in held if h in earlier]
    return found


def plan_left(directory: Path, plan: tuple[PlanStep, ...], took: list[Path]) -> tuple[tuple[PlanStep, ...], tuple[Path, int] | None]:
    """The plan of the page in `directory`, and which of the sessions that `took` it over has its undone steps, with how many:
    a plan written since is the session's own again."""
    left = [s for s in walk(plan) if s.state != "done"]
    by = next((there for there in took
               if left and (there / "turns" / CARRIED).stat().st_mtime_ns >= (directory / PLAN).stat().st_mtime_ns), None)
    return (tuple(replace(s, under=()) for s in walk(plan) if s.state == "done"), (by, len(left))) if by else (plan, None)


def located(directory: Path, session: str) -> Path | None:
    """The directory of another session, one `directory`'s session continued or was continued in,
    that holds its page (`neighbourhoods`, nearest first). None where none does."""
    return next((d for place in neighbourhoods(directory) if ((d := place / session) / PAGE).is_file()), None)


def neighbourhoods(directory: Path) -> list[Path]:
    """Where another session's directory may sit, seen from `directory`'s: beside it; in any of
    `base_harness.homes`; and in the agent repo it commits into, where a session that ended before mx
    kept the records outside the checkout left its page."""
    agent, following = agent_repo_of(directory), FOLLOWING.get()
    all_homes = following.homes() if following else homes()
    resolve = following.resolve if following else Path.resolve
    places = [directory.parent, *(place / PAGES for place in all_homes), *([agent / SESSIONS.name] if agent else [])]
    return list({resolve(place): place for place in places}.values())


def registered_names() -> dict[str, str]:
    """The short name (the `agents-46` kind) of each session a process holds, by id: of two processes that hold one, the
    one updated last names it."""
    named = sorted((s.updated, s.name, s.id) for s in live_sessions() if s.name)
    return {session: name for _, name, session in named}


def written_this_turn(session: "Session") -> "Turn | None":
    """The newest record written after this turn began, by the write time the page pairs messages
    by. With no turn begun yet, the newest record with a write time."""
    written = [t for t in session.turns if t.written and (session.began is None or t.written > session.began)]
    return written[-1] if written else None


class RecordError(Exception):
    """A record the renderer cannot read, at the line it gave up on where the reason has one. The
    hooks send the agent back with `str(e)`."""

    def __init__(self, path: Path, line: int | None, reason: str) -> None:
        super().__init__(f"{path}{f':{line}' if line is not None else ''}: {reason}")


# ---- what a session's directory holds ---------------------------------------


@dataclass(frozen=True)
class Option:
    """One answer a question offers, as a sub-item under it, with what taking it leads to, gives
    and costs, each from a sub-item of its own where it has one."""

    letter: str
    text: str
    gives: str = ""
    costs: str = ""
    leads: str = ""  # what deciding it this way sets going: the work, the change, the next question
    pick: bool = False  # the one the agent would take, marked `*my pick*`


@dataclass(frozen=True)
class Question:
    """One `- [Qn] **headline** detail` item under a turn's `## Questions`: a call only the user
    can make. It clears through the user's answer line, a later turn's frontmatter, a plan step
    that names it going done, or, for one put to the user for a ticket, the ticket recording the
    ruling."""

    tag: str  # Q1, Q2, ... the session's running sequence
    headline: str  # the bold sentence the page shows
    detail: str  # the rest of the item, as written
    options: tuple[Option, ...] = ()
    why: str = ""  # why the agent would take its pick, or why it has none, from its `- Why:` sub-item
    # A blind question's test page (`blind-test`), from the repo root or absolute: the page holds its
    # options and the agent's pick, if any, so the question carries neither.
    blind: str = ""
    recap: str = ""  # markdown: what the question leans on, from its `- Recap:` sub-item, which the card shows whole
    links: tuple["Link", ...] = ()  # the artefacts it leans on, its link sub-items
    unblocks: str = ""  # what goes on once it is answered, and roughly how much work that is, from its `- Unblocks:` sub-item
    ticket: str = ""  # `<slug> D2`, where the question is a ticket's or a worker's, put to the user as this Qn
    # the ticket's question as the tracker held it when the session was read (`held_in_tickets`);
    # None where there is no ticket, or it holds the question no longer
    named: qualified.Named | None = None

    @property
    def handle(self) -> str:
        return self.tag

    @property
    def ruled(self) -> bool:
        """Whether its ticket settled it: ruled it, retired it, or holds the question no longer."""
        return bool(self.ticket) and not (self.named is not None and self.named.open)


@dataclass(frozen=True)
class TicketQuestion:
    """One `- [<ticket> Dn]` item under a turn's `## Questions`: a question of a ticket's, put to the
    user. Its words and its ruling live in the ticket, so it waits at the top while the ticket holds
    it open and clears once the ticket records the ruling."""

    ticket: str  # the slug
    tag: str  # D1, D2, ... the ticket's own sequence
    # the question as the ticket held it when the session was read; None where the ticket, or the
    # question, is no longer there
    named: qualified.Named | None = None

    @property
    def handle(self) -> str:
        return qualified.handle(self.ticket, self.tag)

    @property
    def headline(self) -> str:
        return self.named.headline if self.named else self.handle

    @property
    def open(self) -> bool:
        return self.named is not None and self.named.open


@dataclass(frozen=True)
class ToDo:
    """One `- [An] **headline** detail` item under a turn's `## To do`: something the user has to do
    outside the session. Like a question, it waits at the top until it clears: `answered` once the
    user says how it went, `superseded` where a changed to-do replaces it, or a plan step naming it
    going done."""

    tag: str  # A1, A2, ... the session's running sequence, beside the questions'
    headline: str
    detail: str = ""
    recap: str = ""  # markdown, from its `- Recap:` sub-item, as a question's
    links: tuple["Link", ...] = ()  # the artefacts it leans on, its link sub-items
    unblocks: str = ""  # what goes on once it is done, from its `- Unblocks:` sub-item, as a question's

    @property
    def handle(self) -> str:
        return self.tag


@dataclass(frozen=True)
class Link:
    """One item under a turn's `## Links`: an artefact the turn produced, or a ticket file. Either opens from the page in a tab of its own; the Stop hook
    hands the artefacts to the container hub, where one runs (stop_hook.py)."""

    text: str
    path: str  # from the repo root, which the renderer resolves, `show/…` from the session's directory, or absolute
    note: str

    @property
    def ticket(self) -> bool:
        """Whether it points at a ticket file, in this repo or another: a markdown file directly
        in an `agent/tickets/`."""
        target = Path(file_part(self.path))
        return target.suffix == ".md" and target.parent.parts[-2:] == tracker.TICKETS.parts


@dataclass(frozen=True)
class Sent:
    """A message sent into this session by another one, or by a background task, a subagent or a job."""

    name: str  # the sender's; empty where a session gave none
    text: str
    session: bool  # whether another session sent it
    failed: bool = False  # whether it says that what the sender ran failed

    @property
    def who(self) -> str:
        return self.name or "another session"


@dataclass(frozen=True)
class Turn:
    """One `turns/NN.md`, with the user's messages the transcript carries for it."""

    number: int
    path: Path
    date: str
    headline: str  # the record's H1
    written: datetime | None = None  # its earliest write call in the transcript, or its stamp (`STAMP`), whichever is earlier
    messages: tuple[str, ...] = ()  # what the user said that this turn answered, whole, oldest first
    sent: tuple[Sent, ...] = ()  # what others than the user sent in the same stretch, oldest first
    questions: tuple[Question | TicketQuestion, ...] = ()  # in the order the record asks them
    todos: tuple[ToDo, ...] = ()  # in the order the record lists them
    links: tuple[Link, ...] = ()
    lead: str = ""  # the lines under the headline, as markdown: what the user reads without opening anything
    details: str = ""  # the `## Details` section, as markdown
    notes: str = ""  # what the agent handed the narrator for it, as markdown; empty where it wrote the record itself
    since: dict[str, datetime] = field(default_factory=dict)  # of what `CARRIED` took over, by handle: when the record that asked it was written
    # the record's frontmatter: the tag of a question or to-do this turn cleared, to the option's
    # letter or the user's own words, and to the tag of the one that replaced it
    answered: dict[str, str] = field(default_factory=dict)
    superseded: dict[str, str] = field(default_factory=dict)
    # the artefacts an older record's `superseded` retired from a list the page kept then, by path, to why or what replaced it
    retired: dict[str, str] = field(default_factory=dict)

    @property
    def key(self) -> str:
        return f"{self.number:02d}"

    @property
    def artefacts(self) -> tuple[Link, ...]:
        return tuple(link for link in self.links if not link.ticket)


@dataclass(frozen=True)
class Chat:
    """One `turns/chat-<time>.md`: a chat turn, the reply a turn ended on in the chat where the
    turn wrote no record, which the Stop hook recorded. It takes no number of the agent's records,
    and sits among them by its time."""

    path: Path
    date: str
    reply: str  # as markdown, as it stood
    written: datetime  # when the Stop hook wrote it, which pairs the user's messages with it
    messages: tuple[str, ...] = ()
    sent: tuple[Sent, ...] = ()

    @property
    def key(self) -> str:
        return self.path.stem


@dataclass(frozen=True)
class Settled:
    """How a question left the top: answered with `value`, or superseded by the question `value`
    names, in turn `turn`, or, where `turn` is None, by a line of the user's message; or `done`,
    by the plan step `value` naming it going done; or taken over by the later session `value` names."""

    how: Literal["answered", "superseded", "done", "taken over"]
    value: str
    turn: int | None


@dataclass(frozen=True)
class Fork:
    """The session another host ran that this one forks, as `FORKED_FROM` names it."""

    host: str
    session: str
    page: Path  # the copy of its page this host keeps
    title: str  # the H1 of the copy's session.md; empty where it has none
    pulled: datetime | None  # when this host pulled the copy; None where the record does not say


@dataclass(frozen=True)
class EarlierNote:
    """An earlier session on this one's subject, with the note a model wrote the user on it."""

    id: str
    title: str
    last: str  # when it was last active, in ISO form
    line: str  # what it came to, as markdown
    why: str  # what happened there and why it may matter here, as markdown
    page: str  # its page's path; empty where it has none
    text: str  # where an agent reads it: its turns' directory, or its transcript


@dataclass(frozen=True)
class Session:
    """A session's directory, read: `session.md` where there is one, and the records in it, oldest first."""

    id: str
    repo: Path  # the repo the session runs in, named in the bar
    title: str  # session.md's H1, or the base harness's title for the session where there is no session.md
    root: Path  # the repo root the directory sits under, which a record's paths are from
    directory: Path  # the session's own, which holds its records
    name: str = ""  # its short name; empty where it has none, or no longer runs
    called: str = ""  # the code of the session, which outlives its contexts; empty where mx has no record of it
    turns: tuple[Turn, ...] = ()
    chats: tuple[Chat, ...] = ()  # oldest first
    settled: dict[str, Settled] = field(default_factory=dict)  # by question or to-do tag; the rest are open
    began: datetime | None = None  # when the newest turn began, as the transcript has it (turn_start)
    spoke: datetime | None = None  # when the turn holding the user's last message began (spoke_in)
    previous: str = ""  # the session whose handoff this one picked up, where that one has a page
    following: tuple[str, ...] = ()  # the sessions that picked up a handoff of this one
    forked: Fork | None = None  # the session pulled from another host that this one forks
    titles: dict[str, str] = field(default_factory=dict)  # those sessions' titles, by id, where their session.md has one
    others: dict[str, Path] = field(default_factory=dict)  # those sessions' directories, by id, which hold their pages
    log: dict[str, tuple["Step", ...]] = field(default_factory=dict)  # each turn's steps, by the id of its block (`worked_for`)
    spent: dict[str, "Spent"] = field(default_factory=dict)  # what each turn consumed and produced, by the id of its block, as `log` divides it
    window: int = 0  # the most tokens its context can hold, as its status line last said; 0 where it has not, or not within the days a status is kept
    plan: tuple[PlanStep, ...] = ()  # the session's plan (`session_plan`), its steps in the file's order
    taken: dict[str, Path] = field(default_factory=dict)  # `taken_over`
    steps_taken: tuple[Path, int] | None = None  # the session that took the plan's undone steps over, and how many
    threads: Threads | None = None  # what the session before left without a home; None where nobody looked
    earlier: tuple[EarlierNote, ...] = ()  # the earlier sessions on its subject, the most relevant first


# ---- reading the records ----------------------------------------------------

# What a later turn's frontmatter clears, by the letter its tag opens with: the kind's name and an example tag.
TAG_KINDS = {"Q": ("question", "Q7"), "A": ("to-do", "A2")}
TAG = re.compile(f"[{''.join(TAG_KINDS)}]\\d+")


def tag_example(letter: str) -> str:
    kind, example = TAG_KINDS[letter]
    return f"a {kind}'s tag like {example}"


def read_turns(turns: Path) -> list[Turn]:
    return [read_turn(path) for path in numbered(turns)]


def numbered(turns: Path) -> list[Path]:
    return sorted((p for p in turns.glob("*.md") if re.fullmatch(r"\d+\.md", p.name)), key=lambda p: int(p.stem))


def own_turns(directory: Path) -> list[Path]:
    """The records of the turns taken in `directory`'s own context."""
    return [p for p in numbered(directory / "turns") if p.name != CARRIED]


def own_records(directory: Path) -> list[Path]:
    """Every record the session's own turns left in its `directory`, numbered and chat ones."""
    return sorted(p for p in (directory / "turns").glob("*.md") if p.name != CARRIED)


def read_turn(path: Path) -> Turn:
    front, body, offset = read_frontmatter(path, required={"date"}, allowed={"date", "answered", "superseded", STAMP, SINCE})
    headline, sections = split_sections(path, body, offset, {LEAD, "Questions", "To do", "Links", "Details"})
    return Turn(
        number=int(path.stem),
        path=path,
        date=str(front["date"]),
        headline=headline,
        questions=read_questions(path, *sections["Questions"]) if "Questions" in sections else (),
        todos=read_todos(path, *sections["To do"]) if "To do" in sections else (),
        links=read_links(path, *sections["Links"]) if "Links" in sections else (),
        lead=sections.get(LEAD, (0, ""))[1],
        details=sections.get("Details", (0, ""))[1],
        written=read_time(path, front, STAMP) if STAMP in front else None,
        since={handle: read_time(path, front[SINCE], handle) for handle in front.get(SINCE) or {}},
        **settled_in(path, front),
    )


def settled_in(path: Path, front: dict) -> dict[str, dict[str, str]]:
    """What a turn's frontmatter `answered`, `superseded` and `retired`, under a Turn's own names for them."""
    tables = {}
    for name in ("answered", "superseded"):
        table = front.get(name) or {}
        if not isinstance(table, dict):
            raise RecordError(path, line_of(path, name), f"{name}: a mapping of question tags, like `Q1: a`")
        tables[name] = {str(tag): str(value) for tag, value in table.items()}
        if name == "superseded":
            # an artefact a later turn made moot, by its path as a turn linked it, to why or to what replaced it
            tables["retired"] = {key: value for key, value in tables[name].items() if not TAG.fullmatch(key) and not TICKET_QUESTION.fullmatch(key)}
            tables[name] = {key: value for key, value in tables[name].items() if key not in tables["retired"]}
        for tag in tables[name]:
            if TICKET_QUESTION.fullmatch(tag):
                raise RecordError(path, line_of(path, tag), f"{name}: {tag} is a ticket's question, which clears once its ticket "
                                                            "records the ruling (`tracker rule`), never here")
            if not TAG.fullmatch(tag):
                raise RecordError(path, line_of(path, tag), f"{name}: {tag!r} is not {' nor '.join(map(tag_example, TAG_KINDS))}")
    for old, new in tables["superseded"].items():
        if not TAG.fullmatch(new) or new[0] != old[0]:
            raise RecordError(path, line_of(path, old), f"superseded: {old} names {new!r}, not {tag_example(old[0])}")
    return tables


# A turn record no Write call covers carries its write time in its own frontmatter, `written`,
# which the Stop hook stamps from the file's modification time as the turn that wrote it ends: a
# copy of the session's directory keeps the stamp and loses the file's times.
STAMP = "written"
SINCE = "since"


def stamp_written(session: "Session") -> list[Path]:
    """Stamp `written` into each record that changed since this turn began and has no write time
    yet, from its modification time; the records stamped. A record with a time keeps it."""
    stamped = []
    for turn, changed in changed_this_turn(session):
        if turn.written is None:
            text = turn.path.read_text()
            end = text.index("\n---\n", 3) + 1
            write_whole(turn.path, f"{text[:end]}{STAMP}: {changed.isoformat()}\n{text[end:]}")
            stamped.append(turn.path)
    return stamped


def changed_this_turn(session: "Session") -> list[tuple["Turn", datetime]]:
    """Each turn record whose file changed since this turn began, with when it last changed. None
    with no turn begun yet."""
    if session.began is None:
        return []
    changed = [(t, datetime.fromtimestamp(t.path.stat().st_mtime, UTC)) for t in session.turns]
    return [(t, at) for t, at in changed if at > session.began]


def read_stamped(directory: Path, transcript: Path) -> tuple["Session", list[Path]]:
    """The session as `read_session` reads it, once every record this turn wrote carries its write
    time, and the records that took one now (`stamp_written`)."""
    session = read_session(directory, transcript)
    stamped = stamp_written(session)
    return (read_session(directory, transcript) if stamped else session), stamped


def read_time(path: Path, front: dict, key: str) -> datetime:
    """The time with its zone the frontmatter's `key` holds."""
    try:
        at = datetime.fromisoformat(str(front[key]))
    except ValueError:
        at = None
    if at is None or at.tzinfo is None:
        raise RecordError(path, line_of(path, key), f"{key}: {front[key]!r} is not a time with its zone, like 2026-10-05T14:02:00+00:00")
    return at


# A chat turn's record, which the Stop hook writes for a turn that ended on a chat reply and wrote
# no record of its own: `turns/chat-<time>.md`. Its
# frontmatter's `chat` is when the hook wrote it, which pairs the user's messages with it as a
# Write call's time does for a record the agent wrote; its body is the reply as it stood.
CHAT = "chat"
CHAT_NAME = f"{CHAT_ID}.md"


def chat_path(turns: Path, at: datetime) -> Path:
    """Where the chat turn written at `at`, a time with its zone, goes in the `turns/` directory."""
    return turns / at.astimezone(UTC).strftime(CHAT_NAME)


def chat_record(reply: str, at: datetime) -> str:
    """A chat turn's record of `reply`, written at `at`, a time with its zone."""
    return f"---\ndate: {at.astimezone():%Y-%m-%d}\n{CHAT}: {at.isoformat()}\n---\n\n{reply.strip()}\n"


def read_chats(turns: Path) -> list[Chat]:
    return [read_chat(path) for path in sorted(turns.glob("chat-*.md")) if re.fullmatch(r"chat-\d{8}T\d{6}Z\.md", path.name)]


def read_chat(path: Path) -> Chat:
    """A chat turn's record. The body is never split into sections, so a heading in the reply
    stays the reply's own."""
    front, body, _ = read_frontmatter(path, required={"date", CHAT}, allowed={"date", CHAT})
    return Chat(path=path, date=str(front["date"]), reply=body.strip(), written=read_time(path, front, CHAT))


def in_order(turns: list[Turn], chats: list[Chat]) -> list[Turn | Chat]:
    """The turn records and chat turns as they happened: each chat turn before the first record
    written after it. A record with no write time holds its place in the numbered order."""
    timeline: list[Turn | Chat] = []
    waiting = sorted(chats, key=lambda c: c.written)
    for turn in turns:
        while waiting and turn.written is not None and waiting[0].written < turn.written:
            timeline.append(waiting.pop(0))
        timeline.append(turn)
    return timeline + waiting


# A pointer at another part of the page in words: a question at the top sits far from the turn
# whose Details it means, so the reader needs a link there.
CROSS_REFERENCE = re.compile(r"\b(?:see|under|in) (?:the )?(?:Details|Links|Questions)\b|\bsee (?:below|above)\b")


# what opens a code block, on a line of its own or a list item's or a quote's
FENCE = re.compile(r"[\s>]*(?:(?:[-*+]|\d+[.)])\s+[\s>]*)*(`{3,}(?=[^`]*$)|~{3,})")


def with_fences(lines: list[str]) -> Iterator[tuple[str, bool]]:
    """Each line, and whether it is part of a fenced code block, which only a line of the same mark, as long or longer, ends."""
    fence = ""
    for line in lines:
        if fence:
            yield line, True
            mark = line.strip("> \t")
            if set(mark) == {fence[0]} and len(mark) >= len(fence):
                fence = ""
        else:
            opened = FENCE.match(line)
            fence = opened[1] if opened else ""
            yield line, bool(fence)


def check_references(path: Path) -> None:
    """A record's prose points at another part of the page by linking it; code and the
    frontmatter, which holds the user's own words, are not prose. Checked as a record is written,
    never as the page renders, since a record is never edited and older ones predate the check."""
    lines = path.read_text().split("\n")
    body = lines.index("---", 1) + 1 if "---" in lines[1:] else 0
    for n, (line, code) in enumerate(with_fences(lines[body:]), start=body + 1):
        if not code and (m := CROSS_REFERENCE.search(re.sub(r"`[^`]*`", "", line))):
            raise RecordError(path, n, f"{m.group()!r} points at another part of the page in words; link it instead: "
                                       "[text](#t07) opens turn 07, [text](#q3) shows question Q3")


def check_written(session: "Session", written: set[Path], turn: "Turn | None") -> None:
    """The checks a record gets as it is written, on the records `written` names by resolved path:
    each turn record points at the page by linking it, and the turn's own record is in the current
    forms, puts to the user only ticket questions held open, and links only files that exist and hold no secret, and
    pages read cold."""
    for path in sorted(written):
        if path.parent == session.directory.resolve() / "turns":
            check_references(path)
    if turn is not None and turn.path.resolve() in written:
        check_current_forms(turn.path)
        check_new_tags(session, turn)
        check_ticket_questions(session.root, turn)
        check_links(session.root, session.directory, turn)
        check_linked(session, turn)


def check_new_tags(session: "Session", turn: "Turn") -> None:
    """A tag names one question or to-do in all of the session, whichever context asked it."""
    contexts = contexts_of(session.directory)
    earlier = used_in(contexts[:-1])
    for tag in (item.tag for item in (*turn.questions, *turn.todos) if not isinstance(item, TicketQuestion)):
        if tag in earlier:
            raise RecordError(turn.path, None, f"{tag} is a {TAG_KINDS[tag[0]][0]} of an earlier context of this session; the next free tag is "
                                               f"{next_tag(tag[0], used_in(contexts))}")


def check_linked(session: "Session", turn: "Turn") -> None:
    """No link of the turn's record, or of its notes where `turn` is read from them, opens a file that holds a secret,
    which the Stop hook keeps from the container hub, or a page an agent made that nobody read cold as it stands
    (`cold-read`). A page whose read failed says so, and passes."""
    text = turn.path.read_text()
    for file in linked_by(session, turn):
        if holds_secret(file):
            why = (f"{file} holds a secret by its place, so the container hub is not given it and a link to it opens nothing there. "
                   "Name it in plain text, with no link and no backticks")
        elif made_page(file) and read_as(file.read_text(errors="replace")) is None:
            why = f"nobody read {file} cold as it stands. Run `cold-read {file}` and act on what it names"
        else:
            continue
        n = next((n for n, line in enumerate(text.split("\n"), start=1) if file.name in line), None)
        raise RecordError(turn.path, n, why)


def linked_by(session: "Session", turn: "Turn", there: bool = True) -> list[Path]:
    """Every file on this machine the turn's record links, or its notes where `turn` is read from them; without `there`,
    those that are gone by now too."""
    text = turn.path.read_text()
    front = FRONTMATTER.match(text)  # the user's own words, which the page links nothing in
    bare = [*(link.path for link in turn.links), *(q.blind for q in turn.questions if isinstance(q, Question) and q.blind)]
    with rendering(session):
        return linked_files(block(text[front.end() if front else 0:]) + "".join(f'<a href="{esc(href(path))}">' for path in bare), there)


def check_links(root: Path, directory: Path, turn: "Turn") -> None:
    """Every file the turn's record lists under ## Links exists, since the turn waits for its
    artefacts: a link to nothing is a path written wrong. Checked on the record the turn writes,
    never as the page renders, since a later turn may move or delete what an older record linked."""
    lines = turn.path.read_text().split("\n")
    for link in turn.links:
        if URL.match(link.path) or (file := local_file(file_part(link.path), root, directory)).exists():
            continue
        n = next((n for n, line in enumerate(lines, start=1) if f"]({link.path})" in line), None)
        raise RecordError(turn.path, n, f"{link.path} is {file}, which does not exist. A link is a path from the repo root, "
                                        f"{ARTEFACTS}/<file> for an artefact in the session's own {directory / ARTEFACTS}, "
                                        "or an absolute one")


TOOL_MADE = ('<meta name="diffview-code"', ", blind test</title>")  # in the head of a page `diffview` or `blind-test` renders


def made_page(file: Path) -> bool:
    """Whether a file is a page an agent wrote for the user to read, rather than one a command of mx's rendered."""
    if file.suffix != ".html" or not MADE_IN.search(str(file)):
        return False
    try:
        with file.open(errors="replace") as page:
            head = page.read(4096)
    except FileNotFoundError:  # its path is all that is left to go by
        return True
    return not any(mark in head for mark in TOOL_MADE)


def check_ticket_questions(root: Path, turn: "Turn") -> None:
    """Every ticket's question the turn's record puts to the user, as a `Ticket:` sub-item, is one
    its ticket holds open. Checked on the record the turn writes, never on an older one or as the
    page renders, since a ticket's question is ruled, and its ticket retired, long after the record
    that asked it."""
    lines = turn.path.read_text().split("\n")
    for q in (q for q in turn.questions if isinstance(q, Question) and q.ticket and q.ruled):
        slug, tag = q.ticket.split()
        n = next((n for n, line in enumerate(lines, start=1) if TICKET.fullmatch(line.strip().removeprefix("- "))
                  and q.ticket in line), None)
        if not (root / ticket_path(slug)).is_file():
            raise RecordError(turn.path, n, f"{q.ticket}: the tracker holds no ticket {slug}")
        if q.named is None:
            raise RecordError(turn.path, n, f"{q.ticket}: {slug} asks no question {tag} under its ## Questions")
        if q.named.done:
            raise RecordError(turn.path, n, f"{q.ticket}: {slug} is done, so its open questions wait on nobody")
        raise RecordError(turn.path, n, f"{q.ticket} was ruled {q.named.ruled} ({q.named.answer}), so it waits on nobody")


def read_record(path: Path, allowed: set[str], sections: set[str]) -> tuple[dict, str, dict[str, tuple[int, str]]]:
    """A record's frontmatter as data, its H1, and each of its `##` sections as (first line, text)."""
    text = path.read_text()
    front, body, offset = read_frontmatter(path, set(), allowed) if text.startswith("---\n") else ({}, text, 1)
    h1, parts = split_sections(path, body, offset, sections)
    return front, h1, parts


def read_frontmatter(path: Path, required: set[str], allowed: set[str]) -> tuple[dict, str, int]:
    """A record's frontmatter as data, the text after it, and the line that text starts on."""
    text = path.read_text()
    m = re.match(r"---\n(.*?\n)?---\n", text, re.S)
    if not m:
        raise RecordError(path, 1, "no frontmatter: the file opens with --- and a YAML block closed by ---")
    try:
        front = yaml.load(m.group(1) or "", Loader=BASE_LOADER) or {}  # every scalar as written: `no` stays "no"
    except yaml.YAMLError as e:
        mark = getattr(e, "problem_mark", None)
        raise RecordError(path, mark.line + 2 if mark else 2, f"frontmatter is not YAML: {getattr(e, 'problem', None) or e}") from None
    if not isinstance(front, dict):
        raise RecordError(path, 2, "frontmatter is not a mapping")
    if unknown := sorted(set(front) - allowed):
        raise RecordError(path, line_of(path, unknown[0]), f"unknown frontmatter field {unknown[0]!r}; the fields are {', '.join(sorted(allowed))}")
    if missing := sorted(required - set(front)):
        raise RecordError(path, 2, f"frontmatter lacks {missing[0]!r}")
    return front, text[m.end():], m.group(0).count("\n") + 1


def line_of(path: Path, key: str) -> int:
    """The frontmatter line `key` is set on, the first line of the frontmatter where none is."""
    lines = path.read_text().split("\n")
    end = lines.index("---", 1) if "---" in lines[1:] else len(lines)
    return next((n for n, line in enumerate(lines[:end], start=1) if re.match(rf"\s*{re.escape(key)}\s*:", line)), 2)


LEAD = ""  # what names, among a record's sections, the text between its H1 and its first `##`


def split_sections(path: Path, body: str, offset: int, allowed: set[str]) -> tuple[str, dict[str, tuple[int, str]]]:
    """The H1 and each `##` section as (first line number, text), the text before the first under LEAD where that is
    allowed; fenced code is not split."""
    h1: str | None = None
    sections: dict[str, tuple[int, list[str]]] = {}
    current: str | None = None
    for n, (line, code) in enumerate(with_fences(body.split("\n")), start=offset):
        heading = None if code else re.match(r"(#{1,2})(?!#)\s+(.+?)\s*$", line)
        if heading and heading.group(1) == "#":
            if h1 is not None:
                raise RecordError(path, n, "a second H1; a record has one H1, its headline")
            h1 = heading.group(2)
        elif heading:
            name = heading.group(2)
            if name not in allowed:
                raise RecordError(path, n, f"unknown section {name!r}; the sections are {', '.join('## ' + a for a in sorted(allowed - {LEAD}))}")
            if name in sections:
                raise RecordError(path, n, f"a second ## {name}")
            if h1 is None:
                raise RecordError(path, None, "no H1 before the first section; a record's headline is its H1")
            current = name
            sections[name] = (n + 1, [])
        elif current is not None:
            sections[current][1].append(line)
        elif h1 is not None and LEAD in allowed and (line.strip() or LEAD in sections):
            sections.setdefault(LEAD, (n, []))[1].append(line)
        elif line.strip():
            where = "before the H1" if h1 is None else "between the H1 and the first section"
            raise RecordError(path, n, f"text {where}; it belongs in a section")
    if h1 is None:
        raise RecordError(path, None, "no H1; a record's headline is its H1")
    out = {}
    for name, (start, lines) in sections.items():
        while lines and not lines[0].strip():
            lines, start = lines[1:], start + 1
        out[name] = (start, "\n".join(lines).rstrip())
    return h1, out


QUESTION_ITEM = re.compile(r"- \[(Q\d+)\] \*\*(.+?)\*\*(?:\s+(.*))?")
TICKET_QUESTION = re.compile(rf"({tracker.SLUG.pattern}) (D\d+)")  # a ticket's question, as a turn record names it
TICKET_QUESTION_ITEM = re.compile(rf"- \[{TICKET_QUESTION.pattern}\](.*)")
SUB_ITEM = re.compile(r"\s{2,}- (.*)")
OPTION = re.compile(r"\(([a-z])\)\s+(.*)")
PICK = re.compile(r"\s*\*my pick\*\s*")  # the mark of the option the agent would take
WHY = re.compile(r"Why:\s*(.*)")
BLIND = re.compile(r"Blind:\s*(\S+)")
TICKET = re.compile(rf"Ticket:\s*{TICKET_QUESTION.pattern}\s*")
OPTION_PARTS = {"Gives": "gives", "Costs": "costs", "Leads to": "leads"}
OPTION_PART = re.compile(f"({'|'.join(OPTION_PARTS)}):\\s*(.*)")
RECAP = re.compile(r"Recap:\s*(.*)")
UNBLOCKS = re.compile(r"Unblocks:\s*(.*)")
LINK_TEXT = r"\[(.+?)\]\(([^()\s]+)\)(?::\s*(.*))?\s*"
LEANED_ON = re.compile(LINK_TEXT)  # an artefact an item leans on, as a sub-item of it


def leaned_on(path: Path, n: int, item: dict, sub: str, indent: int) -> dict | None:
    """The part a `- Recap:`, an `- Unblocks:` or a link sub-item adds to `item`, a question or a to-do, or None where
    `sub` is none of them. A recap keeps its lines, so a list or a quote under it renders as one."""
    if r := RECAP.fullmatch(sub):
        if item["recap"] is not None:
            raise RecordError(path, n, f"a second Recap: under {item['tag']}")
        item["recap"] = {"text": r.group(1), "lines": [], "dash": indent}
        return item["recap"]
    if u := UNBLOCKS.fullmatch(sub):
        if item["unblocks"] is not None:
            raise RecordError(path, n, f"a second Unblocks: under {item['tag']}")
        item["unblocks"] = {"text": u.group(1)}
        return item["unblocks"]
    if m := LEANED_ON.fullmatch(sub):
        if m.group(2).startswith("../"):
            raise RecordError(path, n, f"{m.group(2)} is neither a path from the repo root nor an absolute one")
        part = {"text": m.group(3) or "", "link": (m.group(1), m.group(2))}
        item["links"].append(part)
        return part
    return None


def continued(part: dict, line: str) -> None:
    """A line indented deeper than `part`'s `-`, added to it: a recap keeps it as a line of its
    markdown, anything else joins its text."""
    if "lines" in part:
        part["lines"].append(line)
    else:
        part["text"] = f"{part['text']} {line.strip()}".strip()


def recap_of(item: dict) -> str:
    if item["recap"] is None:
        return ""
    r = item["recap"]
    return "\n".join([r["text"], textwrap.dedent("\n".join(r["lines"]))]).strip()


def leans_of(item: dict) -> dict:
    """The fields a question and a to-do share: what the item leans on, and what it unblocks."""
    return {"recap": recap_of(item), "links": links_of(item), "unblocks": item["unblocks"]["text"].strip() if item["unblocks"] else ""}


def links_of(item: dict) -> tuple["Link", ...]:
    return tuple(Link(*part["link"], part["text"]) for part in item["links"])


def read_questions(path: Path, start: int, text: str) -> tuple[Question | TicketQuestion, ...]:
    """`- [Q7] **headline** detail` items, each with `(a) text` options, at least two, as
    sub-items, and what the question leans on: a `Recap: text`, whose deeper lines are its
    markdown, and `[text](path): note` links, its artefacts. `Unblocks: text` says what goes on once
    it is answered. An option may carry `Leads to:`,
    `Gives:` and `Costs:` sub-items of its own, which the page lays out as the columns of the
    question's table of options. A `Ticket: <slug> D3` sub-item puts the ticket's question to the
    user as this one. A line indented deeper than an item's `-` continues it.
    A blind question carries one `Blind: path` sub-item, its test page, and no options. A line back
    at the question's indent once its sub-items began is refused: markdown would show it under the
    question, but continuing the last sub-item would put it inside that option.
    `*my pick*` marks the option the agent would take, and `Why: text` says why, or why it has none.
    An older record's form still reads: a ticket's question as `- [<ticket> D3]` alone, whose words live
    in its ticket (`read_session`)."""
    items: list[dict | TicketQuestion] = []
    part: dict | None = None  # the item or sub-item a continuation line extends
    dash = 0  # the indent of that part's `-`, which a continuation line goes deeper than
    for n, line in enumerate(text.split("\n"), start=start):
        if not line.strip():
            if part is not None and "lines" in part:
                part["lines"].append("")
            continue
        indent = len(line) - len(line.lstrip())
        if m := TICKET_QUESTION_ITEM.fullmatch(line):
            if m.group(3).strip():
                raise RecordError(path, n, f"{m.group(1)} {m.group(2)} is a ticket's question, whose words live in its ticket: "
                                           f"the item is `- [{m.group(1)} {m.group(2)}]` alone")
            items.append(TicketQuestion(m.group(1), m.group(2)))
            part = None
        elif items and isinstance(items[-1], TicketQuestion) and line.startswith(" "):
            raise RecordError(path, n, f"{items[-1].handle} is a ticket's question: its options and detail live in its ticket, not here")
        elif m := QUESTION_ITEM.fullmatch(line):
            part = {"tag": m.group(1), "headline": m.group(2), "text": m.group(3) or "", "options": [], "why": None,
                    "blind": None, "ticket": None, "recap": None, "unblocks": None, "links": [], "line": n}
            items.append(part)
            dash = 0
        elif line.startswith("- "):
            raise RecordError(path, n, "a question is `- [Q7] **headline** detail`")
        elif not items:
            raise RecordError(path, n, "text before the first question")
        elif part is not None and "lines" in part and indent > part["dash"]:
            continued(part, line)
        elif (m := SUB_ITEM.fullmatch(line)) and (op := OPTION_PART.fullmatch(m.group(1))):
            options, key = items[-1]["options"], OPTION_PARTS[op.group(1)]
            if not options or indent <= options[-1]["dash"]:
                raise RecordError(path, n, f"{op.group(1)}: goes under an option, indented deeper than its `- (a)`")
            if key in options[-1]:
                raise RecordError(path, n, f"a second {op.group(1)}: under option ({options[-1]['letter']}) of {items[-1]['tag']}")
            part = options[-1][key] = {"text": op.group(2)}
            dash = indent
        elif m := SUB_ITEM.fullmatch(line):
            item, dash = items[-1], indent
            if o := OPTION.fullmatch(m.group(1)):
                part = {"letter": o.group(1), "text": o.group(2), "dash": indent}
                item["options"].append(part)
            elif w := WHY.fullmatch(m.group(1)):
                if item["why"] is not None:
                    raise RecordError(path, n, f"a second Why: under {item['tag']}")
                part = item["why"] = {"text": w.group(1)}
            elif b := BLIND.fullmatch(m.group(1)):
                if item["blind"] is not None:
                    raise RecordError(path, n, f"a second Blind: under {item['tag']}")
                if b.group(1).startswith("../"):
                    raise RecordError(path, n, f"{b.group(1)} is neither a path from the repo root nor an absolute one")
                item["blind"], part = b.group(1), None
            elif t := TICKET.fullmatch(m.group(1)):
                if item["ticket"] is not None:
                    raise RecordError(path, n, f"a second Ticket: under {item['tag']}")
                item["ticket"], part = qualified.handle(t.group(1), t.group(2)), None
            elif (leaned := leaned_on(path, n, item, m.group(1), indent)) is not None:
                part = leaned
            else:
                raise RecordError(path, n, "a question's sub-item is an option `(a) text`, `Why: text`, `Recap: text`, `Unblocks: text`, "
                                           "a link `[text](path): note`, `Ticket: <slug> D3` or `Blind: path`")
        elif line.startswith(" ") and part is not None and indent > dash:
            continued(part, line)
        elif line.startswith(" ") and indent <= dash:
            raise RecordError(path, n, f"text under {items[-1]['tag']} after its sub-items, which would show inside the last one; "
                                       "what a question leans on beyond its detail line goes in a `- Recap:` sub-item, "
                                       "its lines indented under it")
        else:
            raise RecordError(path, n, "unexpected text in ## Questions")
    questions: list[Question | TicketQuestion] = []
    for item in items:
        if isinstance(item, TicketQuestion):
            questions.append(item)
            continue
        leans = {**leans_of(item), "ticket": item["ticket"] or ""}
        if item["blind"] is not None:
            if item["options"] or item["why"] is not None:
                raise RecordError(path, item["line"], f"{item['tag']} is blind: its options and why live in its test page, not here")
            questions.append(Question(item["tag"], item["headline"], item["text"], blind=item["blind"], **leans))
            continue
        letters = [o["letter"] for o in item["options"]]
        if len(set(letters)) != len(letters):
            raise RecordError(path, item["line"], f"{item['tag']} repeats an option letter")
        options = tuple(Option(o["letter"], PICK.sub(" ", o["text"]).strip(), pick=bool(PICK.search(o["text"])),
                               **{key: o.get(key, {}).get("text", "") for key in OPTION_PARTS.values()}) for o in item["options"])
        if len(options) < 2:
            raise RecordError(path, item["line"], f"{item['tag']} offers {len(options)} option{'s' * (len(options) != 1)}; a question offers at least two, `(a) text` sub-items")
        why = item["why"]["text"] if item["why"] else ""
        questions.append(Question(item["tag"], item["headline"], item["text"], options, why, **leans))
    return tuple(questions)


TODO_ITEM = re.compile(r"- \[(A\d+)\] \*\*(.+?)\*\*(?:\s+(.*))?")


def read_todos(path: Path, start: int, text: str) -> tuple[ToDo, ...]:
    """`- [A2] **headline** detail` items; an indented line continues the detail. What a to-do leans
    on is its sub-items, as a question's: a `Recap: text`, an `Unblocks: text` and `[text](path): note` links."""
    items: list[dict] = []
    part: dict | None = None
    for n, line in enumerate(text.split("\n"), start=start):
        if not line.strip():
            if part is not None and "lines" in part:
                part["lines"].append("")
            continue
        indent = len(line) - len(line.lstrip())
        if m := TODO_ITEM.fullmatch(line):
            part = {"tag": m.group(1), "headline": m.group(2), "text": m.group(3) or "", "recap": None, "unblocks": None, "links": [], "dash": 0}
            items.append(part)
        elif items and part is not None and "lines" in part and indent > part["dash"]:
            continued(part, line)
        elif items and (m := SUB_ITEM.fullmatch(line)):
            part = leaned_on(path, n, items[-1], m.group(1), indent)
            if part is None:
                raise RecordError(path, n, f"{items[-1]['tag']} is a to-do, whose sub-items are what it leans on: "
                                           "a `Recap: text`, an `Unblocks: text` and links `[text](path): note`")
            part.setdefault("dash", indent)
        elif line.startswith(" ") and part is not None:
            continued(part, line)
        else:
            raise RecordError(path, n, "a to-do is `- [A2] **what the user does** detail`")
    return tuple(ToDo(i["tag"], i["headline"], i["text"], **leans_of(i)) for i in items)


TURN_LINK = re.compile(r"\]\(#t\d+\)")


def check_current_forms(path: Path) -> None:
    """The record a turn writes uses only the forms a record is written in now, and its questions
    and to-dos carry what they lean on rather than link a turn for it. Checked as a record is
    written, never as the page renders, since a record is never edited and older ones predate the
    forms."""
    section, marked = "", 0
    for n, line in enumerate(path.read_text().split("\n"), start=1):
        if heading := re.match(r"##\s+(.+?)\s*$", line):
            section = heading.group(1)
        marked = 0 if QUESTION_ITEM.fullmatch(line) else marked + bool(PICK.search(line))
        if section == "Questions" and marked > 1:
            raise RecordError(path, n, "a second *my pick* under one question: mark the one option you would take")
        if section == "Questions" and TICKET_QUESTION_ITEM.fullmatch(line):
            raise RecordError(path, n, "a ticket's question is put to the user as a question of the session's own, written for "
                                       "what they know now: `- [Q8] **the question** detail` with a `- Ticket: <slug> D3` sub-item")
        if section in ("Questions", "To do") and TURN_LINK.search(line):
            raise RecordError(path, n, "a card at the top carries everything it leans on, rather than send the user to a turn: "
                                       "a `- Recap:` sub-item with its lines indented under it, and its artefacts as link "
                                       "sub-items `- [text](path): note`")


LINK_ITEM = re.compile(f"- {LINK_TEXT}")


def read_links(path: Path, start: int, text: str) -> tuple[Link, ...]:
    """`- [text](path): note` items, the path from the repo root or absolute; an indented line
    continues the note."""
    links: list[list[str]] = []
    for n, line in enumerate(text.split("\n"), start=start):
        if not line.strip():
            continue
        if m := LINK_ITEM.fullmatch(line):
            if m.group(2).startswith("../"):
                raise RecordError(path, n, f"{m.group(2)} is neither a path from the repo root, like agent/show/<work>/page.html, "
                                           f"one in the session's own {ARTEFACTS}/, nor an absolute one")
            links.append([m.group(1), m.group(2), m.group(3) or ""])
        elif line.startswith(" ") and links:
            links[-1][2] = f"{links[-1][2]} {line.strip()}".strip()
        else:
            raise RecordError(path, n, "a link is `- [text](path from the repo root, or absolute): note`")
    return tuple(Link(*link) for link in links)


# A line of the user's message that answers an item of the page, in the form the page sends it:
# `Q7: a`, `A3: done`, a note after a comma.
ANSWER_LINE = re.compile(rf"^({TAG.pattern}): *(\S.*?)\s*$", re.M)
# An answer line's value that says the item missed the user, which leaves it waiting for the agent to say it again (RULES.md).
MISSED = re.compile(r"(?i:wait what)\b")


def settle(turns: list[Turn], messages: list[tuple[datetime, str]] = (), plan: tuple[PlanStep, ...] = ()) -> dict[str, Settled]:
    """How each question and to-do that left the top left it: from later turns' frontmatter, then
    from each line of the user's `messages` that answers an item still open in the page's form
    (`ANSWER_LINE`), once a turn has asked it, then from each step of the `plan` that is done and
    names it, which settles what happened rather than an answer: a merge, a worker's result. A
    record wins over a line, since it can word an answer the line did not. A tag no earlier turn
    asked, or one a record already settled, does not parse; the plan is read as it stands, so a tag
    it names that no turn asked settles nothing."""
    asked: dict[str, int] = {}
    settled: dict[str, Settled] = {}
    for turn in turns:
        for how, table in (("answered", turn.answered), ("superseded", turn.superseded)):
            for tag, value in table.items():
                if tag not in asked:
                    raise RecordError(turn.path, line_of(turn.path, tag), f"{how}: {tag} is not a {TAG_KINDS[tag[0]][0]} of an earlier turn")
                if tag in settled:
                    raise RecordError(turn.path, line_of(turn.path, tag), f"{how}: {tag} was already {settled[tag].how} in turn {settled[tag].turn:02d}")
                settled[tag] = Settled(how, value, turn.number)
        for question in turn.questions:
            if isinstance(question, TicketQuestion):
                continue  # a ticket's question may be put to the user again; `held_in_tickets` keeps the latest
            if question.tag in asked:
                raise RecordError(turn.path, None, f"{question.tag} was already asked in turn {asked[question.tag]:02d}")
            asked[question.tag] = turn.number
        for todo in turn.todos:
            if todo.tag in asked:
                raise RecordError(turn.path, None, f"{todo.tag} was already listed in turn {asked[todo.tag]:02d}")
            asked[todo.tag] = turn.number
    linked: set[str] = set()
    for turn in turns:
        for artefact in turn.retired:
            if artefact not in linked:
                raise RecordError(turn.path, line_of(turn.path, artefact), f"superseded: {artefact} is no artefact an earlier turn linked, "
                                                                           "by the path its ## Links wrote")
        linked.update(link.path for link in turn.artefacts)
    for turn in turns:
        for old, new in turn.superseded.items():
            if new not in asked:
                raise RecordError(turn.path, line_of(turn.path, old), f"superseded: {old} names {new}, which no turn asks")
    written = {turn.number: turn.written for turn in turns}
    for at, text in sorted(messages, key=lambda m: m[0]):
        for tag, value in ANSWER_LINE.findall(text):
            if tag in asked and tag not in settled and not MISSED.match(value) and (written[asked[tag]] is None or written[asked[tag]] < at):
                settled[tag] = Settled("answered", value, None)
    for step in walk(plan):
        for tag in (*step.waits, *step.settles) if step.state == "done" else ():
            if tag in asked and tag not in settled:
                settled[tag] = Settled("done", step.text, None)
    return settled


# ---- reading the transcript -------------------------------------------------

# What Claude Code writes as a user entry or a queued command that the user never typed.
NOT_SAID = re.compile(r"\s*(<(task-notification|local-command-\w+|system-reminder|bash-input|bash-stdout|bash-stderr)\b|\[Request interrupted by user)")


def started_in(entries: list[dict]) -> Path | None:
    """The directory the session started in, as its first entry that carries one has it."""
    return next((Path(e["cwd"]) for e in entries if isinstance(e.get("cwd"), str) and e["cwd"]), None)


def said(entries: list[dict]) -> list[tuple[datetime, str]]:
    """What the user said, with when, oldest first: their own prompts and the ones they queued
    mid-turn, and none of what Claude Code writes as the user (images, task notifications, other
    sessions' hand-backs and messages)."""
    return sorted(((when, text) for when, origin, content in prompts(entries)
                   if origin == "human" and (text := message_text(content))), key=lambda m: m[0])


def sent(entries: list[dict]) -> list[tuple[datetime, Sent]]:
    """What others than the user sent into this session, with when, oldest first."""
    return sorted(((when, Sent(peer["name"], peer["text"], peer["session"], peer["failed"])) for when, origin, peers in prompts(entries)
                   if origin == "peers" for peer in peers), key=lambda s: s[0])


def prompted(entry: dict) -> bool:
    """Whether a user entry is one Claude Code wrote as a prompt: not a subagent's own transcript or
    a compaction's summary, and no meta line (a skill's body, an image) unless it has an origin. A
    message from another session or a subagent's hand-back is a meta line with an origin."""
    return entry.get("type") == "user" and not (entry.get("isSidechain") or entry.get("isCompactSummary")) and (
        not entry.get("isMeta") or bool(entry.get("origin")))


def local_commands(entries: list[dict]) -> set[str]:
    """The user entries of the slash commands Claude Code ran itself, which reach no model:
    /reload-plugins, /model, /status. Their output is a `local_command` entry under the command's
    own; a command that prompts the model (a skill) has the prompt there instead."""
    return {str(e["parentUuid"]) for e in entries
            if e.get("type") == "system" and e.get("subtype") == "local_command" and e.get("parentUuid")}


def prompts(entries: list[dict]) -> list[tuple[datetime, str, object]]:
    """Each user entry and queued prompt, with when, the kind of its origin and its content: for messages others
    than the user sent, `peers` and those messages."""
    out, local = [], local_commands(entries)
    for entry in entries:
        if prompted(entry) and entry.get("uuid") not in local:
            content = entry.get("message", {}).get("content")
        elif entry.get("type") == "attachment" and entry.get("attachment", {}).get("type") == "queued_command":
            if entry["attachment"].get("commandMode", "prompt") != "prompt":
                continue
            content = entry["attachment"].get("prompt")
        else:
            continue
        if "timestamp" in entry:
            origin, said_by = ("peers", entry["peers"]) if "peers" in entry else (entry.get("origin", {}).get("kind", "human"), content)
            out.append((datetime.fromisoformat(entry["timestamp"]), origin, said_by))
    return out


def turn_start(entries: list[dict]) -> datetime | None:
    """When the newest turn began: the last prompt Claude Code answered with a turn of its own,
    whoever sent it, the user, a finished task or another session, or else the end of the turn
    before it, where a prompt the transcript marks as none (a scheduled wakeup) started this one.
    Claude Code marks a turn's end with a `turn_duration` line once its Stop hooks let it end, so a
    Stop hook's send-back ends no turn. A message queued mid-turn joins the turn it arrived in, a
    tool result is part of the turn that called the tool, and a local command starts no turn."""
    return max(turn_starts(entries), default=None)


def spoke_in(entries: list[dict]) -> datetime | None:
    """When the turn that holds the user's last message began, read as `turn_start` reads the
    newest: a message queued mid-turn belongs to the turn it arrived in. None where the user has
    said nothing yet."""
    spoken = said(entries)
    if not spoken:
        return None
    return max((at for at in turn_starts(entries) if at <= spoken[-1][0]), default=spoken[-1][0])


def turn_starts(entries: list[dict]) -> list[datetime]:
    """When each turn began, as `turn_start` reads the newest."""
    local = local_commands(entries)
    started = (entry for entry in entries
               if prompted(entry) and entry.get("uuid") not in local and flat(entry.get("message", {}).get("content")))
    ended = (entry for entry in entries if entry.get("type") == "system" and entry.get("subtype") == "turn_duration")
    return [datetime.fromisoformat(entry["timestamp"]) for entry in (*started, *ended) if "timestamp" in entry]


def message_text(content: object) -> str:
    """A prompt as the user typed it: a slash command as `/name args`, pasted text unwrapped."""
    content = flat(content)
    if NOT_SAID.match(content):
        return ""
    if name := re.search(r"<command-name>(.*?)</command-name>", content, re.S):
        args = re.search(r"<command-args>(.*?)</command-args>", content, re.S)
        content = f"{name.group(1)} {args.group(1) if args else ''}"
    return re.sub(r"</?pasted_content\b[^>]*>", "", content).strip()


def written_at(entries: list[dict], directory: Path, turns: list[Turn]) -> dict[int, datetime]:
    """When each record the transcript shows a write for was written: the earliest tool call that
    wrote its path. A later edit, as a send-back asks for, or a read leaves the time where it was."""
    written: dict[int, datetime] = {}
    names = {t.path.name: t.number for t in turns}
    for at, target in writes(entries):
        if target.parts[-3:-1] == (directory.name, "turns") and target.name in names:
            number = names[target.name]
            written[number] = min(at, written.get(number, at))
    return written


def writes(entries: list[dict]) -> Iterator[tuple[datetime, Path]]:
    """Each tool call in the transcript that writes a file, with when, and the path it wrote."""
    for entry in entries:
        if entry.get("type") != "assistant" or "timestamp" not in entry:
            continue
        for block in entry.get("message", {}).get("content") or []:
            if isinstance(block, dict) and block.get("type") == "tool_use" and block.get("name") in WRITES:
                target = (block.get("input") or {}).get(WRITES[block["name"]])
                if isinstance(target, str):
                    yield datetime.fromisoformat(entry["timestamp"]), Path(target)


def pair(messages: list[tuple[datetime, str]], written: list[datetime | None], starts: list[datetime]) -> list[list[str]]:
    """Each record's messages, as `bucket` pairs them. Within a turn, a prompt the next one repeats
    whole and extends past the end of a word, as a resubmission does, is shown as the next
    one; `a` then `also, …` are two messages."""
    return [[m for m, later in zip(said, said[1:] + [""]) if not resubmitted(m, later)] for said in bucket(messages, written, starts)]


def resubmitted(message: str, later: str) -> bool:
    return later.startswith(message) and (len(later) == len(message) or not later[len(message)].isalnum())


T = TypeVar("T")


def turn_of(starts: list[datetime], at: datetime) -> int:
    """Which turn `at` falls in, as an ordinal: the number of turn starts (`turn_starts`, sorted) at
    or before it. A prompt is in the turn it starts, a message queued mid-turn in the turn it
    arrived in."""
    return bisect.bisect_right(starts, at)


def began(starts: list[datetime], at: datetime) -> datetime:
    """When the turn `at` falls in began (`turn_of`); `at` itself before the first start."""
    return starts[i - 1] if (i := turn_of(starts, at)) else at


def bucket(messages: list[tuple[datetime, T]], written: list[datetime | None], starts: list[datetime]) -> list[list[T]]:
    """Each record's messages: each message is on the first record written in the turn it was said
    in, wherever in that turn the record was written, or, where that turn wrote none, in the
    first turn after it that did. A record with no write time pairs none. A message said in a turn
    after the newest record's is on no turn until a later record is written."""
    out: list[list[T]] = [[] for _ in written]
    for when, message in messages:
        for i, at in enumerate(written):
            if at is not None and turn_of(starts, when) <= turn_of(starts, at):
                out[i].append(message)
                break
    return out


# ---- what a turn did: its tool calls and the thinking the transcript kept ----


W = TypeVar("W", Step, Spent)


def worked_for(timeline: list["Turn | Chat"], said_at: list[datetime], steps: list[W], starts: list[datetime]) -> dict[str, tuple[W, ...]]:
    """Each turn's steps, by the id of its block: the steps from the start of the turn of its first
    message, as the page pairs messages with it (`bucket`, over `said_at`, when the user said each),
    to the next block's start. A block with no message of the user's starts where the turn that
    wrote it began, and one with no write time where the record before it was written; a step before
    every block's start belongs to the first. Work from a message on no turn yet is on none either."""
    times = [t.written for t in timeline]
    opened, before = [], None
    for t, said_for in zip(timeline, bucket([(when, when) for when in said_at], times, starts)):
        anchor = said_for[0] if said_for else t.written
        opened.append(began(starts, anchor) if anchor is not None else before)
        before = t.written or before
    newest = max((at for at in times if at is not None), default=None)
    end = next((when for when in said_at if newest is not None and turn_of(starts, when) > turn_of(starts, newest)), None)
    owned: dict[str, list[W]] = {block_id(t): [] for t in timeline}
    latest_first = list(reversed(list(zip(timeline, opened))))
    for step in steps:
        if end is not None and step.at >= end:
            continue
        owner = next((t for t, start in latest_first if start is not None and start <= step.at), timeline[0] if timeline else None)
        if owner is not None:
            owned[block_id(owner)].append(step)
    return {key: tuple(found) for key, found in owned.items()}


def block_id(t: "Turn | Chat") -> str:
    """The id of a turn's block on the page."""
    return f"t{t.key}" if isinstance(t, Turn) else t.key


def log_script(session: "Session") -> str:
    """The tool-call log as the script the page loads: each turn's steps by its block's id, each
    with its line and its request and result whole, the page cutting a long one short."""
    return f"window.toolCalls = {json.dumps({key: [shown(s) for s in steps] for key, steps in session.log.items()}, ensure_ascii=False)}\n"



# ---- the page ---------------------------------------------------------------

ROOT: ContextVar[Path | None] = ContextVar("ROOT", default=None)  # the repo root of the page being rendered
DIRECTORY: ContextVar[Path | None] = ContextVar("DIRECTORY", default=None)  # the directory of the session being rendered
# the hover preview of each question and to-do of the session being rendered, by its tag (`own_previews`)
OWN: ContextVar[dict[str, str]] = ContextVar("OWN", default={})
AGENT = tracker.TICKETS.parent  # the agent repo, from the repo root
# what a qualified tag names, in the agent repo of the page being rendered (`qualified.cites`)
NAMES: ContextVar[Callable[[re.Match], qualified.Cited | None] | None] = ContextVar("NAMES", default=None)

# What `?` opens on, ahead of the keys (keys.js of the house style).
ABOUT = """<template id="about">
  <p>What one session with an agent did. The turns hold its answers, the newest on top, and the scroll bar beside them marks where something waits on you, was answered or landed.</p>
  <p>The question rail holds what waits on you, what you asked and your answers. The right rail holds the agent's own steps and, under them, what there is to look at.</p>
  <p>An answer you give an item is only staged: the review shows all you staged, and sends it to the session as one message.</p>
  <details><summary>where it comes from</summary>
    <p>The agent writes a record as each turn ends, and the page is drawn from the records again. The log is read from the session's transcript.</p>
  </details>
</template>"""


def open_questions(session: Session) -> list[tuple[Turn, Question | TicketQuestion]]:
    """The questions waiting on the user, with the turn that asked each, oldest first: the session's
    own that no later turn answered or superseded, and each ticket's question its ticket holds open. One a later session
    took over waits on that session's page."""
    return [(t, q) for t in session.turns for q in t.questions if waits(q, session.settled)]


def open_todos(session: Session) -> list[tuple[Turn, ToDo]]:
    """The to-dos waiting on the user, with the turn that listed each, oldest first: those no later
    turn answered or superseded."""
    return [(t, d) for t in session.turns for d in t.todos if d.tag not in session.settled]


def own_previews(session: Session) -> dict[str, str]:
    """What a bare `Q7` or `A3` in the page's text shows on hover: its headline, and whether it waits."""
    def state(tag: str) -> str:
        how = session.settled.get(tag)
        return (" · waiting" if how is None else f" · answered {how.value}" if how.how == "answered"
                else f" · replaced by {how.value}" if how.how == "superseded" else f" · went on in {how.value}" if how.how == "taken over"
                else f" · settled by the plan: {how.value}")
    items = [i for t in session.turns for i in (*t.questions, *t.todos) if not isinstance(i, TicketQuestion)]
    return {i.tag: f"{i.tag} · {strip_tags(inline(i.headline, paths=False))}{state(i.tag)}" for i in items}


def waits(q: Question | TicketQuestion, settled: dict[str, Settled]) -> bool:
    """Whether the question waits on the user: one put to them for a ticket while its ticket holds
    it open, and the session's own until it is settled (`settle`)."""
    return q.handle not in settled and (q.open if isinstance(q, TicketQuestion) else not q.ruled)


def held_here(items: Iterable[Question | TicketQuestion | ToDo], settled: dict[str, Settled]) -> list[Question | TicketQuestion | ToDo]:
    """The items but for what a later session took over, which its own page shows."""
    return [i for i in items if i.handle not in settled or settled[i.handle].how != "taken over"]


@dataclass(frozen=True)
class Outcome:
    """How an item that waits no longer left the question rail, as HTML."""

    glance: str  # the answer in a line, for its row among the answered ones and the top of its card
    said: str  # the whole of it, with where it was said, for the turn that asked it
    where: str  # where it was said, under the answer on its card; empty where `glance` says it
    letter: str = ""  # the option picked, where the answer opens with one
    words: str = ""  # what the answer says besides the option
    replaced: bool = False
    answered: bool = True  # not so where the item went with no answer: replaced, or let go by its ticket


def outcome(item: Question | TicketQuestion | ToDo, settled: dict[str, Settled]) -> Outcome | None:
    """None while the item waits on the user."""
    how = settled.get(item.handle)
    if how is None:
        if isinstance(item, ToDo) or waits(item, settled):
            return None
        return ruling(item if isinstance(item, TicketQuestion) else TicketQuestion(*item.ticket.split(), item.named))
    kind = "to do · " if isinstance(item, ToDo) else ""
    if how.how == "superseded":
        link = f'replaced by <a href="#{how.value.lower()}">{how.value}</a>'
        place = f"in turn {how.turn:02d}"
        return Outcome(link, f'<p class="v-meta">{kind}{link} {place}</p>', place, replaced=True, answered=False)
    if how.how == "done":
        said = f"settled by the plan: {inline(how.value)}"
        return Outcome(said, f'<p class="v-meta">{kind}{said}</p>', "", words=said)
    if isinstance(item, ToDo):
        place = where(how, "cleared")
        return Outcome(esc(how.value), f'<p class="v-meta">{kind}{esc(how.value)} · {place}</p>', place, words=esc(how.value))
    first, _, note = how.value.partition(",")
    option = next((o for o in item.options if o.letter == first.strip()), None)
    free = "" if option and how.value == option.letter else f'<p class="v-small free"><span class="v-meta">your answer</span> {esc(how.value)}</p>'
    place = where(how, "answered")
    return Outcome(f"{option.letter} · {inline(option.text)}{f', {esc(note.strip())}' if note.strip() else ''}" if option else esc(how.value),
                   f'{free}<p class="v-meta">{place}</p>', place, *(option.letter, esc(note.strip())) if option else ("", esc(how.value)))


def ruling(c: TicketQuestion) -> Outcome:
    """How a ticket's question that waits no longer was settled: its ruling, as the ticket records it, or that the
    ticket holds it no more."""
    if c.named is None:
        return Outcome("no longer a question of its ticket", f'<p class="v-meta">{esc(c.handle)} is no longer a question of its ticket</p>', esc(c.handle), answered=False)
    if c.named.ruled is None:
        return Outcome("its ticket is done with it unruled", f'<p class="v-meta">{ticket_link(c)} is done with it unruled</p>', ticket_link(c), answered=False)
    place = f"ruled {esc(c.named.ruled)} in {ticket_link(c)}"
    return Outcome(inline(c.named.answer), f'<p class="v-small free"><span class="v-meta">ruling</span> {inline(c.named.answer)}</p>'
                                           f'<p class="v-meta">{place}</p>', place, words=inline(c.named.answer))


def page(session: Session, now: datetime) -> str:
    """The session page, with every path a record writes resolved from the session's repo root."""
    with rendering(session):
        return assemble(view(session), now)


@contextmanager
def rendering(session: Session) -> Iterator[None]:
    """What a record's markdown is rendered against: the session's repo root and directory, and what its tags name."""
    root, names, directory = ROOT.set(session.root), NAMES.set(qualified.cites(session.root / AGENT)), DIRECTORY.set(session.directory)
    own = OWN.set(own_previews(session))
    try:
        yield
    finally:
        OWN.reset(own)
        ROOT.reset(root)
        NAMES.reset(names)
        DIRECTORY.reset(directory)


# ---- the page, as values ----------------------------------------------------


@dataclass(frozen=True)
class Shown:
    """A link from a turn's Links as the page shows it."""

    link: Link
    href: str  # where it opens from the page
    artefact: str  # the file or URL it resolves to on this machine, which the hub finds it by; empty for a ticket file
    key: int | None  # the key that opens it among its turn's artefacts, 1 to 9; None for a ticket file and past the ninth


@dataclass(frozen=True)
class Row:
    """A turn as the page shows it, a numbered one or a chat turn."""

    turn: Turn | Chat
    when: str  # its date, with its time to the minute where the transcript has the turn
    open: bool  # the newest numbered turn, the one the page opens
    # What the page says where it shows no message of the user's: that it pairs none, since the
    # record has no write time; or, from the newest of a run of turns with no message before them,
    # anyone's, that there was none.
    silence: Literal["", "unwritten", "unanswered"]
    links: tuple[Shown, ...]
    spent: Spent | None = None  # None where the transcript shows none of the turn's work
    window: int = 0  # `window_of`

    @property
    def key(self) -> str:
        return self.turn.key

    @property
    def artefacts(self) -> tuple[Shown, ...]:
        return tuple(s for s in self.links if s.artefact)


@dataclass(frozen=True)
class Linked:
    """A link as the right rail lists it, under what it is opened for."""

    shown: Shown
    turn: Turn

    @property
    def group(self) -> str:
        return {"ticket": "tickets", "markdown": "files", "file": "files"}.get(artefact_type(self.shown.link.path)[0], "look")


@dataclass(frozen=True)
class Chapter:
    """A context before the page's own, whose turns the page fetches from the context's page when asked for."""

    directory: Path
    title: str
    turns: int
    span: tuple[str, ...]  # the dates they fall on: one, or the first and the last; none with no turn
    began: str  # when its first turn ended, as `when` says it; empty with no turn
    ended: str  # when its last one did


def chapters_before(directory: Path) -> tuple[Chapter, ...]:
    def read(before: Path) -> Chapter:
        records = own_records(before)
        said = lambda key: sorted({m[1] for path in records if (m := re.search(rf"^{key}: *(\S+)", path.read_text(), re.M))})
        dates = said("date")
        ends = [f"{at.astimezone():%Y-%m-%d %H:%M}" for at in sorted(map(datetime.fromisoformat, said("written")))] or dates or [""]
        return Chapter(before, title_of(before), len(records), ends_of(dates), ends[0], ends[-1])
    return tuple(read(before) for before in sessions_before(directory) if (before / PAGE).is_file())


def ends_of(dates: list[str]) -> tuple[str, ...]:
    return tuple(dates) if len(dates) < 2 else (dates[0], dates[-1])


@dataclass(frozen=True)
class View:
    """A session as its page shows it."""

    session: Session
    rows: tuple[Row, ...]  # newest first, each chat turn among the numbered ones by its time
    waiting: tuple[tuple[Turn, Question | TicketQuestion], ...]  # open_questions
    todos: tuple[tuple[Turn, ToDo], ...]  # open_todos
    span: tuple[str, ...]  # as a chapter's, over every context's turns
    asked: tuple[Asked, ...] = ()  # what the user asked to understand something, in this context and those before it, the newest turn first
    behind: Behind = Behind()
    before: tuple["Chapter", ...] = ()  # the contexts this one goes on from, the last one first

    @property
    def links(self) -> tuple[Linked, ...]:
        """What the turns link, the newest turn's first, each once, as the newest turn that links it names it."""
        found: dict[str, Linked] = {}
        for r in self.rows:
            for s in r.links:
                found.setdefault(s.artefact or file_part(s.href), Linked(s, r.turn))
        return tuple(found.values())


def view(session: Session) -> View:
    timeline = in_order(list(session.turns), list(session.chats))
    shown = list(reversed(timeline))
    newest = max(session.turns, key=lambda t: t.number, default=None)
    hinted = [unanswered(t) and not (newer is not None and unanswered(newer)) for newer, t in zip([None, *shown], shown)]
    rows = tuple(
        Row(t, when(t), t is newest, "unwritten" if t.written is None else "unanswered" if hint else "",
            shown_links(t, session.root, session.directory) if isinstance(t, Turn) else (), spent := session.spent.get(block_id(t)), window_of(session, spent))
        for t, hint in zip(shown, hinted))
    before = chapters_before(session.directory)
    dates = sorted({*(r.when[:10] for r in rows), *(day for c in before for day in c.span)})
    contexts = contexts_of(session.directory)
    return View(
        session=session,
        rows=rows,
        waiting=tuple(open_questions(session)),
        todos=tuple(open_todos(session)),
        span=ends_of(dates),
        before=before,
        asked=tuple(sorted(questions_of(contexts), key=lambda q: q.at, reverse=True)),
        behind=behind(contexts),
    )


def window_of(session: Session, spent: Spent | None) -> int:
    """The most tokens the turn's context could hold; 0 where nothing says, or where it held more than the session's window
    does now, so that it ran on another model."""
    return session.window if spent and 0 < spent.context_tokens <= session.window else 0


def shown_links(turn: Turn, root: Path, directory: Path) -> tuple[Shown, ...]:
    """A turn's links, the artefacts among them keyed in order and resolved from `root`, or from the
    session's `directory` for one under its `show/`."""
    shown, keys = [], itertools.count(1)
    for link in turn.links:
        key = None if link.ticket else next(keys)
        shown.append(Shown(link, href(link.path, root, directory), "" if link.ticket else resolved(link.path, root, directory),
                           key if key is not None and key <= 9 else None))
    return tuple(shown)


def unanswered(t: Turn | Chat) -> bool:
    """Whether the transcript shows the turn and no message before it, on a turn of the session's own."""
    return t.written is not None and not t.messages and not t.sent and t.path.name != CARRIED


def when(t: Turn | Chat) -> str:
    """The turn's date and time to the minute, from the transcript where it has the turn, which
    keeps the two on one clock; the record's own date where it hasn't."""
    return f"{t.written.astimezone():%Y-%m-%d %H:%M}" if t.written else t.date


# ---- the page, as HTML ------------------------------------------------------


def assemble(v: View, now: datetime) -> str:
    session = v.session
    body = "".join(chat_run(list(rows)) if quiet else "".join(chat_row(r) if isinstance(r.turn, Chat) else turn_section(r, session.settled) for r in rows)
                   for quiet, rows in itertools.groupby(v.rows, automatic))
    title = inline(session.title)
    name = (f'<span class="sep">|</span><span class="name" id="session-name" title="the session\'s short name">{esc(session.name)}</span>'
            if session.name else "")
    copies = f"copy what the session is called; its context's id is {session.id}" if session.called else f"copy the session id: {session.id}"
    held = account_name(session.directory)
    account = (f'<span class="sep">|</span><span class="account" id="session-account" title="the Claude Code account the session runs on">{esc(held)}</span>'
               if held else "")
    return f"""<!doctype html>
<html lang="en" data-kind="session-page">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(strip_tags(title))} · session page</title>
<style>{house_css()}{(HERE / "page.css").read_text()}{(HERE / "log.css").read_text()}{(HERE / "asks.css").read_text()}{(HERE / "scroll-bar.css").read_text()}</style>
<script>{SCRIPTS["schemes"].read_text()}</script>
<script>{SCRIPTS["keys"].read_text()}</script>
</head>
<body>
{GLYPHS}
<header class="bar" data-keys="below">
  <span class="v-meta where"><span title="the repo the session runs in">{esc(session.repo.name)}</span><span class="sep">/</span><button class="id" id="session-id" data-session="{esc(session.directory.name)}" data-copy="{esc(session.called or session.id)}" title="{esc(copies)}">{esc(session.called or session.id[:8])}</button>{name}{account}</span>{newest_control(v.rows)}
  <button class="icon" id="scheme" aria-label="colour scheme" aria-keyshortcuts="I">
    <svg class="sun" viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M2 12h2M20 12h2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg>
    <svg class="moon" viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"><path d="M20.5 14.5A8.5 8.5 0 0 1 9.5 3.5a8.5 8.5 0 1 0 11 11z"/></svg>
  </button>
</header>
<nav class="views" id="views" aria-label="what the page shows">
  <button type="button" data-view="turns" aria-controls="turns-pane">Turns</button>
  <button type="button" data-view="question-rail" aria-controls="{QUESTIONS}">Question rail <b class="v-num"></b></button>
  <button type="button" data-view="right-rail" aria-controls="right-rail">Right rail</button>
</nav>
<main class="panes">
  <div class="left">
    <div class="pane" id="turns-pane">
      <section class="intro">
        <h1 class="v-title">{title}</h1>{handoffs(session)}
{meta_line(v, now)}
      </section>
      <section class="turns" aria-label="turns">
        {body}{context_ends(v)}
      </section>
    </div>{scroll_bar(v)}
  </div>
  <div class="side">{question_rail(v)}{right_rail(v, now)}
  </div>
</main>
{card_dialog(v)}
{ABOUT}{earlier_list(session, now)}
<div class="toast" id="toast" role="status" aria-live="polite"></div>
<script type="application/json" id="sources">{sources(v)}</script>
<script>{(HERE / "asks.js").read_text()}</script>
<script>{(HERE / "page.js").read_text()}</script>
<script>{(HERE / "scroll-bar.js").read_text()}</script>
<script>{(HERE / "log.js").read_text()}</script>
<script>{(HERE / "keys.js").read_text()}</script>
</body>
</html>
"""


def sources(v: View) -> str:
    """What the copy keys and buttons copy, as JSON: each turn's record as written, by the id of its block, and the
    whole session as one conversation (`conversation`), under `session` without its metadata and under `session-meta`
    with it. Every `<` is escaped, so nothing a record quotes ends the script element the JSON sits in, `</script>` or
    a comment's opening before a `<script>`."""
    turns = {block_id(r.turn): r.turn.path.read_text() for r in reversed(v.rows)}
    whole = {"session": conversation(v, metadata=False), "session-meta": conversation(v, metadata=True)}
    return json.dumps({**turns, **whole}).replace("<", "\\u003c")


FRONTMATTER = re.compile(r"---\n(.*?\n)?---\n", re.S)


def conversation(v: View, metadata: bool) -> str:
    """The session as one markdown document, oldest turn first, a rule between turns: its title, then for each turn
    what the user and others sent it and the agent's record, each under a bold label saying who. With
    `metadata`, the session's id, repo and dates under the title, when the turn began on the user's first message,
    when it ended and what its requests took on the agent's, and a numbered record's frontmatter but its date, which
    the label already says, as a YAML block."""
    s = v.session
    head = [f"# {s.title}"] if s.title else []
    if metadata:
        head.append(" · ".join([f"session {s.id}", s.repo.name, *([" – ".join(v.span)] if v.span else [])]))
    turns = []
    for r in reversed(v.rows):
        t, parts = r.turn, []
        for i, message in enumerate(() if r.silence else t.messages):
            began = f" · {r.spent.at.astimezone():%Y-%m-%d %H:%M}" if metadata and r.spent and i == 0 else ""
            parts.append(f"**User**{began}\n\n{message.strip()}")
        for p in t.sent:
            sender = f"session {p.name}" if p.session and p.name else p.who
            parts.append(f"**{sender[0].upper()}{sender[1:]}**\n\n{p.text.strip()}")
        text = t.path.read_text()
        m = FRONTMATTER.match(text)
        body = text[m.end():] if m else text
        label = f"**Agent** · turn {t.key}" if isinstance(t, Turn) else "**Agent**"
        if metadata:
            label += f" · {r.when}" + (f" · {spent_line(r.spent)}" if r.spent else "")
            if isinstance(t, Turn) and (front := re.sub(r"^date:.*\n", "", m.group(1) or "", flags=re.M) if m else ""):
                label += f"\n\n```yaml\n{front}```"
        parts.append(f"{label}\n\n{body.strip()}")
        turns.append("\n\n".join(parts))
    return "\n\n---\n\n".join(filter(None, ["\n\n".join(head), *turns])) + "\n"


def spent_line(s: Spent) -> str:
    """What a turn's requests took, in one line of text."""
    uncached = s.cache_write_tokens + s.input_tokens
    return f"tokens: {tokens(s.cache_read_tokens)} cached in, {tokens(uncached)} uncached in, {tokens(s.output_tokens)} out"


def meta_line(v: View, now: datetime) -> str:
    """The line under the title: how many turns, the dates they fall on, and when the page was
    rendered, each an icon and its value, what it is in its tooltip."""
    turns = len(v.rows) + sum(c.turns for c in v.before)
    today = bool(v.span) and v.span[-1] == f"{now:%Y-%m-%d}"
    items = [item("turns", f"{turns} turn{'s' * (turns != 1)}", str(turns))]
    if v.span:
        items.append(item("calendar", "The days the turns fall on", " – ".join(v.span)))
    items.append(item("clock", f"Rendered {now:%Y-%m-%d %H:%M}", f"{now:%H:%M}" if today else f"{now:%Y-%m-%d %H:%M}"))
    if v.rows:
        items.append(copy_session())
    if v.session.earlier:
        items.append(earlier_control(len(v.session.earlier)))
    return f'\n        <p class="v-meta meta" id="meta" data-keys="below">{"".join(items)}</p>'


def earlier_control(count: int) -> str:
    """The number of earlier sessions on this one's subject, which opens their list (`earlier_list`)."""
    says = f"{count} earlier session{'s' * (count != 1)} on this subject"
    return (f'<span class="m"><button type="button" class="earlier-open" id="earlier-open" aria-controls="earlier" aria-expanded="false" '
            f'aria-keyshortcuts="e" aria-label="{says}"{tip(says + " (e)" + chr(10) + "The agent has not been told.")}>{ICONS["history"]}{count}</button></span>')


def earlier_list(session: Session, now: datetime) -> str:
    """The earlier sessions on this one's subject, the most relevant first, over the page: how long ago each was last
    active, what it came to, linked to its page, what of it may matter here, and its date and title."""
    if not session.earlier:
        return ""
    def copy_button(what: str, text: str, key: str, says: str, word: str = "") -> str:
        return (f'<button type="button" class="earlier-copy" data-what="{what}" data-copy="{esc(text)}" aria-keyshortcuts="{key}" '
                f'aria-label="{esc(says.split(chr(10))[0])}"{tip(says)}>{COPY_ICON}{word}</button>')
    def entry(e: EarlierNote) -> str:
        line = strip_links(inline(e.line, paths=False))  # which sits in a link of its own
        line = f'<a class="earlier-line" href="{esc(Path(e.page).as_uri())}">{line}</a>' if e.page else f'<span class="earlier-line">{line}</span>'
        one = copy_button(e.id, earlier_text(e), "y", "Copy this one (y)\nIts title, date and id, the note, and where to read it.")
        return (f'<li tabindex="-1" data-id="{esc(e.id)}"><span class="ago">{ago(datetime.fromisoformat(e.last), now)}</span>{line}{one}'
                f'<p>{inline(e.why, paths=False)}</p><span class="src"><time>{esc(e.last[:10])}</time> {esc(e.title)}</span></li>')
    every = "Earlier sessions on this subject, the most relevant first:\n\n" + "\n\n".join(map(earlier_text, session.earlier))
    return f"""
<div class="earlier" id="earlier" role="dialog" aria-label="Earlier sessions on this subject" tabindex="-1" hidden>
  <ol>{"".join(map(entry, session.earlier))}</ol>
  <div class="foot" data-keys="below">{copy_button("all", every, "E", "Copy all of them (E)", "copy all")}{copy_button("ids", chr(10).join(e.id for e in session.earlier), "i", "Copy the session ids, one per line (i)", "only the ids")}</div>
</div>"""


def earlier_text(e: EarlierNote) -> str:
    """An earlier session as it is pasted into any other."""
    return f"{e.title} (session {e.id}, last active {e.last[:10]})\n{e.line}\n{e.why}\nRead it in {e.text}"


def ago(then: datetime, now: datetime) -> str:
    days = (now.date() - then.astimezone().date()).days
    return "today" if days < 1 else f"{days} d ago" if days < 14 else f"{days // 7} wk ago"


def copy_session() -> str:
    """The last item of the meta line: the buttons that copy the whole session as markdown, as `Y` and `M` do,
    without its metadata and with it."""
    plain = tip("Copy the session as markdown (Y)\nEvery message and every turn the page shows, oldest first.")
    meta = tip("Copy it with its metadata (M)\nEach turn's times and tokens, and each record's frontmatter.")
    return ('<span class="m copy-session">'
            f'<button type="button" class="copy-all" data-source="session" aria-label="copy the session as markdown" aria-keyshortcuts="Y"{plain}>{COPY_ICON}{ICONS["md"]}</button>'
            f'<button type="button" class="copy-all" data-source="session-meta" aria-label="copy it with its metadata" aria-keyshortcuts="M"{meta}>+{ICONS["meta"]}</button></span>')


def item(icon: str, says: str, value: str) -> str:
    """A value of the meta line: its icon, then the value, and what it is in the tooltip."""
    return f'<span class="m"{tip(says)}><span role="img" aria-label="{esc(says)}">{ICONS[icon]}</span>{esc(value)}</span>'


def handoffs(session: Session) -> str:
    """The links to the page of each session that continued from this one, and to the copy of the page of the session it
    forks, as their file URLs, which the hub routes to their units: each an icon and the session's title where it has one,
    what kind of link it is in its tooltip. Nothing where none is there."""
    def line(icon: str, kind: str, other: str, page: Path, title: str, detail: str) -> str:
        text = inline(title, paths=False) if title else esc(other[:8])
        return (f'<span class="handoff"{tip(f"{kind}{chr(10)}{detail}{other}")}><span role="img" aria-label="{esc(kind)}">{ICONS[icon]}</span>'
                f'<a href="{esc(page.as_uri())}">{text}</a></span>')
    def handoff(icon: str, kind: str, other: str, detail: str) -> str:
        return line(icon, kind, other, session.others[other] / PAGE, session.titles.get(other, ""), detail)
    lines = [handoff("following", "A session that continues this one", s, "It picked up a handoff this one wrote.\n") for s in session.following]
    if fork := session.forked:
        title = fork.title or f"session {fork.session[:8]}"
        pulled = f" as pulled {fork.pulled.astimezone():%Y-%m-%d %H:%M}" if fork.pulled else ""
        lines.append(line("fork", f"Forks a session of {fork.host}", fork.session, fork.page, title,
                          f"This one started from its transcript{pulled}.\n"))
    return f'\n      <p class="handoffs" id="handoffs">{"".join(lines)}</p>' if lines else ""


def context_ends(v: View) -> str:
    """Where each context began, on the line of the turns: the handoff it began from, and the control that puts the turns of
    the one before it below. page.js shows the first, and each other one once the turns above it are there."""
    starts = [v.session.directory, *(c.directory for c in v.before)]
    titles = [v.session.title, *(c.title for c in v.before)]
    def end(n: int, c: Chapter) -> str:
        page, handoff = c.directory / PAGE, starts[n] / HANDOFF
        relative = urllib.parse.quote(os.path.relpath(page, v.session.directory))
        began = f'<a href="{esc(handoff.as_uri())}">handoff</a>' if handoff.is_file() else ""
        renamed = f'<span>before it: {inline(c.title, paths=False)}</span>' if c.title and c.title != titles[n] else ""
        count = f"{c.turns} earlier turn{'s' * (c.turns != 1)}"
        return (f'<div class="context-end" data-context="{esc(c.directory.name)}" data-page="{esc(relative)}"{" hidden" * (n > 0)}><p class="stop v-meta"><span>fresh context</span>{began}{renamed}</p>'
                f'<a class="earlier-turns" href="{esc(page.as_uri())}">{ICONS["down"]}{count}<span class="v-meta">{" – ".join(c.span)}</span></a></div>')
    return "".join(end(n, c) for n, c in enumerate(v.before))


def scroll_bar(v: View) -> str:
    """The turns' scroll bar: a mark for each turn, in their order, which scroll-bar.js places at the turn's own height and
    puts the questions and what landed on (`marks_of`), and at its foot the control that goes on to the context before."""
    marks = marks_of(v)
    ticks = "".join(f'<a class="tick" href="#{block_id(r.turn)}" tabindex="-1" data-when="{esc(r.when)}"'
                    f'{f" data-marks={chr(34)}{esc(json.dumps(on, ensure_ascii=False))}{chr(34)}" if (on := marks.get(block_id(r.turn))) else ""}>'
                    f'<span class="of">{"" if isinstance(r.turn, Chat) else f"Turn {r.key}"}</span> <span class="hl">{esc(headline(r.turn))}</span></a>' for r in v.rows)
    more = f'<button type="button" class="scroll-bar-more" id="scroll-bar-more" aria-label="show the earlier turns"{tip("Show the earlier turns")}>{ICONS["down"]}</button>' if v.before else ""
    return f'\n    <nav class="scroll-bar" id="scroll-bar" aria-label="the turns, as their scroll bar"><span class="thumb"></span>{ticks}</nav>{more}' if v.rows or v.before else ""


def marks_of(v: View) -> dict[str, list[dict[str, str]]]:
    """What the scroll bar marks at each turn, by its block's id: the questions and to-dos it put to the user, open or
    answered, and what landed by its end."""
    text = lambda html_text: " ".join(html.unescape(strip_tags(html_text)).split())
    marks: dict[str, list[dict[str, str]]] = {}
    settled = v.session.settled
    for t in v.session.turns:
        for item in (*t.questions, *t.todos):
            out = outcome(item, settled)
            if out is None or out.answered:
                how = settled.get(item.handle)
                state = {"kind": "open"} if out is None or how and how.how == "taken over" else {"kind": "answered", "answer": text(out.glance)}
                marks.setdefault(block_id(t), []).append({"item": item.handle, "words": text(inline(item.headline)), **state})
    for step in walk(v.session.plan):
        if step.state == "done" and step.landed and (at := landed_at(step.landed, v)):
            marks.setdefault(at, []).append({"kind": "landed", "words": text(inline(step.text)), "when": step.landed})
    return marks


def landed_at(landed: str, v: View) -> str:
    """The block of the turn a step landed in: the first to end after it, or the newest, which may be under way still.
    Empty where a context before this one holds it."""
    by = lambda moment: moment if len(moment) > len("YYYY-MM-DD") else f"{moment} 24"  # a date alone is that day's end
    if not v.rows or v.before and by(landed) <= by(v.before[0].ended):
        return ""
    return block_id(next((r.turn for r in reversed(v.rows) if by(r.when) >= by(landed)), v.rows[0].turn))


def headline(t: Turn | Chat) -> str:
    """What names a turn: its record's headline, or the first line of a chat turn's reply."""
    return first_line(t.reply) if isinstance(t, Chat) else html.unescape(strip_tags(inline(t.headline)))


def right_rail(v: View, now: datetime) -> str:
    """The agent's steps, under the links to the sessions that continued this one, then the threads found at the handoff, then
    what there is to look at, whose name the head takes where no step stands above it (page.css)."""
    session = v.session
    later = "".join(session_end(session, s) for s in session.following)
    return f"""
  <aside class="right-rail" id="right-rail" aria-label="right rail">
    <div class="right-rail-head" data-keys="below"><h2 class="v-meta"><span class="of-steps">steps</span><span class="of-look">to look at</span></h2><button type="button" class="ib fold" id="fold-right-rail" aria-keyshortcuts="Q" aria-expanded="true" aria-label="fold the right rail"{tip("Fold the right rail" + chr(10) + "The question rail gets the room.")}>{ICONS["right"].replace('class="ico"', 'class="ico when-open"')}{ICONS["left"].replace('class="ico"', 'class="ico when-folded"')}</button></div>{later}{steps(v, now)}
    <aside id="{COLUMN}" aria-label="to look at"><h2 class="v-meta">to look at</h2>{to_look_at(v.links) or '<p class="v-meta">no turn links anything yet</p>'}</aside>
  </aside>"""


ABOUT_SEVEN = 7  # the artefacts the right rail shows before the rest is asked for


def to_look_at(links: tuple[Linked, ...]) -> str:
    """What the turns link, the newest turn's first: what a reader looks at, the newest turns' shown and the rest folded,
    then the files and the tickets, folded."""
    look = [l for l in links if l.group == "look"]
    by_turn = [list(ls) for _, ls in itertools.groupby(look, lambda l: l.turn.key)]
    shown = whole_turns([len(ls) for ls in by_turn])
    first, rest = (list(itertools.chain(*part)) for part in (by_turn[:shown], by_turn[shown:]))
    more = link_fold("earlier", f"{len(rest)} more", between_turns(rest), "", rest) if rest else ""
    folds = "".join(link_fold(name, f"{len(some)} {name.removesuffix('s') if len(some) == 1 else name}",
                              ", ".join(html.unescape(strip_tags(inline(l.shown.link.text, paths=False))) for l in some), ICONS[icon], some)
                    for name, icon in (("files", "file"), ("tickets", "ticket")) if (some := [l for l in links if l.group == name]))
    return (f'\n    <section class="linked look">{link_rows(first)}{more}</section>' if look else "") + folds


def whole_turns(sizes: list[int]) -> int:
    """How many of the newest turns to show, given how many artefacts each links: the number of whole turns, one at
    least, whose artefacts come closest to ABOUT_SEVEN, the fewer turns where two come as close."""
    return min(range(1, len(sizes) + 1), key=lambda n: abs(sum(sizes[:n]) - ABOUT_SEVEN), default=0)


def between_turns(links: list[Linked]) -> str:
    newest, oldest = links[0].turn.key, links[-1].turn.key
    return f"turn {newest}" if newest == oldest else f"turns {oldest} to {newest}"


def link_rows(links: list[Linked]) -> str:
    return f'<ul>{"".join(map(link_row, links))}</ul>'


def link_fold(name: str, count: str, holds: str, icon: str, links: list[Linked]) -> str:
    return (f'\n    <details class="more-links linked {name}" id="links-{name}"><summary class="fold-head">{FOLD_CHEVRON}{icon}<span class="count">{count}</span>'
            f'<span class="preview">{esc(holds)}</span></summary>{link_rows(links)}</details>')


def link_row(l: Linked) -> str:
    host = urllib.parse.urlsplit(l.shown.link.path).hostname if artefact_type(l.shown.link.path)[0] == "outside" else ""
    where = f' <span class="host">{esc(host.removeprefix("www."))}</span>' if host else ""
    return (f'<li{" class=outside" if host else ""}>{type_icon(l.shown.link.path)}<span class="name">{artefact(l.shown, "artefact")}{where}</span>'
            f'<a class="v-num turn-ref" href="#t{l.turn.key}"{tip(f"Turn {l.turn.key} links it" + chr(10) + strip_tags(inline(l.turn.headline)))}>{l.turn.key}</a></li>')


STEPS_SHOWN = 5  # of a group, before the rest is asked for


def steps(v: View, now: datetime) -> str:
    """The plan's steps still to do, in two groups: those under way or run by something in the background, under what the
    agent does this moment (`now_entry`), and those to come, which show unfolded where they are all there is; and under them the threads found at the handoff. A step whose questions were all answered waits on nothing, whatever the plan still says."""
    plan, waiting = v.session.plan, {q.handle for _, q in v.waiting} | {d.tag for _, d in v.todos}
    undone = [replace(s, state="next") if s.state == "wait" and not waiting.intersection(s.waits) else s for s in walk(plan) if s.state != "done"]
    under_way = [s for s in undone if s.state == "doing" or s.jobs]
    planned = [s for s in undone if s not in under_way]
    threads = found_at_handoff(v.session)
    return (f'\n    <section class="steps{"" if undone or threads else " none"}" aria-label="steps">'
            + step_group("now", under_way, True, f'<li class="s-live">{now_entry(plan, now)}</li>')
            + (step_group("planned", planned, not under_way) if planned else "") + threads + "</section>")


def step_group(name: str, some: list[PlanStep], opened: bool, first: str = "") -> str:
    rows = [step_row(s) for s in some]
    rest = rows[STEPS_SHOWN:]
    more = (f'<details class="more-links" id="steps-{name}-more"><summary class="fold-head">{FOLD_CHEVRON}<span>{len(rest)} more</span></summary><ul>{"".join(rest)}</ul></details>'
            if rest else "")
    return (f'<details class="more-links s-group{"" if some else " none"}" id="steps-{name}"{" open" if opened else ""}><summary class="fold-head">{FOLD_CHEVRON}<span>{name}</span>'
            f'<b class="v-num">{len(some) or ""}</b></summary><ul>{first}{"".join(rows[:STEPS_SHOWN])}</ul>{more}</details>')


def step_row(step: PlanStep) -> str:
    """A plan step: its state's mark, its words, what runs it and what to look at for it."""
    jobs = "".join(f'<span class="s-job v-meta"{tip("Runs in the background" + chr(10) + "whether or not a turn does")}>{ICONS["term"]}{esc(j)}</span>' for j in step.jobs)
    see = "".join(f'<a class="s-link" href="{esc(href(path))}" target="_blank" rel="noopener" {ARTEFACT}="{esc(resolved(path, ROOT.get(), DIRECTORY.get()))}"'
                  f'{tip(artefact_type(path)[1] + chr(10) + path)}>{ICONS[artefact_type(path)[0]]}</a>' for path in step.see)
    return (f'<li class="s-{step.state}"><i{tip(STATE_TIPS[step.state])}></i><span class="s-txt"><span class="s-words">{inline(step.text)}</span>{jobs}</span>{see}</li>')


def now_entry(plan: tuple[PlanStep, ...], now: datetime) -> str:
    """The first row of the steps under way, which opens the log: what the agent is doing, which log.js writes while a turn is
    under way. Where that row stands by itself (log.js), it says between turns what runs in the background."""
    background = [step for step in walk(plan) if step.jobs and step.state != "done"]
    more = f" and {len(background) - 1} more" if len(background) > 1 else ""
    between = (f'<span class="between"{tip("Runs in the background" + chr(10) + "whether or not a turn does")}>{ICONS["term"]}'
               f'<span>{strip_links(inline(background[0].text))}{more}</span></span>') if background else ""
    return (f'<button type="button" class="now{" runs" if between else ""}" id="now" aria-controls="log" aria-expanded="false" '
            f'aria-keyshortcuts="l" data-src="{LOG}?{now:%Y%m%d%H%M%S%f}" data-live="{LIVE}"{tip("Under way now" + chr(10) + "Opens its log.")}>'
            f'<span class="now-line"></span>{between}</button>')


def found_at_handoff(session: Session) -> str:
    """The user's threads the context before left without a home (`found_threads.py`), under a line that says how many were found
    and how many became a ticket: the filed ones, then those that got no ticket or whose ticket left its tracker again, each with
    its words and the reason. `data-find` is what page.js keeps that it was opened by."""
    threads = session.threads
    if threads is None:
        return ""
    if not threads.ended or threads.failed:
        says = (f"The context before could not be read for threads of yours that no ticket holds: {esc(threads.failed)}" if threads.failed else
                f"The context before is being read for threads of yours that no ticket holds, since {threads.at:%H:%M}.")
        return f'\n    <p class="t-thread">{says}</p>'
    if not threads.found:
        return ""

    def row(t: Thread) -> str:
        title = f'<a href="{esc(Path(t.ticket).as_uri())}" target="_blank" rel="noopener">{esc(t.title)}</a>' if t.ticket and not t.left else esc(t.title)
        return f'<p class="t-thread">{title}<q>{esc(t.words)}</q><span>{esc(t.left or t.note)}</span></p>'

    tickets, others = [t for t in threads.found if not t.dropped], [t for t in threads.found if t.dropped]
    found = len(threads.found)
    became = "none became a ticket" if not tickets else f"{len(tickets)} became {'a ticket' if len(tickets) == 1 else 'tickets'}"
    says = tip("Threads of yours that no ticket held" + chr(10) + "At the handoff, what you typed in the context before was read for them.")
    without = '<p class="t-thread-head v-meta">no ticket, and why</p>' if others else ""
    return (f'\n    <details class="more-links threads" id="threads" data-find="{esc(session.previous)}"><summary class="fold-head"{says}>{FOLD_CHEVRON}'
            f'<span>{found} thread{"s" if found > 1 else ""} found at the handoff, {became}</span><span class="ask-state" role="img" aria-label="Not opened yet"></span></summary>'
            f'{"".join(map(row, tickets))}{without}{"".join(map(row, others))}</details>')


def session_end(session: Session, other: str) -> str:
    """A link at the head of the right rail to the page of a session this one was continued in."""
    title = session.titles.get(other) or other[:8]
    return (f'\n    <a class="tl-end next" href="{esc((session.others[other] / PAGE).as_uri())}" title="Continued in: {esc(strip_tags(inline(title)))} · {esc(other)}">'
            f'<svg viewBox="0 0 14 14" width="12" height="12" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" '
            f'stroke-linejoin="round" aria-hidden="true"><path d="M3 8.5 7 4.5l4 4"/></svg>'
            f'<span class="title">{esc(strip_tags(inline(title)))}</span></a>')


def first_line(markdown: str) -> str:
    """The first line of text a markdown document shows, its markup gone: what a mark opens there may close lines later."""
    for token in MARKDOWN.parse(markdown, {"paths": False}):
        shown = token.content if token.type in ("fence", "code_block") else "".join(
            "\n" if t.type in ("softbreak", "hardbreak") else t.content for t in token.children or ())
        if shown.strip():
            return shown.strip().splitlines()[0]
    return ""


def newest_control(rows: tuple[Row, ...]) -> str:
    """The control that takes the reader to the newest turn, named by its number, or by its time
    where it has none, which the page marks while a turn has arrived that the reader has not reached. It
    sits in the question rail's head, and in the bar on a phone; nothing where there is no turn."""
    if not rows:
        return ""
    numbered = isinstance(rows[0].turn, Turn)
    label = f"turn {rows[0].key}" if numbered else rows[0].when
    return (f'<button class="newest" data-newest aria-keyshortcuts="N" aria-label="the newest turn, {label}"'
            f'{tip(f"The newest turn: {label}" + chr(10) + "Takes the turns there; N does too.")}>'
            f'<span class="dot" aria-hidden="true"></span>{ICONS["newest"]}{f'<span class="v-num">{rows[0].key}</span>' if numbered else ""}</button>')


def opening_key(s: Shown) -> str:
    """The key that opens a link, where one does."""
    return f'<kbd class="n">{s.key}</kbd>' if s.key else '<span class="n"></span>'


def artefact(s: Shown, cls: str) -> str:
    """A link from a turn's Links, an artefact carrying the path the hub finds it by; a ticket file
    carries none, since the hub marks no ticket."""
    link = s.link
    title = strip_tags(inline(link.text, paths=False)) + (f": {strip_tags(inline(link.note))}" if link.note else "")
    marked = f' {ARTEFACT}="{esc(s.artefact)}"' if s.artefact else ""
    return (f'<a class="{cls}" href="{esc(s.href)}"{marked} target="_blank" '
            f'rel="noopener" title="{esc(title)}">{inline(link.text, paths=False)}</a>')


def svg(d: str, size: int = 16) -> str:
    return (f'<svg class="ico" viewBox="0 0 24 24" width="{size}" height="{size}" fill="none" stroke="currentColor" stroke-width="1.7" '
            f'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{d}</svg>')


# Lucide's paths (ISC licence), the set the prototype of this column was drawn with.
ICONS = {
    "check": svg('<path d="M20 6 9 17l-5-5"/>'),
    "done": svg('<path d="M20 6 9 17l-5-5"/>', 15),
    "x": svg('<path d="M18 6 6 18"/><path d="m6 6 12 12"/>'),
    "wait": svg('<path d="M5 22h14"/><path d="M5 2h14"/><path d="M17 22v-4.172a2 2 0 0 0-.586-1.414L12 12l-4.414 4.414A2 2 0 0 0 7 17.828V22"/>'
                '<path d="M7 2v4.172a2 2 0 0 0 .586 1.414L12 12l4.414-4.414A2 2 0 0 0 17 6.172V2"/>', 15),
    "open": svg('<path d="M15 3h6v6"/><path d="M10 14 21 3"/><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>'),
    "note": svg('<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>'),
    "attach": svg('<path d="m16 6-8.414 8.586a2 2 0 0 0 2.829 2.829l8.414-8.586a4 4 0 1 0-5.657-5.657l-8.379 8.551a6 6 0 1 0 8.485 8.485l8.379-8.551"/>', 15),
    "send": svg('<path d="M14.536 21.686a.5.5 0 0 0 .937-.024l6.5-19a.496.496 0 0 0-.635-.635l-19 6.5a.5.5 0 0 0-.024.937l7.93 3.18a2 2 0 0 1 1.112 1.11z"/>'
                '<path d="m21.854 2.147-10.94 10.939"/>'),
    "play": svg('<polygon points="6 3 20 12 6 21 6 3"/>'),
    "term": svg('<polyline points="4 17 10 11 4 5"/><line x1="12" x2="20" y1="19" y2="19"/>', 13),
    "review": svg('<circle cx="18" cy="18" r="3"/><circle cx="6" cy="6" r="3"/><path d="M13 6h3a2 2 0 0 1 2 2v7"/><path d="M11 18H8a2 2 0 0 1-2-2V9"/>', 15),
    "markdown": svg('<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><path d="M14 2v4a2 2 0 0 0 2 2h4"/><path d="M10 9H8"/>'
                    '<path d="M16 13H8"/><path d="M16 17H8"/>', 15),
    # the Markdown mark (https://github.com/dcurtis/markdown-mark), in this set's stroke
    "md": svg('<rect x="1.5" y="5" width="21" height="14" rx="2"/><path d="M5.5 15.5v-7l3 3.5 3-3.5v7"/><path d="M17 8.5v7"/><path d="m14.5 13 2.5 2.5 2.5-2.5"/>', 18),
    "meta": svg('<path d="M8 3H7a2 2 0 0 0-2 2v5a2 2 0 0 1-2 2 2 2 0 0 1 2 2v5a2 2 0 0 0 2 2h1"/><path d="M16 21h1a2 2 0 0 0 2-2v-5a2 2 0 0 1 2-2 2 2 0 0 1-2-2V5a2 2 0 0 0-2-2h-1"/>', 14),
    "image": svg('<rect width="18" height="18" x="3" y="3" rx="2" ry="2"/><circle cx="9" cy="9" r="2"/><path d="m21 15-3.086-3.086a2 2 0 0 0-2.828 0L6 21"/>', 15),
    "page": svg('<rect x="2" y="4" width="20" height="16" rx="2"/><path d="M10 4v4"/><path d="M2 8h20"/><path d="M6 4v4"/>', 15),
    "outside": svg('<circle cx="12" cy="12" r="9"/><path d="M12 3a14 14 0 0 1 0 18a14 14 0 0 1 0-18M3 12h18"/>', 15),
    "ticket": svg('<path d="M2 9a3 3 0 0 1 0 6v2a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-2a3 3 0 0 1 0-6V7a2 2 0 0 0-2-2H4a2 2 0 0 0-2 2Z"/><path d="M13 5v2M13 17v2M13 11v2"/>', 15),
    "file": svg('<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><path d="M14 2v4a2 2 0 0 0 2 2h4"/>', 15),
    "turns": svg('<path d="M4 6h16M4 12h16M4 18h10"/>', 18),
    "newest": svg('<path d="M17 18 12 13l-5 5"/><path d="M17 11 12 6l-5 5"/>'),
    "up": svg('<path d="m18 15-6-6-6 6"/>'),
    "down": svg('<path d="m6 9 6 6 6-6"/>'),
    "right": svg('<path d="m9 18 6-6-6-6"/>'),
    "left": svg('<path d="m15 18-6-6 6-6"/>'),
    "log": svg('<path d="M9 6h11M9 12h11M9 18h11M4 6h.01M4 12h.01M4 18h.01"/>'),
    "previous": svg('<path d="m12 19-7-7 7-7"/><path d="M19 12H5"/>', 14),
    "following": svg('<path d="M5 12h14"/><path d="m12 5 7 7-7 7"/>', 14),
    "fork": svg('<circle cx="12" cy="18" r="3"/><circle cx="6" cy="6" r="3"/><circle cx="18" cy="6" r="3"/>'
                '<path d="M18 9v2c0 .6-.4 1-1 1H7c-.6 0-1-.4-1-1V9"/><path d="M12 12v3"/>', 14),
    "calendar": svg('<path d="M8 2v4"/><path d="M16 2v4"/><rect width="18" height="18" x="3" y="4" rx="2"/><path d="M3 10h18"/>', 14),
    "history": svg('<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/><path d="M12 7v5l4 2"/>', 14),
    "what": svg('<circle cx="12" cy="12" r="10"/><path d="M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3"/><path d="M12 17h.01"/>'),
    "pin": svg('<path d="M12 17v5"/><path d="M9 10.76a2 2 0 0 1-1.11 1.79l-1.78.9A2 2 0 0 0 5 15.24V16a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-.76a2 2 0 0 0-1.11-1.79l-1.78-.9A2 2 0 0 1 15 10.76V7a1 1 0 0 1 1-1 2 2 0 0 0 0-4H8a2 2 0 0 0 0 4 1 1 0 0 1 1 1z"/>', 15),
    "reply": svg('<path d="M20 18v-2a4 4 0 0 0-4-4H4"/><path d="m9 17-5-5 5-5"/>', 14),
    "clock": svg('<path d="M12 6v6l4 2"/><circle cx="12" cy="12" r="10"/>', 14),
    "person": svg('<path d="M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/>', 14),
    "agent": svg('<path d="M12 8V4H8"/><rect width="16" height="12" x="4" y="8" rx="2"/><path d="M2 14h2"/><path d="M20 14h2"/><path d="M15 13v2"/><path d="M9 13v2"/>', 14),
    "task": svg('<path d="M22 12h-2.48a2 2 0 0 0-1.93 1.46l-2.35 8.36a.25.25 0 0 1-.48 0L9.24 2.18a.25.25 0 0 0-.48 0l-2.35 8.36A2 2 0 0 1 4.49 12H2"/>', 14),
}
FOLD_CHEVRON = ICONS["right"].replace('class="ico"', 'class="ico chev"')  # at the head of every fold, turned down while it is open
# What an artefact is, by its path, as its icon says: (the icon, its name in the tooltip).
TYPES = (
    (re.compile(rf"(^|/){re.escape(tracker.TICKETS.as_posix())}/[^/]+\.md$"), "ticket", "Ticket"),
    (re.compile(r"^https?://(?!localhost\b|127\.)", re.I), "outside", "Outside page"),
    (re.compile(r"(^|/)diffviews/[^/]*\.html?$|review[^/]*\.html?$", re.I), "review", "Review page"),
    (re.compile(r"\.md$", re.I), "markdown", "Markdown"),
    (re.compile(r"\.(png|jpe?g|gif|webp|svg)$", re.I), "image", "Image"),
    (re.compile(r"\.html?$|^https?:", re.I), "page", "Page"),
)


def artefact_type(path: str) -> tuple[str, str]:
    """The icon an artefact's path gives it, and what that icon names; a file of no other type is a file."""
    return next(((icon, name) for pattern, icon, name in TYPES if pattern.search(file_part(path))), ("file", "File"))


def type_icon(path: str) -> str:
    icon, name = artefact_type(path)
    return f'<span class="t-type" role="img" aria-label="{name}" data-tip="{name}">{ICONS[icon]}</span>'


def tip(text: str) -> str:
    """A `data-tip` attribute: the styled tooltip page.js shows, its first line as its title."""
    return f' data-tip="{esc(text)}"'


def button(icon: str, key: str, act: str, says: str, cls: str = "") -> str:
    """A control of the question rail: an icon, the key that does the same where one does, and the tooltip that says both."""
    shortcut = f'aria-keyshortcuts="{key}" ' if key else ""
    return (f'<button type="button" class="ib {cls}" data-act="{act}" {shortcut}'
            f'aria-label="{esc(says.split(chr(10))[0])}"{tip(says)}>{ICONS[icon]}</button>')


STATE_TIPS = {"wait": "Waits on you\nWhat holds it up stands in the question rail.", "doing": "Under way", "next": "To come\nNothing needed from you yet."}


def question_rail(v: View) -> str:
    """What waits on the user, each question and to-do with the plan's steps it holds up, those that hold up none first and the others in the
    plan's order; what they asked; and last, folded, what they answered.
    Every item's card waits in the page's dialog (`card_dialog`)."""
    holds: dict[str, list[PlanStep]] = {}
    for step in walk(v.session.plan):
        for tag in dict.fromkeys(step.waits if step.state != "done" else ()):
            holds.setdefault(tag, []).append(step)
    open_rows = {q.handle: decide_row(t, q, holds.get(q.handle, [])) for t, q in v.waiting} | {d.tag: todo_row(t, d, holds.get(d.tag, [])) for t, d in v.todos}
    items = [row for tag, row in open_rows.items() if tag not in holds] + [open_rows[tag] for tag in holds if tag in open_rows]
    count = len(items)
    return f"""
    <section class="question-rail" id="{QUESTIONS}" aria-labelledby="question-rail-title" tabindex="-1">
      <div class="t-head" data-keys="below"><h2 class="unseen" id="question-rail-title">Question rail</h2>{newest_control(v.rows)}<span class="grow"></span>{button("play", "", "work", f"Work through the {count} waiting on you, one at a time" + chr(10) + "] and o open the first by key.", "pn").replace("</button>", f'<b class="v-num">{count}</b></button>') if count else ""}{button("send", "r", "review", "Review the batch" + chr(10) + "Read it before it goes, then Enter sends it.", "rv")}<button type="button" class="ib fold" id="fold-question-rail" data-act="fold" aria-keyshortcuts="q" aria-expanded="true" aria-label="fold the question rail"{tip("Fold the question rail" + chr(10) + "The turns get the room.")}>{ICONS["up"].replace('class="ico"', 'class="ico when-open"')}{ICONS["down"].replace('class="ico"', 'class="ico when-folded"')}</button></div>
      <div class="t-list" data-keys="below"><div class="t-sent" id="sent" hidden></div>{went_on(v.session)}{brought(v.session)}{"".join(items)}{asks_list(v)}{answers_list(v)}</div>
    </section>"""


def went_on(session: Session) -> str:
    """What later sessions took over, a line for each: its page, and each question and to-do as a link to its card there,
    at the anchor its own card had here. page.js moves what was staged on one of them here to that page (`data-to`)."""
    items = {i.handle: i for t in session.turns for i in (*t.questions, *t.todos) if i.handle in session.taken}
    steps = dict([session.steps_taken] if session.steps_taken else [])
    lines = ""
    for there in dict.fromkeys([*session.taken.values(), *steps]):
        page = esc((there / PAGE).as_uri())
        names = [f'<a class="v-num" id="{card_anchor(i)}" href="{page}#{card_anchor(i)}" data-handle="{esc(handle)}"{tip(f"{handle} · {strip_tags(inline(i.headline, paths=False))}")}>{i.tag}</a>'
                 for handle, i in items.items() if session.taken[handle] == there]
        n = steps.get(there, 0)
        names += [f"{n} plan step{'s' if n > 1 else ''}"] * bool(n)
        lines += (f'<p class="t-on" data-to="{esc(there.name)}">Went on in <a href="{page}">'
                  f'{inline(title_of(there), paths=False) or "the session that picked up the handoff"}</a>: {", ".join(names)}</p>') if names else ""
    return lines


def brought(session: Session) -> str:
    """The earlier sessions whose pages held an item before this one took it over, for page.js, which stages here what was staged there."""
    return "".join(f'<p class="t-from" data-from="{esc(name)}" data-handles="{esc(json.dumps(handles))}" hidden></p>'
                   for name, handles in came_from(session.directory).items())


def card_dialog(v: View) -> str:
    """The card of every question and to-do, one that waits no longer read-only, and the review of the batch, one at a time over
    the whole window (page.js): a child of the page, since the question rail, which clips and fades
    what scrolls in it, would hold a dialog inside its own edges."""
    settled = v.session.settled
    cards = [todo_card(t, i, outcome(i, settled)) if isinstance(i, ToDo) else decide_card(t, i, outcome(i, settled))
             for t in v.session.turns for i in held_here((*t.questions, *t.todos), settled)]
    return f"""<div class="card-dialog" id="card-dialog" hidden><div class="d-card">
  <div class="card-top"><button type="button" class="ib" data-key="[" aria-label="the item before">{ICONS["left"]}</button><button type="button" class="ib" data-key="]" aria-label="the item after">{ICONS["right"]}</button><button type="button" class="ib" data-act="close" aria-label="close">{ICONS["x"]}</button></div>{"".join(cards)}
  <section class="review" id="review" aria-label="the batch" tabindex="-1" hidden></section>
</div></div>
<template id="note-upload"><button type="button" class="ib" aria-label="Upload a file"{tip("Upload a file" + chr(10) + "Its path goes into the note at the cursor, as a pasted or dropped file's does.")}>{ICONS["attach"]}</button></template>"""


def answers_list(v: View) -> str:
    """What the user answered or did, folded: under the turn that took the answer, the newest first, and at its foot, for each context before
    this one, the control that puts that context's below (page.js).
    An item that waits has its row here too, hidden, which page.js shows once the answer is sent; one that went with no answer has a row for
    the links that name it, hidden unless its card is open."""
    settled = v.session.settled
    taken: dict[str, list[str]] = {}  # rows by the block of the turn that took the answer; "" for those no turn has
    count = 0
    for t in reversed(v.session.turns):
        for item in held_here((*reversed(t.questions), *reversed(t.todos)), settled):
            out = outcome(item, settled)
            count += out is not None and out.answered
            taken.setdefault(taken_by(item, t, v) if out else "", []).append(answer_row(item, out))
    if not taken and not v.before:
        return ""
    groups = "".join(answers_of(r and r.turn, rows) for r in (None, *v.rows) if (rows := taken.get(block_id(r.turn) if r else "")))
    more = "".join(f'<a class="ans-more" href="{esc((c.directory / PAGE).as_uri())}" data-context="{esc(c.directory.name)}"{" hidden" * (n > 0)}>{ICONS["down"]}<span>more answers</span>'
                   f'<span class="v-meta">{stretch(c.began, c.ended)}</span></a>' for n, c in enumerate(v.before))
    return (f'<details class="past-list" id="your-answers"{"" if count or v.before else " hidden"}><summary class="fold-head v-meta" aria-keyshortcuts="A">{FOLD_CHEVRON}<span>your answers <b class="v-num">{count}</b></span></summary>'
            f'<section class="ans-context">{groups}</section>{more}</details>')


def taken_by(item: Question | TicketQuestion | ToDo, asked: Turn, v: View) -> str:
    """The block of the turn that took an item's answer: the one whose record holds it, or whose message did, "" where that has no
    turn yet; for one settled with no answer line, by the plan or its ticket, the turn that asked."""
    how = v.session.settled.get(item.handle)
    if how is None or how.how == "done":
        return block_id(asked)
    if how.turn is not None:
        return block_id(next(t for t in v.session.turns if t.number == how.turn))
    said = (r.turn for r in reversed(v.rows) if any((item.handle, how.value) in ANSWER_LINE.findall(m) for m in r.turn.messages))
    return next(map(block_id, said), "")


def answers_of(turn: Turn | Chat | None, rows: list[str]) -> str:
    at = (f'<a class="v-num at-turn" href="#{block_id(turn)}"{tip(f"{f"Turn {turn.key}" if isinstance(turn, Turn) else when(turn)}{chr(10)}{headline(turn)}")}>'
          f'{turn.key if isinstance(turn, Turn) else ICONS["note"]}</a>' if turn else f'<span class="at-turn"{tip("Sent" + chr(10) + "No turn has taken it up yet.")}>{ICONS["send"]}</span>')
    return f'<div class="ans-turn">{at}<div>{"".join(rows)}</div></div>'


def stretch(began: str, ended: str) -> str:
    """Two moments as a stretch of time, a date they share said once."""
    return began if began == ended else f"{began} – {ended.removeprefix(f'{began[:10]} ')}"


# ---- what the user asked to understand something ----------------------------------


def asks_list(v: View) -> str:
    """The questions the user asked to understand something, each opening to their words, its answer and the turn it came
    from. asks.js orders them, pins them, folds those an earlier context answered (`data-earlier`) and stages the reader's reply to one."""
    if not v.asked and v.behind == Behind():
        return ""
    before = [context.name for context in sessions_before(v.session.directory)]
    return (f'<section class="asks" id="asks" aria-labelledby="asks-title" data-before="{esc(json.dumps(before))}"><h3 class="v-meta" id="asks-title">what you asked</h3>'
            f'{behind_line(v.behind)}<div class="asks-list" id="asks-list">{"".join(ask_row(q, v.session.directory) for q in v.asked)}</div>'
            f'<details class="asks-earlier" id="asks-earlier" hidden><summary class="fold-head v-meta">{FOLD_CHEVRON}<span>earlier, before the handoff <b class="v-num"></b><span class="asks-unopened"></span></span></summary><div class="asks-list"></div></details></section>')


def behind_line(b: Behind) -> str:
    lines = [f"The look for questions in {named_turn(place)} failed. The end of the next turn tries again." for place in b.failed[:1]]
    lines += [f"{len(b.failed) - 1} more turns could not be read either."] * (len(b.failed) > 1)
    lines += [f"{b.waiting} turns are still to be looked through for questions."] * bool(b.waiting)
    lines += [f"Questions of session {context.name[:8]} may be missing: its transcript is not on this machine." for context in b.lost]
    return f'<p class="asks-behind">{esc(" ".join(lines))}</p>' if lines else ""


def named_turn(place: Place) -> str:
    return f"turn {place.number}" if place.number else f"the turn of {place.ended}"


def ask_row(q: Asked, own: Path) -> str:
    here = q.place.context == own
    came = "" if here else f" of session {q.place.context.name[:8]} ({q.at[:10]})"
    link = lambda says, place: (f'<a class="ask-go" href="{"" if place.context == own else esc((place.context / PAGE).as_uri())}#{place.turn}">'
                                f'{ICONS["previous"]}{says} {named_turn(place)}</a>')
    places = link("asked in", q.place) if q.answered in (None, q.place) else link("asked in", q.place) + link("answered in", q.answered)
    answer = f'<div class="prose">{answer_html(q.answer, q.answered.context, own)}</div>' if q.answered else '<p class="ask-none">No answer yet.</p>'
    return f"""
<details class="ask" data-ask="{esc(q.id)}" data-turn="{q.place.turn}" data-context="{"" if here else esc(q.place.context.name)}" data-from="{"" if here else q.at[:10]}" data-earlier="{int(bool(q.answered) and q.answered.context != own)}" data-answered="{int(bool(q.answer))}" data-place="{esc(named_turn(q.place) + came)}" data-words="{esc(q.words)}">
  <summary><span class="v-num ask-turn"{"" if q.place.number else f' role="img" aria-label="{named_turn(q.place)}"'}{tip(f"{named_turn(q.place)[0].upper()}{named_turn(q.place)[1:]}{came}{chr(10)}{headline_of(q.place)}")}>{q.place.number or ICONS["note"]}</span><span class="ask-state" role="img"></span><span class="ask-title"><span class="ask-q">{strip_links(inline(q.title, paths=False))}</span>{"" if q.answer else ' <span class="ask-says">no answer yet</span>'}</span><button type="button" class="ib ask-pin" data-ask-act="pin" aria-keyshortcuts="s">{ICONS["pin"]}</button></summary>
  <div class="ask-body"><p class="ask-words">{esc(q.words)}</p>{answer}
  <p class="ask-places">{places}</p>
  <p class="ask-acts"><button type="button" class="ask-act" data-ask-act="pin">{ICONS["pin"]}<span></span></button><button type="button" class="ask-act" data-ask-act="reply" aria-keyshortcuts="w">{ICONS["reply"]}<span>reply</span></button></p></div>
</details>"""


def headline_of(place: Place) -> str:
    """What the turn's record opens with; empty where the record is gone."""
    record = place.context / "turns" / f"{place.number or place.turn}.md"
    try:
        return first_line(FRONTMATTER.sub("", record.read_text(), count=1))
    except OSError:
        return ""


def answer_html(answer: str, context: Path, own: Path) -> str:
    """Lines of a record of `context`, their links read as that context's page reads them."""
    if context == own:
        return block(answer)
    agent = agent_repo_of(context)
    root, directory, tags = ROOT.set(agent.parent if agent else ROOT.get()), DIRECTORY.set(context), OWN.set({})
    try:
        return block(answer).replace('href="#', f'href="{esc((context / PAGE).as_uri())}#')
    finally:
        OWN.reset(tags)
        DIRECTORY.reset(directory)
        ROOT.reset(root)


def answer_row(item: Question | TicketQuestion | ToDo, out: Outcome | None) -> str:
    """An item among the answered ones: a pick as its letter, a to-do done or dismissed as its icon, what the user said in words under the headline."""
    anchor = card_anchor(item)
    options = f' data-options="{"".join(o.letter for o in item.options)}"' if isinstance(item, Question) else ""
    state = "" if out is None else " answered" if out.answered else " gone"
    act, _, note = out.words.partition(",") if out and isinstance(item, ToDo) else ("", "", "")
    words = "" if out is None else note.strip() if act in ACTS else out.words
    got = (f'<span class="got pick-got"{tip(strip_tags(out.glance))}>{out.letter}</span>' if out and out.letter else
           f'<span class="got"{tip(act.capitalize())}>{ICONS[ACTS[act]]}</span>' if act in ACTS else '<span class="got" hidden></span>')
    return (f'<div class="t-row past{state}" data-handle="{esc(item.handle)}" data-kind="past" data-card="{anchor}"{options}'
            f'{"" if out and out.answered else " hidden"}><a class="qt v-num" href="#{anchor}">{item.tag}</a><span class="t-h">{row_headline(item)}</span>{got}'
            f'<span class="t-said">{words}</span></div>')


ACTS = {"done": "check", "dismissed": "x"}  # what the page's buttons answer a to-do with, and the icon each has there


def card_anchor(item: Question | TicketQuestion | ToDo) -> str:
    return ticket_question_anchor(item) if isinstance(item, TicketQuestion) else item.tag.lower()


def wait_button() -> str:
    """What sends "wait what" for an item: something is off with it, which RULES.md has the agent work out."""
    return button("what", "w", "wait", "Wait what\nSomething is off with it, and the agent says it again. A note says what, where you know.")


def item_row(handle: str, kind: str, card: str, tag: str, headline: str, picks: str, holds: list[PlanStep], data: str = "") -> str:
    """One item of the question rail: its tag, which opens its card, its headline, its note, what
    picks an answer for it, and the steps it `holds` up. Its height stays the same whatever has the focus."""
    held = (f'<span class="holds"{tip(f"{"This step waits" if len(holds) == 1 else "These steps wait"} for it")}>{ICONS["wait"]}'
            f'<span>{strip_links("; ".join(inline(s.text) for s in holds))}</span></span>') if holds else ""
    return (f'<div class="t-row" data-handle="{esc(handle)}" data-kind="{kind}" data-card="{card}"{data}>'
            f'<a class="qt v-num" href="#{card}">{tag}</a><span class="t-h">{headline}</span>'
            f'<span class="t-acts">{button("note", "n", "note", "Add a note" + chr(10) + "n works from anywhere on the page.")}</span>'
            f'<span class="t-pick">{picks}{wait_button()}</span>{held}</div>')


def decide_row(turn: Turn, q: Question | TicketQuestion, holds: list[PlanStep]) -> str:
    if isinstance(q, TicketQuestion):
        return item_row(q.handle, "decide", ticket_question_anchor(q), esc(q.tag), row_headline(q), "", holds)
    pills = "".join(f'<button type="button" class="pill" data-pick="{o.letter}" aria-keyshortcuts="{o.letter}"'
                    f'{tip(chr(10).join([strip_tags(inline(o.text))] + [f"{name}: {strip_tags(inline(getattr(o, key)))}" for key, name in (("leads", "Leads to"), ("gives", "Gives"), ("costs", "Costs")) if getattr(o, key)]))}>'
                    f'{o.letter}</button>' for o in q.options)
    return item_row(q.handle, "decide", q.tag.lower(), q.tag, row_headline(q), pills, holds,
                    f' data-options="{"".join(o.letter for o in q.options)}"')


def row_headline(item: Question | TicketQuestion | ToDo) -> str:
    """An item's headline on its row, with the ticket it was put to the user for."""
    words = strip_links(inline(item.headline))
    if isinstance(item, TicketQuestion):
        return f"{ticket_link(item)} {words}" if item.named else words
    return f"{words} {for_ticket(item)}" if isinstance(item, Question) and item.ticket else words


def todo_row(turn: Turn, d: ToDo, holds: list[PlanStep]) -> str:
    picks = (button("check", "d", "done", "Done" + chr(10) + "The batch tells the agent.")
             + button("x", "x", "dismissed", "Dismiss it" + chr(10) + "It leaves the list when you send."))
    return item_row(d.handle, "do", d.tag.lower(), d.tag, strip_links(inline(d.headline)), picks, holds)


def strip_links(html_text: str) -> str:
    """Inline HTML with its links taken out, their text kept: a row's headline is one click target."""
    return re.sub(r"</?a\b[^>]*>", "", html_text)


ANSWERED = f'<span class="answered-mark" role="img" aria-label="answered" data-tip="Answered">{ICONS["done"]}</span>'  # beside the tag; the page shows it on what was answered


def card(*, cls: str, anchor: str, handle: str, kind: str, rail: str, headline: str, meta: str, body: str, keys: str,
         out: Outcome | None, opens: str = "", data: dict[str, str] | None = None, noted: str = "note") -> str:
    """One item as its card: its tag in the rail, its headline, where it came from, all
    of its context, and the keys that act on it. `handle` is what the batch names it by; `noted` is
    what n gives it, a note, or the answer itself where it offers no option to pick; `opens` is what
    p opens; `out` is how it was answered, which opens the card and makes it read-only, as page.js makes one whose
    answer was sent; `data`, the card's further `data-` attributes, which page.js reads."""
    opening = card_key("p", opens) if opens else ""
    answered = f'<p class="answer">{out.glance}</p>' + (f'<p class="v-meta">{out.where}</p>' if out.where else "") if out else ""
    attributes = "".join(f' data-{name}="{esc(value)}"' for name, value in {"handle": handle, "kind": kind, **(data or {})}.items())
    return f"""
<article class="card {cls}{' past' if out else ''}{' answered' if out and out.answered else ''}" id="{anchor}"{attributes} tabindex="-1">
  <span class="rail v-num">{rail}{ANSWERED}</span>
  <div class="card-main">
    <div class="outcome">{answered}</div>
    <h3 class="v-h2">{headline}</h3>
    <p class="v-meta from">{meta}</p>
    <div class="card-body">{body}</div>
    <div class="card-foot">
      <p class="keys-row past-keys v-meta">{opening}{ITEM_KEYS}{card_key("Escape", "back", "Esc")}</p>
      <p class="keys-row v-meta">{opening}{keys}{card_key("w", "wait what")}{card_key("n", noted)}{card_key("u", "clear")}{ITEM_KEYS}{card_key("r", "review")}</p>
      <p class="staged v-small" hidden></p>
    </div>
  </div>
</article>"""


def card_key(key: str, does: str, shown: str = "") -> str:
    """What a key does on a card, which a click or a tap on it does too. Out of the Tab order: the keyboard has the key."""
    return f'<button type="button" class="key" data-key="{key}" tabindex="-1"><kbd>{shown or key}</kbd> {does}</button>'


ITEM_KEYS = f'<span class="items"><button type="button" class="key" data-key="[" tabindex="-1"><kbd>[</kbd></button> {card_key("]", "items")}</span>'


def asked_in(turn: Turn, verb: str = "asked") -> str:
    """Which turn put the item to the user, and when: the time the transcript shows its record written, else the time
    its record file was last written, which a record is only once."""
    at = turn.written or datetime.fromtimestamp(turn.path.stat().st_mtime)
    when = at.astimezone().strftime("%Y-%m-%d %H:%M")
    return f'{verb} in <a href="#t{turn.key}">turn {turn.key}</a> · {esc(when)}'


def decide_card(turn: Turn, q: Question | TicketQuestion, out: Outcome | None) -> str:
    """A question put to the user: its options as a table of what each leads to, gives and
    costs, then what it leans on. One put to them for a ticket names that ticket beside its tag;
    an older record's bare ticket handle has its words from its ticket and is answered in words; a
    blind one opens its test page, which holds its options."""
    if isinstance(q, TicketQuestion):
        detail = f'<p class="q-detail">{inline(q.named.detail)}</p>' if q.named and q.named.detail else ""
        return card(cls="ticket", anchor=ticket_question_anchor(q), handle=q.handle, kind="decide", rail=q.tag,
                    headline=inline(q.headline), body=detail, noted="answer in words", out=out,
                    meta=f"{ticket_link(q, opens=True)} · {asked_in(turn, 'put to you')}",
                    keys="", opens="open the ticket" if q.named else "")
    detail = f'<p class="q-detail">{inline(q.detail)}</p>' if q.detail else ""
    meta = (f"{for_ticket(q)} · " if q.ticket else "") + asked_in(turn)
    if q.blind:
        test = Shown(Link("open the blind test", q.blind, ""), href(q.blind), resolved(q.blind, ROOT.get()), None)
        return card(cls="blind", anchor=q.tag.lower(), handle=q.handle, kind="decide", rail=q.tag, headline=headed(q),
                    meta=meta, body=f'{detail}<p class="blind-test">blind · {artefact(test, "link open")}</p>{leaned(q)}',
                    keys="", opens="open the test", out=out, noted="the answer the test gave you")
    letters = "".join(o.letter for o in q.options)
    return card(cls="question", anchor=q.tag.lower(), handle=q.handle, kind="decide", rail=q.tag, headline=headed(q),
                meta=meta, body=detail + option_table(q, out.letter if out else "") + pick_line(q) + leaned(q), keys="", out=out, data={"options": letters})


def pick_line(q: Question) -> str:
    """What the agent would take and why, or why it has no pick, under the question's options."""
    marked = ", ".join(o.letter for o in q.options if o.pick)
    return f'<p class="why">{f"I would take {marked}" if marked else "No pick"}: {inline(q.why)}</p>' if q.why else ""


MY_PICK = ' <span class="pick">my pick</span>'


def for_ticket(q: Question) -> str:
    """The ticket a question was put to the user for, its handle a link to the ticket with the
    question as the ticket holds it as its preview."""
    slug, tag = q.ticket.split()
    return ticket_link(TicketQuestion(slug, tag, q.named))


def leaned(item: Question | ToDo) -> str:
    """What a question or a to-do unblocks and leans on, on its card: what goes on once it is answered, its recap, then
    its artefacts. The tickets it leans on stand beside its headline (`headed`)."""
    unblocks = f'<p class="unblocks v-small"><span class="v-meta">unblocks</span> {inline(item.unblocks)}</p>' if item.unblocks else ""
    recap = f'<div class="recap prose">{block(item.recap)}</div>' if item.recap else ""
    return unblocks + recap + links(tuple(s for s in on_card(item) if not s.link.ticket))


def on_card(item: Question | ToDo) -> tuple[Shown, ...]:
    """The links on an item's card, each with the key that opens it: its artefacts, then its tickets."""
    ordered = sorted(item.links, key=lambda link: link.ticket)
    return tuple(Shown(link, href(link.path), "" if link.ticket else resolved(link.path, ROOT.get(), DIRECTORY.get()), n if n <= 9 else None)
                 for n, link in enumerate(ordered, 1))


def headed(item: Question | ToDo) -> str:
    """An item's headline on its card, with an icon after it for each ticket it leans on."""
    return inline(item.headline) + "".join(ticket_icon(s) for s in on_card(item) if s.link.ticket)


def ticket_icon(s: Shown) -> str:
    says = strip_tags(inline(s.link.text, paths=False)) + (f"\n{strip_tags(inline(s.link.note))}" if s.link.note else "")
    key = f' data-n="{s.key}" aria-keyshortcuts="{s.key}"' if s.key else ""
    return (f'<a class="tk" href="{esc(s.href)}" target="_blank" rel="noopener" aria-label="Ticket: {esc(strip_tags(inline(s.link.text, paths=False)))}"{key}'
            f'{tip(f"Ticket: {says}" + (f"{chr(10)}{s.key} opens it." if s.key else ""))}>{ICONS["ticket"]}</a>')


def option_table(q: Question, picked: str = "") -> str:
    """The question's options, one row each, with the columns of what each leads to, gives and
    costs where any option says."""
    columns = [(key, key.replace("leads", "leads to")) for key in ("leads", "gives", "costs") if any(getattr(o, key) for o in q.options)]
    head = "<th></th><th>option</th>" + "".join(f"<th>{name}</th>" for _, name in columns)
    chosen = ' class="chosen"'
    rows = "".join(
        f'<tr data-option="{o.letter}"{chosen if o.letter == picked else ""}><td class="k">{o.letter}</td><td><span class="option">{inline(o.text)}</span>{MY_PICK if o.pick else ""}</td>'
        + "".join(f'<td class="{key[0]}">{inline(getattr(o, key))}</td>' for key, _ in columns) + "</tr>"
        for o in q.options)
    return f'<table class="opttab"><thead><tr>{head}</tr></thead><tbody>{rows}</tbody></table>'


def todo_card(turn: Turn, d: ToDo, out: Outcome | None) -> str:
    detail = f'<p class="q-detail">{inline(d.detail)}</p>' if d.detail else ""
    return card(cls="todo", anchor=d.tag.lower(), handle=d.handle, kind="do", rail=d.tag, headline=headed(d),
                meta=asked_in(turn, "listed"), body=detail + leaned(d), out=out, keys=card_key("d", "done") + card_key("x", "dismiss"))


def ticket_question_anchor(c: TicketQuestion) -> str:
    return f"{c.ticket}-{c.tag.lower()}"


def ticket_link(c: TicketQuestion, opens: bool = False) -> str:
    """The question's handle, a link to its ticket with the question as its hover preview. On a
    card, `opens` makes it the link o opens. Plain text where the ticket holds the question no longer."""
    if c.named is None:
        return esc(c.handle)
    link = qualified_link(esc(c.handle), ticket_path(c.ticket), c.named.preview)
    return link.replace('class="', 'class="open ', 1) if opens else link


def ticket_path(slug: str) -> str:
    """A ticket file's path from the repo root, which a page's links are written from."""
    return str(tracker.TICKETS / f"{slug}.md")


def qualified_link(text: str, path: str, preview: str) -> str:
    """A qualified tag as a link: to `path`, from the repo root, with what it names as its hover preview."""
    return qualified.anchor_html(text, href(path), preview, away=True)


def options(q: Question, answer: str | None = None) -> str:
    if not q.options:
        return ""
    items = []
    for o in q.options:
        state = "chosen" if answer == o.letter else "passed" if answer else ""
        tags = (MY_PICK if o.pick else "") + ('<span class="tag you">your answer</span>' if answer == o.letter else "")
        items.append(f'<li class="{state}">'
                     f'<span class="k v-num">{o.letter}</span><span>{inline(o.text)}{tags}</span></li>')
    return f'<ol class="opts">{"".join(items)}</ol>'


def turn_section(r: Row, settled: dict[str, Settled]) -> str:
    t = r.turn
    lead = f'<div class="prose lead">{block(t.lead)}</div>' if t.lead else ""
    asked = "".join(asked_item(i, out) for i in held_here((*t.questions, *t.todos), settled) if (out := outcome(i, settled)) is not None)
    asked = f'<div class="asked">{asked}</div>' if asked else ""
    return f"""
<details class="turn blk" id="t{r.key}" data-block{ended(r)}{' open' if r.open else ''}>
  <summary class="head">
    {rail(r)}
    <span class="hl v-h3">{inline(t.headline)}</span><span class="num v-num"{tip(f"Turn {r.key}")}>{r.key}</span>{TURN_ACTS}{chips(r)}
  </summary>
  <div class="turn-body">
    {you(r)}{"".join(map(peer, t.sent))}{answers(t)}{lead}{links(r.links)}{more(t)}{asked}
  </div>
</details>"""


def more(t: Turn) -> str:
    """What the lines under the headline leave out, behind one click: the record's Details, then the agent's notes whole,
    so nothing the narrator dropped is out of reach. A record with no such lines says it all in its Details, which show."""
    details = f'<div class="prose details">{block(t.details)}</div>' if t.details else ""
    notes = f'<div class="prose notes"><p class="v-meta">the agent\'s notes</p>{block(t.notes)}</div>' if t.notes else ""
    shown, folded = ("", details + notes) if t.lead else (details, notes)
    if not folded:
        return shown
    holds = " and ".join(["the details"] * bool(t.lead and t.details) + ["the agent's notes"] * bool(t.notes))
    return f"""{shown}
<details class="said more">
  <summary class="fold-head"{tip("More" + chr(10) + holds[0].upper() + holds[1:] + ".")}>{FOLD_CHEVRON}<span class="v-meta who">more</span>{weight((t.details if t.lead else "") + t.notes, "v-meta count")}</summary>
  <div class="said-text">{folded}</div>
</details>"""


SHORT = 20  # characters: "ok", "Still building."; a run's row shows several of them whole


def automatic(r: Row) -> bool:
    """Whether it is a chat turn nobody typed anything for and whose reply is a word on the way: short, and no question."""
    if not isinstance(r.turn, Chat):
        return False
    reply = r.turn.reply.strip()
    return not typed_in(r.turn) and len(reply) <= SHORT and not re.search(r"[?\n]", reply)


def chat_run(rows: list[Row]) -> str:
    """Automatic chat turns that follow each other, newest first, in one row that opens to them: how many, what they
    replied, and what started them, a failure first. One alone is its own row. Its id is its oldest turn's, since a run grows at its newest."""
    if len(rows) < 2:
        return "".join(map(chat_row, rows))
    replies = list(dict.fromkeys(strip_tags(inline(r.turn.reply.strip().rstrip("."), paths=False)) for r in rows))
    jobs = ((f"job {JOB_SAYS.match(m)[1]}", bool(JOB_FAILED.match(m))) for r in rows for m in r.turn.messages)
    senders = Counter([*jobs, *((s.who, s.failed) for r in rows for s in r.turn.sent)])
    named = lambda failures: ", ".join(f"{who}{' failed' * failed}{f' ×{n}' * (n > 1)}" for (who, failed), n in senders.items() if failed == failures)
    failed, others = named(True), named(False)
    started = ", ".join(filter(None, [failed, others]))
    sessions = {s.who for r in rows for s in r.turn.sent if s.session}
    drawn = lambda failures: "".join(f'<span class="cause">{sender(who, who in sessions)}{" failed" * failed}{f" ×{n}" * (n > 1)}</span>'
                                     for (who, failed), n in senders.items() if failed == failures)
    causes = f'<span class="failed">{drawn(True)}</span>' * bool(failed) + drawn(False)
    span = f"{rows[-1].when} to {rows[0].when.removeprefix(rows[-1].when[:11])}"
    return f"""
<details class="run" id="run-{rows[-1].key}">
  <summary class="fold-head"{tip(chr(10).join(filter(None, [f"{len(rows)} replies", span, started])))}><span class="v-meta">{esc(clock(rows[0]))}</span>{FOLD_CHEVRON}<span class="v-meta who">{len(rows)} replies</span><span class="preview">{esc(", ".join(replies))}</span><span class="v-meta count">{causes}</span></summary>{"".join(map(chat_row, rows))}
</details>"""


def chat_row(r: Row) -> str:
    """A chat turn: the user's messages behind a click, and below them the reply as it was, in the column a record's
    Details take, with nothing to open or close."""
    return f"""
<article class="turn chat blk" id="{r.key}" tabindex="-1" data-block{ended(r)}>
  {rail(r)}
  <div class="chat-head">{you(r)}{"".join(map(peer, r.turn.sent))}</div>
  <div class="reply prose">{block(r.turn.reply)}</div>
  {TURN_ACTS}
</article>"""


def clock(r: Row) -> str:
    """The time the turn ended; the day of a record the transcript has no time for, short of the year, which its card says."""
    return r.when[11:] or r.when[5:]


def rail(r: Row) -> str:
    """A turn's left column: the time it ended and how full its context was then, both one button, whose card says the
    rest (`turn_card`)."""
    held = r.spent.context_tokens if r.spent else 0
    full = f"{100 * held / r.window:.0f}% full" if r.window else f"{thousands(held)} held" if held else ""
    says = ", ".join(filter(None, [clock(r), full and f"context {full}", "what the turn took"]))
    return (f'<span class="rail"><button type="button" class="meta v-meta" tabindex="-1" data-tip="" aria-label="{esc(says)}" aria-keyshortcuts="m">'
            f'<span class="when">{esc(clock(r))}</span>{f"""<span class="held">{full}</span>""" if full else ""}<template>{turn_card(r)}</template></button></span>')


def turn_card(r: Row) -> str:
    """What a turn took, which page.js shows as the tooltip of the turn's time."""
    took = (kinds_of(r.spent), context_of(r.spent, r.window)) if r.spent else ()
    drawn = "".join(f'<span class="group">{g}</span>' for g in (*took, sizes_of(r)) if g)
    return f'<span class="turn-card"><span class="ended">{esc(r.when)}</span>{drawn}</span>'


def card_row(name: str, value: str, share: str = "", mark: str = "") -> str:
    return f'<span class="row">{mark}<span class="name">{name}</span><span>{value}</span><span>{share}</span></span>'


def kinds_of(s: Spent) -> str:
    """A turn's tokens by kind, each kind's share drawn above them."""
    kinds = {"read from the cache": s.cache_read_tokens, "new input": s.cache_write_tokens + s.input_tokens, "written by the model": s.output_tokens}
    total = sum(kinds.values())
    if not total:
        return ""
    bar = "".join(f'<i class="k{k}" style="flex-grow: {n}"></i>' for k, n in enumerate(kinds.values(), 1) if n)
    rows = (card_row(name, tokens(n), percent(n, total), f'<i class="k{k}"></i>') for k, (name, n) in enumerate(kinds.items(), 1))
    return f'<span class="over">Tokens, each request with the whole context</span><span class="shares" aria-hidden="true">{bar}</span>{"".join(rows)}'


def context_of(s: Spent, window: int) -> str:
    """The context as the turn's last request sent it, and how much of the window it filled where that is known."""
    if not window:
        return card_row("context at the end", tokens(s.context_tokens)) if s.context_tokens else ""
    return (card_row("context at the end", f"{tokens(s.context_tokens)} of {thousands(window)}", percent(s.context_tokens, window))
            + f'<span class="full" aria-hidden="true"><i style="width: {100 * s.context_tokens / window:.1f}%"></i></span>')


def sizes_of(r: Row) -> str:
    """The size of what the user typed, then of all the text that went through the model."""
    typed, s = () if r.silence else typed_in(r.turn), r.spent
    name = "your message" if len(typed) == 1 else f"your {len(typed)} messages"
    mine = card_row(name, size(sum(len(m.encode()) for m in typed)), about_tokens("".join(typed))) if typed else ""
    return mine + (card_row("all text the model read", size(s.consumed_bytes)) + card_row("all text the model wrote", size(s.produced_bytes)) if s else "")


def typed_in(turn: Turn | Chat) -> tuple[str, ...]:
    """The messages the user typed: a transcript of Claude Code holds a job's messages as the user's."""
    return tuple(m for m in turn.messages if not JOB_SAYS.match(m))


def percent(n: int, of: int) -> str:
    share = 100 * n / of
    return "&lt;0.1%" if 0 < share < 0.1 else f"{share:.1f}%"


def weight(text: str, cls: str = "size") -> str:
    """A text's size in bytes, its tokens on hover."""
    return f'<span class="{cls}"{tip(f"{len(text.encode()):,} bytes, {about_tokens(text)}")}>{size(len(text.encode()))}</span>'


def size(n: int) -> str:
    """A count of bytes, in decimal units, as log.js's `size` writes it."""
    return f"{n} B" if n < 1000 else f"{n / 1000:.1f} kB" if n < 999_950 else f"{n / 1e6:.1f} MB"


def tokens(n: int) -> str:
    """A count of tokens, short."""
    return f"{n}" if n < 1000 else f"{n / 1000:.1f}k" if n < 999_950 else f"{n / 1e6:.1f}M"


def thousands(n: int) -> str:
    """A count of tokens to the thousand."""
    return f"{n}" if n < 1000 else f"{n / 1000:.0f}k" if n < 999_500 else f"{n / 1e6:.1f}M".replace(".0M", "M")


def about_tokens(text: str) -> str:
    """The tokens a text comes to, estimated at four characters each, as log.js's `about` estimates them: the API counts
    a text's tokens only as part of a request."""
    return f"≈{-(-len(text) // 4):,} tokens"


def ended(r: Row) -> str:
    """When the turn ended, to the second, as the transcript has it: the hub reads it to tell that a message it typed
    into the session was taken up by a turn the page shows. Nothing where the transcript has no time for the turn."""
    return f' data-at="{r.turn.written.astimezone().isoformat(timespec="seconds")}"' if r.turn.written else ""


def chips(r: Row) -> str:
    """The turn's artefacts on its summary line, which is what shows of a collapsed turn."""
    if not r.artefacts:
        return ""
    return ('<span class="chips">' + "".join(
        f'<span class="chip">{opening_key(s)}{artefact(s, "chip-link")}</span>' for s in r.artefacts) + "</span>")


SILENCES = {
    "unwritten": "no message of yours paired, since the transcript shows no Write call for this turn's record",
    "unanswered": "no message of yours in the transcript before this turn",
}


def you(r: Row) -> str:
    """The user's messages, a job's that came among them under its own name, or what the page says where it shows none."""
    if r.silence:
        return f'<p class="v-meta you-none">{SILENCES[r.silence]}</p>'
    messages = r.turn.messages
    if not messages:
        return ""
    typed = typed_in(r.turn)
    return (message_block("said you", sender("you"), typed, "") if typed else "") + "".join(
        message_block("said peer", sender(f"job {job[1]}"), (m,), "") for m in messages if (job := JOB_SAYS.match(m)))


SENDERS = {"you": ("person", "You"), "job": ("term", "A job"), "background task": ("task", "A background task"), "subagent": ("fork", "A subagent")}


def sender(name: str, session: bool = False) -> str:
    """Who sent a message: an icon for the kind, its word on hover, then the name where it has one of its own."""
    kind, own = ("job", name[4:]) if name.startswith("job ") and not session else (name, "")
    icon, says = SENDERS[kind] if kind in SENDERS and not session else ("agent", "Another session")
    own = own or (name if icon == "agent" and name != "another session" else "")
    return (f'<span class="sender"{tip(says + (chr(10) + own if own else ""))}><span role="img" aria-label="{says}">{ICONS[icon]}</span>'
            + (f'<span class="own">{esc(own)}</span>' if own else "") + "</span>")


def peer(s: Sent) -> str:
    """A message someone other than the user sent, behind one click, under the sender's name."""
    lead = '<span class="failed">failed</span>' if s.failed else ""
    return message_block("said peer", sender(s.name, s.session), (s.text,), f'<span class="v-meta count">{lead}{weight(s.text)}</span>')


def message_block(cls: str, who: str, messages: tuple[str, ...], count: str) -> str:
    """Messages behind one click, under `who` as `sender` draws it, each whole, its paragraphs and line breaks kept, each of several with its size."""
    parts = "".join(
        '<div class="msg">' + (weight(m, "v-meta size") if len(messages) > 1 else "")
        + "".join(f"<p>{esc(p.strip()).replace(chr(10), '<br>')}</p>" for p in re.split(r"\n[ \t]*\n+", m) if p.strip()) + "</div>"
        for m in messages)
    return f"""
<details class="{cls}">
  <summary class="fold-head">{FOLD_CHEVRON}<span class="v-meta who">{who}</span><span class="preview">{esc(" ".join(messages[0].split()))}</span>{count}</summary>
  <div class="said-text">{parts}</div>
</details>"""


def answers(t: Turn) -> str:
    """What this turn settled: the user's answers, then the questions it replaced, then the artefacts it retired."""
    answered = ", ".join(f'<a href="#{tag.lower()}">{tag}</a> {esc(value)}' for tag, value in t.answered.items())
    replaced = [f'<a href="#{old.lower()}">{old}</a> replaced by <a href="#{new.lower()}">{new}</a>' for old, new in t.superseded.items()]
    retired = [f'{esc(Path(file_part(path)).name)} retired: {esc(why)}' for path, why in t.retired.items()]
    bits = ([f"your answers {answered}"] if answered else []) + replaced + retired
    return f'<p class="v-meta answers">{" · ".join(bits)}</p>' if bits else ""


def links(items: tuple[Shown, ...]) -> str:
    if not items:
        return ""
    rows = []
    for s in items:
        note = f'<span class="desc v-small">{inline(s.link.note)}</span>' if s.link.note else ""
        rows.append(f'<li{f" data-n={chr(34)}{s.key}{chr(34)}" if s.key else ""}>{opening_key(s)}<span class="link-main"><span class="link-name{" to-ticket" if s.link.ticket else ""}">{type_icon(s.link.path)}{artefact(s, "link")}</span>{note}</span></li>')
    return f'<ol class="links">{"".join(rows)}</ol>'


def asked_item(item: Question | TicketQuestion | ToDo, out: Outcome) -> str:
    """A question or to-do under the turn that asked it, once it waits no longer; its tag opens its card."""
    offered = options(item, out.letter) if isinstance(item, Question) and not out.replaced else ""
    return (f'<div class="aq {"superseded" if out.replaced else "answered"}"><a class="k v-num" href="#{card_anchor(item)}">{item.tag}</a>'
            f'<div><p class="aq-h">{inline(item.headline)}</p>{offered}{out.said}</div></div>')


def where(how: Settled, verb: str) -> str:
    """Where an item was answered: the turn whose record did it, or the user's own message."""
    return f'{verb} in your message' if how.turn is None else f'{verb} in <a href="#t{how.turn:02d}">turn {how.turn:02d}</a>'


# ---- markdown ---------------------------------------------------------------


def block(text: str) -> str:
    """A record's markdown as HTML: CommonMark with tables, raw HTML shown as text, links resolved
    from the repo root and opening in a tab of their own, and a code span naming a path on this machine
    made a link to it."""
    return MARKDOWN.render(text)


def inline(text: str, paths: bool = True) -> str:
    """Markdown as one line of HTML: a headline carries code and emphasis, never a block. Text
    that will sit inside a link of its own passes `paths=False`, since a link cannot hold one."""
    return MARKDOWN.renderInline(text, {"paths": paths})


def link_open(self, tokens, idx, options, env) -> str:
    token = tokens[idx]
    target = token.attrGet("href") or ""
    if not target.startswith("#"):
        # markdown-it hands a path over percent-encoded, and its file URL encodes it again
        token.attrSet("href", href(target if URL.match(target) else urllib.parse.unquote(target)))
        token.attrSet("target", "_blank")
        token.attrSet("rel", "noopener")
    return self.renderToken(tokens, idx, options, env)


def code_inline(self, tokens, idx, options, env) -> str:
    code = CODE_INLINE(tokens, idx, options, env)
    in_link = sum((t.type == "link_open") - (t.type == "link_close") for t in tokens[:idx]) > 0
    target = None if in_link or not env.get("paths", True) else path_target(tokens[idx].content)
    return f'<a class="path" href="{esc(target)}" target="_blank" rel="noopener">{code}</a>' if target else code


# What a count in the log is of, drawn once as Lucide's icons: what the model read (book-open) and what it wrote (sparkles).
GLYPHS = (
    '<svg width="0" height="0" style="position:absolute" aria-hidden="true">'
    '<symbol id="g-read" viewBox="0 0 24 24"><path d="M12 5v16"/><path d="M20.001 19A2 2 0 0022 17V5a2 2 0 00-1.999-2L16 3.002A5 5 0 0012 '
    '5a5 5 0 00-4-2H4a2 2 0 00-2 2v12a2 2 0 001.999 2H8a5 5 0 014 2 5 5 0 014-2z"/></symbol>'
    '<symbol id="g-wrote" viewBox="0 0 24 24"><path d="M11.017 2.814a1 1 0 0 1 1.966 0l1.051 5.558a2 2 0 0 0 1.594 1.594l5.558 1.051a1 1 0 0 1 '
    '0 1.966l-5.558 1.051a2 2 0 0 0-1.594 1.594l-1.051 5.558a1 1 0 0 1-1.966 0l-1.051-5.558a2 2 0 0 0-1.594-1.594l-5.558-1.051a1 1 0 0 1 '
    '0-1.966l5.558-1.051a2 2 0 0 0 1.594-1.594z"/><path d="M20 2v4"/><path d="M22 4h-4"/><circle cx="4" cy="20" r="2"/></symbol></svg>'
)
COPY_ICON = (
    '<svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.4" '
    'stroke-linejoin="round" aria-hidden="true"><rect x="5.5" y="5.5" width="8" height="8" rx="1.5"/>'
    '<path d="M10.5 5.5V3.5a1 1 0 0 0-1-1h-6a1 1 0 0 0-1 1v6a1 1 0 0 0 1 1h2"/></svg>'
)
COPY_CODE = f'<button class="copy-code" type="button" aria-label="copy the code" title="copy">{COPY_ICON}</button>'
# At a turn's right edge, while the pointer is on it: copies the turn's record, or opens its log, as `y` and `l` do with the cursor on the turn. Out of the Tab order,
# which goes from turn to turn.
COPY_TURN = (f'<button class="copy-turn" type="button" tabindex="-1" aria-label="copy the turn\'s markdown" '
             f'aria-keyshortcuts="y" title="copy the turn\'s markdown (y)">{COPY_ICON}</button>')
LOG_TURN = (f'<button class="turn-log" type="button" tabindex="-1" aria-label="the turn\'s log" '
            f'aria-keyshortcuts="l" title="the turn\'s log (l)">{ICONS["log"]}</button>')
TURN_ACTS = f'<span class="turn-acts">{COPY_TURN}{LOG_TURN}</span>'


def with_copy(rule: Callable):
    """A code block's render rule, its block in a box that also holds the button copying it."""
    return lambda self, tokens, idx, options, env: f'<div class="code">{rule(tokens, idx, options, env)}{COPY_CODE}</div>\n'


def links_in_text(state) -> None:
    """A bare URL in the text made a link, short of text that sits inside a link of its own. Only
    a URL with its scheme: fuzzy matching would take `session_page.py` for a domain in Paraguay.
    markdown-it finds them twice, while it parses a line and after, so both of its rules ask."""
    if state.env.get("paths", True):
        linkify(state)


def links_in_line(state, silent: bool) -> bool:
    return state.env.get("paths", True) and linkify_inline(state, silent)


# Another session's question, qualified by the first eight characters of that session's id, as its
# page's bar shows them: `e5ca76dc Q3`.
SESSION_QUESTION = re.compile(r"(?<![\w/.-])(?P<session>[0-9a-f]{8}) (?P<question>Q\d+)\b")
# A question or to-do of the page's own session, by its bare tag, last, so a qualified tag wins where one starts.
OWN_TAG = re.compile(r"(?<![\w/.-])(?P<own>[QA]\d+)\b")
TAGGED = re.compile(f"{qualified.QUALIFIED.pattern}|{SESSION_QUESTION.pattern}|{OWN_TAG.pattern}")
# What follows a ticket's slug, or a session's id, written as code: `` `<ticket>` D6 ``.
TAG_AFTER = re.compile(qualified.TAG_AFTER)


def qualified_tags(state) -> None:
    """Each qualified tag in a record's text made a link to what it names, with that as its hover
    preview: a ticket's `<ticket> D6` (a question or a detail entry), `P3` or `A21`, a retro entry,
    a review finding, and another session's `<session> Q3`. The ticket's slug may be code. A tag
    naming what no longer exists is struck through, saying why on hover. Text that names nothing
    stays text, and so does text that sits inside a link."""
    if state.env.get("paths", True) and NAMES.get() is not None:
        for token in state.tokens:
            if token.type == "inline" and token.children:
                token.children = tagged(token.children)


def tagged(children: list[Token]) -> list[Token]:
    out: list[Token] = []
    depth = 0
    for i, token in enumerate(children):
        depth += (token.type == "link_open") - (token.type == "link_close")
        after = children[i + 1] if i + 1 < len(children) else None
        if depth or token.type not in ("text", "code_inline"):
            out.append(token)
        elif token.type == "text":
            out += split_tags(token.content)
        elif not OWN_TAG.fullmatch(token.content) and (whole := named_by(TAGGED.fullmatch(token.content))) is not None:
            out += linked(whole, [token])
        elif (after is not None and after.type == "text" and (tail := TAG_AFTER.match(after.content))
              and (found := named_by(TAGGED.fullmatch(token.content + tail.group()))) is not None):
            out += linked(found, [token, Token("text", "", 0, content=tail.group())])
            after.content = after.content[tail.end():]
        else:
            out.append(token)
    return out


def split_tags(text: str) -> list[Token]:
    out, at = [], 0
    for m in TAGGED.finditer(text):
        if (found := named_by(m)) is not None:
            out += [Token("text", "", 0, content=text[at:m.start()])] + linked(found, [Token("text", "", 0, content=m.group())])
            at = m.end()
    return out + [Token("text", "", 0, content=text[at:])]


def linked(found: tuple[str | None, str], inner: list[Token]) -> list[Token]:
    path, preview = found
    if path is None:
        return [Token("s_open", "s", 1, attrs={"title": preview, "class": qualified.GONE}), *inner, Token("s_close", "s", -1)]
    return [Token("link_open", "a", 1, attrs={"href": path, "title": preview, "class": qualified.LINKED}),
            *inner, Token("link_close", "a", -1)]


def named_by(m: re.Match | None) -> tuple[str | None, str] | None:
    """Where a qualified tag's link goes, from the repo root or absolute, and its hover preview; None where it
    names nothing, and no link where what it named no longer exists."""
    if m is None:
        return None
    if m["own"]:
        preview = OWN.get().get(m["own"])
        return (f"#{m['own'].lower()}", preview) if preview else None
    if m["session"]:
        return session_question(m["session"], m["question"])
    found = NAMES.get()(m)
    if found is None:
        return None
    if found.path is None:
        return None, found.preview
    return f"{AGENT / found.path}{found.anchor}", found.preview


def session_question(prefix: str, tag: str) -> tuple[str, str] | None:
    """Another session's question by the first eight characters of its id: the link to it on that
    session's page, and its headline with how it left the top, where it did. None where no one
    session with a page has that prefix (`neighbourhoods`), or that session asked no such question."""
    directory = DIRECTORY.get()
    places = neighbourhoods(directory) if directory else []
    found = list({d.name: d for place in reversed(places) for d in place.glob(f"{prefix}*") if (d / PAGE).is_file()}.values())
    if len(found) != 1:
        return None
    try:
        turns = read_turns(found[0] / "turns")
        settled = settle(turns)
    except RecordError:
        return None
    asked = next((q for t in turns for q in t.questions if q.handle == tag), None)
    if asked is None:
        return None
    how = settled.get(tag)
    state = "" if how is None else f" · answered {how.value}" if how.how == "answered" else f" · replaced by {how.value}"
    return f"{found[0] / PAGE}#{tag.lower()}", f"{prefix} {tag} · {asked.headline}{state}"


def file_links_too(url: str) -> bool:
    """markdown-it's check of a link's target, short of its ban on `file:`: a reply links a file on
    this machine that way, the PDF in `~/Downloads` say, and the page is the reader's own."""
    return url.strip().lower().startswith("file:") or validateLink(url)


MARKDOWN = MarkdownIt("commonmark", {"html": False, "linkify": True}).enable(["table", "linkify", "strikethrough"])
MARKDOWN.linkify.set({"fuzzy_link": False, "fuzzy_email": False})
MARKDOWN.core.ruler.at("linkify", links_in_text)
MARKDOWN.inline.ruler.at("linkify", links_in_line)
MARKDOWN.core.ruler.push("qualified_tags", qualified_tags)
MARKDOWN.validateLink = file_links_too
CODE_INLINE = MARKDOWN.renderer.rules["code_inline"]
MARKDOWN.add_render_rule("link_open", link_open)
MARKDOWN.add_render_rule("code_inline", code_inline)
for rule in ("fence", "code_block"):
    MARKDOWN.add_render_rule(rule, with_copy(MARKDOWN.renderer.rules[rule]))


URL = re.compile(r"[a-z][a-z0-9+.-]*:", re.I)


def href(path: str, root: Path | None = None, directory: Path | None = None) -> str:
    """A link from the page: a path `resolved` finds, `root` and `directory` the page's where not
    given, is its file URL with its fragment or query kept, since the page sits outside the repo; a
    URL stays as it is."""
    if URL.match(path):
        return path
    file, root = file_part(path), root or ROOT.get()
    if root is None and not expanded(file).is_absolute():
        return path  # read outside a page's render, as the hub reads a status line: no repo root to resolve it from
    return Path(resolved(file, root, directory)).as_uri() + path[len(file):]


def resolved(path: str, root: Path, directory: Path | None = None) -> str:
    """The file a link opens on this machine, a fragment or query dropped; a URL as it is."""
    if URL.match(path):
        return path
    return os.path.normpath(local_file(file_part(path), root, directory))


def local_file(path: str, root: Path, directory: Path | None = None) -> Path:
    """Where a record's path points on this machine: one under `show/` in the session's directory
    (`directory`, else the page's), where the session's own artefacts go; any other relative path
    from the repo root, `root`; an absolute or `~` path as it is."""
    local = expanded(path)
    if local.is_absolute():
        return local
    directory = directory or DIRECTORY.get()
    return (directory if directory is not None and local.parts[:1] == (ARTEFACTS,) else root) / local


def linked_files(rendered: str, there: bool = True) -> list[Path]:
    """Every file on this machine that HTML rendered here links, once each, in its order; a directory is none. Without
    `there`, every path it links, whatever is at it now."""
    urls = (html.unescape(url) for url in re.findall(r'<a [^>]*?href="(file:[^"]*)"', rendered))
    paths = dict.fromkeys(Path(urllib.parse.unquote(urllib.parse.urlsplit(url).path)) for url in urls)
    return [path for path in paths if not there or os.path.isfile(path)]


SECRET_PLACES = ("~/.ssh", "~/.dotfiles/secrets")
ENV_FILE = re.compile(r"\.env(\.(?!(example|sample|template)$).+)?")  # `.env.example` and its like hold placeholders


def holds_secret(file: Path) -> bool:
    """Whether a file holds a secret by its place, or is a symlink to one that does."""
    places = [Path(place).expanduser() for place in SECRET_PLACES]
    return any(ENV_FILE.fullmatch(path.name) or any(path.is_relative_to(place) for place in (*places, *(p.resolve() for p in places)))
               for path in (Path(os.path.normpath(file)), file.resolve()))


def file_part(path: str) -> str:
    """A link's path short of its fragment or query: the file it points at."""
    return re.split(r"[#?]", path)[0]


def expanded(path: str) -> Path:
    """`path` with a leading `~` made the home directory. `~name` stays as written: in a record it
    is more often text such as a package version (`~ubuntu.26.04~resolute`) than another user's
    home, and pathlib raises on a user it cannot find."""
    return Path(path).expanduser() if re.match(r"~(/|$)", path) else Path(path)


def path_target(text: str) -> str | None:
    """The link for a code span whose text is a path that exists on this machine: absolute, under
    `~`, in the session's `show/` or from the repo root, a trailing `:line` or `:line:column`
    dropped. None for anything else, so a command, a name or a path on another host stays code. A bare word is never a path,
    even where the repo root holds a directory of that name."""
    root = ROOT.get()
    path = re.sub(r":\d+(?::\d+)?$", "", text.strip())
    if root is None or re.search(r"\s", path) or not ("/" in path or Path(path).suffix):
        return None
    # os.path.exists: Path.exists raises on a name too long for the filesystem up to Python 3.13
    return href(path) if os.path.exists(local_file(path, root)) else None


def esc(s: str) -> str:
    return html.escape(str(s), quote=True)


def strip_tags(s: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", s))


if __name__ == "__main__":
    main()
