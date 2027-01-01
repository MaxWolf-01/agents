#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# dependencies = ["tyro", "pyyaml", "markdown-it-py[linkify]"]
# ///
"""Pick up a handoff: print it in full, retire it from the agent repo, and link this session's page to the page of the session that wrote it.

After printing it, `git rm`s the handoff in the agent repo that holds it and commits that removal
alone. Where another session wrote it, this session's directory (the one `session-page` prints) gets
`previous`, naming that session, unless it has one already, that session's `session.md`, and the handoff as
`handoff.md`; that session's page is then rendered
again from its transcript, in the background, so that it links forward and says what went on here. A handoff that names no
session or says `purpose: fork`, as older ones may, one this session wrote itself, and the pickup of
a dispatched worker or a print-mode session link nothing.

mx's record of the session that wrote the handoff goes on in this context. Where another context picked it up before,
this is a session of its own that names that one. One of a session of another machine takes that session over, where that
machine answers, and else makes one of its own. Where it does not answer, the first thing printed, under how
long the whole is, is which machine that is and which jobs the session had open there, as of its copy here; where that shows only once the machine is dialled,
in the background, a message tells the session (`out_of_reach.py`).

Before a handoff another session wrote comes what that session left open, where it left anything: the
questions, to-dos and plan steps its page holds open, its jobs that still run, and the dispatched workers it has not
seen end (`left_open.py`). A page this session links from takes them over, unless a record of its own already uses one of
their tags, and is rendered with them at once. No host but this machine is asked for any of it.

Then comes what was said before (`said_before.py`): of the context that wrote the handoff everything the user typed and
every turn record, in order, and of those further back what the user typed last, up to a bound, with the paths of the rest.

A job then reads that session for the threads the user raised in it that have no home, and files a ticket for each
(`thread_reader.py`), once for a session whichever of its handoffs is picked up first. MX_THREAD_READER=off turns it off.

`--after` stands in for the handoff where a context was cleared and wrote none: its page is linked and what it left open
and what was said before are printed, and nothing is retired or read for threads.

What it did is said on stderr, before the handoff, with the command that shows the handoff again
from git. Exits 1, saying why and having done nothing, where the file is no handoff directly under
an `agent/handoffs/`, or one never committed or edited since; and where git refuses the removal or
the commit anyway, after printing and linking the handoff.

Examples:

    pickup.py /home/u/lamp/agent/handoffs/2026-10-06-ledger.md

    pickup.py --preview 46944b2a-c996-4889-b308-48c1d884a675

    pickup.py --after 46944b2a-c996-4889-b308-48c1d884a675
"""

import contextlib
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from itertools import chain, takewhile
from pathlib import Path
from typing import Annotated

import tyro
import yaml

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / "session-page"), str(Path(__file__).resolve().parents[2] / "adapters")]
import session_log  # noqa: E402
from base_harness import by_context, called, moved_away, picked_up, session_id, transcript_of, within  # noqa: E402
import crossing  # noqa: E402
import found_threads  # noqa: E402
import out_of_reach  # noqa: E402
from outlives import outliving  # noqa: E402
from left_open import ASK_S, BIN, CARRIED, Ask, asked, left_open, line_of, put_on_page, said  # noqa: E402
from live_hook import locked  # noqa: E402
from said_before import SHOWS, said_before  # noqa: E402
from session_dir import left_alone  # noqa: E402
from session_page import (  # noqa: E402
    HANDOFF, PAGE, PAGES, PREVIOUS, RecordError, account, draws_pages, goes_on_in, located, make_session_directory, pages_directory, predecessor, read_session,
    sessions_before, taken_over, title_of, took_over, went_on_from, write_page,
)


READER = Path(__file__).resolve().with_name("thread_reader.py")
READER_OFF = "MX_THREAD_READER"
READING = """# Threads without a home

The job `{name}` reads what the user typed in the context before for threads that have no home, and files a ticket for each.
It takes about half a minute and holds nothing up. Once its end reaches you, do what `job log {name} all` says.

"""
# First in what is printed, since a shell tool that cuts a long output short keeps its start.
LENGTH = """Read all {length:,} characters of this. Where your shell tool cut it short, it names the file that holds the whole: read that file to its end.
Where it names none, print it again into a file and read that: `{again} > <file>`.

"""


@dataclass
class Args:
    handoff: Annotated[Path | None, tyro.conf.Positional, tyro.conf.arg(metavar="HANDOFF")] = None
    """The handoff file, in an `agent/handoffs/` directory."""
    preview: Annotated[str, tyro.conf.arg(metavar="SESSION-ID")] = ""
    """In place of a handoff: print what the pickup of one by this session would print before it, as things stand now,
    and change nothing."""
    after: Annotated[str, tyro.conf.arg(metavar="SESSION-ID")] = ""
    """In place of a handoff: go on from this session's context, which was cleared and wrote none."""


def main() -> None:
    if sys.argv[1:2] == ["render"]:  # the detached child, told the directory of each page
        directories = [Path(d) for d in sys.argv[2:]]
        for directory in chain(directories, earlier(*directories) if len(directories) > 1 else ()):
            session_log.log(directory.name, picked_up=render(directory))
        return None
    args = tyro.cli(Args, description=__doc__)
    if sum(map(bool, (args.handoff, args.preview, args.after))) != 1:
        sys.exit("pickup.py takes a handoff, or --preview or --after with a session's id")
    if args.preview:
        return preview(args.preview)
    if args.after:
        return go_on_after(args.after, start_render)
    sys.exit(1 if pick_up(args.handoff.resolve(), start_render, start_job) else 0)


def pick_up(handoff: Path, renders: Callable[..., object], starts: Callable[..., str]) -> bool:
    """Whether git refused to remove the handoff. `renders` renders the pages in the directories it is given; `starts` starts
    a job, by its name and command, and says why where it did not."""
    if handoff.parent.parts[-2:] != ("agent", "handoffs") or not handoff.is_file():
        sys.exit(f"{handoff} is no file directly under an agent/handoffs/ directory")
    if refused := uncommitted(handoff):
        sys.exit(f"pickup.py: nothing done: {refused}")
    text = handoff.read_text()
    linked, before = link(continues(text), text)
    say(f"linked: {linked}")
    which, missing = recorded(text)
    say(f"recorded: {which}")
    brought, heard = brings(continues(text)), hears(continues(text))
    held = git(handoff, "rev-parse", "HEAD").stdout.strip()
    retired, failed = retire(handoff)
    say(f"retired: {retired}")
    reading = read_for_threads(handoff, held, continues(text), starts)  # after that commit: it commits tickets in the same repo
    render_with(renders, before)
    again = f"({SHOWS} {continues(text)}; git -C {handoff.parents[1]} show {held}:handoffs/{handoff.name})"
    print(led(missing + brought + reading, heard, again, text), end="" if text.endswith("\n") else "\n", flush=True)
    return failed


def go_on_after(session: str, renders: Callable[..., object], ask: Ask = asked) -> None:
    linked, before = link(session)
    say(f"linked: {linked}")
    brought, heard = brings(session, ask), hears(session)
    render_with(renders, before)
    print(led(brought or f"The context before, {session}, left nothing open.\n" + "\n" * bool(heard), heard, f"{SHOWS} {session}"), end="")


def render_with(renders: Callable[..., object], before: Path | None) -> None:
    """This session's page, there from now on rather than from its first turn's end, and the one before it."""
    own = pages_directory(account(), session_id())
    if pages := [*([own] if (own / PREVIOUS).is_file() and draws_pages(own) else []), *([before] if before else [])]:
        renders(*pages)


def preview(session: str, ask: Ask = asked) -> None:
    try:
        left = left_open(session, ask)
    except RecordError as e:
        sys.exit(f"pickup.py: the page of {session} does not parse: {e}")
    if left.page is None:
        say(f"no page of session {session} on this host")
    elif not left:
        say(f"session {session} left nothing open")
    told = said(left, f"`turns/{CARRIED}` in this session's directory")
    print(led(told and f"{told}\n", heard_in(session), f"{SHOWS} {session}"), end="")


def led(opens: str, heard: str, again: str, handoff: str = "") -> str:
    """All that is printed, led by its length where what was said before makes it long, and by the command that prints it `again`."""
    text = opens + heard + handoff
    return LENGTH.format(length=len(text), again=again) + text if heard else text


def brings(before: str, ask: Ask = asked) -> str:
    """What the context `before` left open, as the text that goes before its handoff, put on this session's page where
    that can take it. A page that cannot be read keeps no handoff from being picked up."""
    if not before or before == session_id():
        return ""
    try:
        left = left_open(before, ask)
    except (RecordError, OSError) as e:
        say(f"left open: not known: {e}")
        return ""
    record = put_on_page(left)
    return f"{told}\n" if (told := said(left, str(record or ""))) else ""


def hears(before: str) -> str:
    """What the contexts before this one said, the last of them `before`."""
    return "" if not before or before == session_id() else heard_in(before)


def heard_in(context: str) -> str:
    """What was said in the context and those before it. Whatever fails in reading it keeps no handoff from being picked up."""
    try:
        return said_before(context)
    except Exception as why:
        say(f"said before: not known: {type(why).__name__}: {why}")
        return ""


def read_for_threads(handoff: Path, held: str, before: str, starts: Callable[..., str]) -> str:
    """Have the session `before`, whose handoff this one picks up, read for the user's threads without a home; what this
    session is told of it."""
    own = session_id()
    if not before or not own or predecessor(pages_directory(account(), own)) != before:
        return ""
    if os.environ.get(READER_OFF) == "off":
        say("threads: not looked for: switched off")
        return ""
    if (directory := located(pages_directory(account(), own), before)) is None:
        say(f"threads: not looked for: session {before} has no page here")
        return ""
    try:
        (directory / found_threads.THREADS).touch(exist_ok=False)
    except FileExistsError:
        say("threads: looked for already, at an earlier pickup from the same session")
        return ""
    name = f"threads-of-{before[:8]}"
    if why := starts(name, str(READER), str(directory), str(handoff.parents[1]), held, f"handoffs/{handoff.name}"):
        found_threads.write(directory, [], failed=why)
        say(f"threads: not looked for: {why}")
        return ""
    return READING.format(name=name)


def start_job(name: str, *command: str) -> str:
    try:
        done = subprocess.run([str(BIN / "job"), "run", name, "--", *command], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=ASK_S)
    except subprocess.TimeoutExpired:
        return f"`job run {name}` did not return within {ASK_S} s"
    return f"`job run {name}` failed: {done.stderr.strip()[-300:]}" if done.returncode else ""


def say(line: str) -> None:
    print(f"pickup.py: {line}", file=sys.stderr, flush=True)


def link(before: str, handoff: str = "") -> tuple[str, Path | None]:
    """Write `previous` for this session where it goes on from another one, `before`, with that one's title and the text
    of its `handoff`; what came of it, and the directory of that session, whose page is to link forward."""
    own = session_id()
    if not before:
        return "nothing: the handoff names no session, or is an older one's fork", None
    if before == own:
        return "nothing: this session wrote the handoff", None
    if unread := left_alone():
        return f"nothing: a {unread} has no page", None
    if not own:
        return "nothing: no session id, so no session directory (run it inside a Claude Code or Antigravity session)", None
    if (directory := make_session_directory(Path.cwd(), own)) is None:
        return f"nothing: {Path.cwd()} is in no project with an agent repo", None
    if (directory / PREVIOUS).exists():
        return f"nothing: {directory / PREVIOUS} already names {(directory / PREVIOUS).read_text().strip()}", None
    (directory / PREVIOUS).write_text(before + "\n")
    if handoff:
        (directory / HANDOFF).write_text(handoff)
    if (title := next(filter(None, map(title_of, sessions_before(directory))), "")) and not (directory / "session.md").exists():
        (directory / "session.md").write_text(f"# {title}\n")
    if (page := went_on_from(directory)) is None:
        return f"{directory / PREVIOUS} names {before}, which has no page here to link forward", None
    return f"{directory / PREVIOUS} names {before}, whose page is rendered again in the background, linking forward", page


def recorded(text: str) -> tuple[str, str]:
    """Go on as the session whose context wrote the handoff; which that is, and what this session is told of a machine that
    does not answer. What fails here keeps no handoff from being picked up."""
    before, now, missing = continues(text), time.time(), ""
    try:
        with within(4):
            away = moved_away(by_context(before), before) if before else None
            record = picked_up(session_id(), before, now) if before else None
    except Exception as why:
        return f"nothing: {type(why).__name__}: {why}", ""
    if not record:
        return "nothing: the handoff continues no session, this runs in none, or mx's records are off", ""
    try:
        with within(4):
            missing = out_of_reach.missing(away, now) if away else ""
    except Exception as why:
        say(f"what may be missing: not known: {type(why).__name__}: {why}")
    with contextlib.suppress(Exception):  # a machine it was taken over from is to let go of it
        crossing.start_links()
    whose = f", which comes from {record['origin']['session'] or record['origin']['context']}" if record["origin"] else ""
    return f"this is session {called(record)}, with the id {record['id']}{whose}", missing


def continues(text: str) -> str:
    """The session a handoff's frontmatter names, by an id that is safe as a directory name; empty where it names none,
    and for a fork's, which handoffs once said they were."""
    m = re.match(r"---\n(.*?)\n---(?:\n|$)", text, re.S)
    try:
        front = yaml.load(m.group(1), Loader=yaml.BaseLoader) if m else None
    except yaml.YAMLError:
        return ""
    if not isinstance(front, dict) or front.get("purpose") == "fork":
        return ""
    session = front.get("session")
    return session if isinstance(session, str) and re.fullmatch(r"[\w-]+", session) else ""


def start_render(*directories: Path) -> None:
    """In a process of its own, since reading a long session's transcript and rendering its page takes seconds."""
    subprocess.Popen(outliving([sys.executable, __file__, "render", *map(str, directories)]),
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def earlier(new: Path, before: Path) -> list[Path]:
    """The pages before `before` an item stood on that the page in `new` holds now, each of which links to it there."""
    return list(takewhile(lambda d: new in taken_over(took_over(goes_on_in(d))).values(), [*filter(None, line_of(before.name).values())][1:]))


def render(directory: Path) -> str:
    """Render the page of the session whose directory is `directory` again, from its transcript
    in the account or base harness the directory sits under, else this session's, and say what came
    of that."""
    held = directory.parents[1] if directory.parent.name == PAGES else account()
    if (theirs := transcript_of(held, directory.name)) is None:
        return f"no transcript under {held}: it links forward from its next render"
    try:
        with locked(directory):
            write_page(read_session(directory, theirs), datetime.now())
    except (RecordError, OSError) as e:
        return f"not rendered: {e}"
    return f"rendered again, linking forward: {directory / PAGE}"


def git(handoff: Path, *args: str) -> subprocess.CompletedProcess:
    """git run in the agent repo that holds the handoff, from its root, since removing the last
    handoff removes the directory that held it."""
    return subprocess.run(["git", "-C", str(handoff.parents[1]), *args], capture_output=True, text=True)


def uncommitted(handoff: Path) -> str:
    """Why git would refuse to remove the handoff (never committed, or edited since it was), with
    what to do about it; empty where nothing stands in the way."""
    name = handoff.name
    if git(handoff, "ls-files", "--error-unmatch", "--", f"handoffs/{name}").returncode != 0:
        return f"{handoff} was never committed in {handoff.parents[1]}: commit it there, then pick it up"
    if git(handoff, "status", "--porcelain", "--", f"handoffs/{name}").stdout.strip():
        return f"{handoff} has changes not committed in {handoff.parents[1]}: commit them, then pick it up"
    return ""


def retire(handoff: Path) -> tuple[str, bool]:
    """`git rm` the handoff and commit that removal alone; what came of it, and whether git refused."""
    name = f"handoffs/{handoff.name}"
    for step in (["rm", "-q", "--", name], ["commit", "-q", "-m", f"pick up handoff {handoff.stem}", "--", name]):
        if (done := git(handoff, *step)).returncode != 0:
            return f"git {' '.join(step)} in {handoff.parents[1]} failed: {(done.stderr or done.stdout).strip()}", True
    commit = git(handoff, "rev-parse", "--short", "HEAD").stdout.strip()
    return f"removed in {commit}; read it again with `git -C {handoff.parents[1]} show {commit}^:{name}`", False


if __name__ == "__main__":
    main()
