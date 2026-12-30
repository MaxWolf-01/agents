#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml", "markdown-it-py[linkify]"]
# ///
"""Stop hook: what the end of a turn does to the session page.

It reads the Stop hook JSON on stdin; `decide` answers with a Verb over the session's own
directory, and `end_turn` applies it. A session's first turn that ends on a reply creates its
directory, holding that reply as a chat turn, so every session someone sits at has a page from then
on. The turn's record is written by then, by the narrator (narrator.py) or the agent. A turn that
ends, rather than being sent back, empties the live file its calls showed in while it ran (`live_hook.no_turn`).

It leaves alone a session nobody reads the page of: DISPATCH_WORKLOG set (a dispatched worker), or
a print-mode session (`base_harness.print_mode`).

A render that ends the session's first turn starts the look for earlier sessions on its subject (earlier.py), a
process of its own that the turn does not wait for. Every render starts another, for the questions the user asked
(find_questions.py).

A render opens no artefact: the page lists what the turn linked under it, and the user opens
each from there. The page itself opens in the browser, through `xdg-open`, only where no container
hub answers, and only on the render that writes it first, since a repeat would be another tab: the
hub finds a session's page on disk and reloads it once it is written anew. The open is a line of the
log saying what came of it.

Where a hub answers, every file the page links opens from it: the hook files in the session's unit, minimized,
each one the hub would refuse to serve (`file_links`), short of one that holds a secret by its place, whose link
the checks on the record sent back.

A turn whose answer is on the page ends without a chat message of its own, so a render whose turn
wrote a record shows the user what the terminal reads in its place: the
record's headline, a line linking the hub's tab at the session's unit, or the page's file where no
hub answers, and under it a line for each question and to-do waiting on them (`waiting`).

Every decision is one JSON line in `session_log.LOG`: the verb, why the
hook took that path, and the session directory it resolved. A record that links pages an agent made leaves one more,
which says what the user was shown and by what it was made (`pages_shown`), for `shown` to join with what became of it.
"""

import http.client
import json
import os
import shutil
import socket
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

sys.path[:0] = [str(Path(__file__).resolve().parent), *(str(Path(__file__).resolve().parents[2] / at) for at in ("adapters", "skills/show"))]

import session_log  # noqa: E402
from base_harness import on_the_hub, read  # noqa: E402
from cold_stamp import digest  # noqa: E402
from installed import mx_at  # noqa: E402
from live_hook import locked, no_turn  # noqa: E402
from session_dir import left_alone, session_directory  # noqa: E402
from session_page import (  # noqa: E402
    CARRIED, EARLIER, NOTES, PAGE, Question, RecordError, Session, Turn, carry_earlier_records, chat_path, chat_record, check_written, holds_secret,
    inline, linked_by, linked_files, made_page, make_session_directory, note_account, numbered, open_questions, open_todos, own_records, read_session,
    read_stamped, strip_tags, write_page, write_whole, written_this_turn,
)

Verb = Literal["render", "send back", "allow"]


@dataclass(frozen=True)
class Decision:
    """What the turn's end comes to, and what the agent is sent back with."""

    verb: Verb
    why: str  # which path the hook took, for the log
    reason: str = ""  # what the agent reads, where it is sent back; empty otherwise
    chat: tuple[Path, str] | None = None  # the chat turn's record a render writes first, as its path and text
    headline: str = ""  # the record's headline, the first line a render's turn that wrote a record shows
    shown: str = ""  # the line under the headline, up to the link `end_turn` adds
    waiting: tuple[str, ...] = ()  # the lines under it, one per open question or to-do


# The container hub's half of the contract, which `container-hub --help` names: the
# socket it listens on, the variable that moves it, the path it answers while it runs with its
# address, its tab at a session's unit, which links it does not serve, and the filing of a page.
HUB_SOCKET = "~/.local/state/container-hub/hub.sock"
HUB_SOCKET_VARIABLE = "CONTAINER_HUB_SOCKET"
HUB_HEALTH = "/.health"
HUB_UNIT = "/u/{session}"
HUB_REFUSED = "/api/copies"
HUB_OPEN = "/api/open"
HUB_WAIT = 8  # seconds the filing of a page's links may hold a turn's end; the next turn files what is left

# How every send-back, the write hook's too, asks the turn to end, as RULES.md has it.
END = (
    "end the turn without a chat message: the Stop hook shows the user the record's headline, the page's link and "
    "what waits on them, so what the user needs goes in the record"
)
UNPARSED = f"Fix the record, then {END}, as you would have without this error. The page renders once every record parses."
UNRECORDED = (
    "The user answered {answered}, put to them for a ticket, and the ticket holds it open still. Record each "
    f"answer on its ticket (`tracker rule`), then {END}."
)
UNCHECKED = f"Fix the record, then {END}, as you would have without this error."
# Why a record `check_written` refuses is sent back, for the log.
UNFIT = "reference in words, retired form, ticket question not open or link to nothing, a secret or a page not read cold"
UNNARRATED = ("{notes} has no record, so the user cannot read this turn yet. Run `session-page narrate`, answer in the notes what it "
              f"asks, and {END}.")


def decide(hook: dict, directory: Path | None) -> Decision:
    """What to do with the turn the hook JSON describes, over the session directory. "This turn"
    runs from the prompt that started it (`session_page.turn_start`), whoever sent that prompt.

    A session left alone, or outside a project with an agent repo, lets the turn end, and so does a
    session with no directory whose turn ended on no text. Otherwise:

    - A record that does not parse is sent back with the reason the reader gives, every time, and
      nothing renders. The write hook catches one as it is written; this catches one it never saw.
    - A record this turn wrote that no Write call covers gets its write time stamped
      (`session_page.stamp_written`), so it is the turn's whatever wrote it, and the checks the
      write hook makes on a Write (`session_page.check_written`), which it never saw.
    - Notes this turn wrote that no record was written from are sent back to be narrated, once: a turn
      the hook already continued renders without the record, its reply as a chat turn.
    - What is found goes back in one send-back, with an answer to a ticket's question the ticket has
      not recorded; a turn the hook already continued is sent back for none of it, so it renders.
    - Otherwise the page renders. Where this turn wrote no record and ended on a reply, the reply
      is written first as a chat turn (`session_page.CHAT`), which takes no
      number of the agent's records; `end_turn` creates the session's directory for it where there is
      none yet. Where this turn wrote a record, the render comes with the lines the user sees in place
      of a chat message (`headline`, `shown`, short of its link, and `waiting`).
    """
    if unread := left_alone():
        return Decision("allow", unread)
    if directory is None:
        return Decision("allow", "no project with an agent repo")
    event = read(hook)
    reply, again = event.reply.strip(), event.again
    if not directory.is_dir() and not reply:
        return Decision("allow", "no session directory")
    try:
        session, stamped = read_stamped(directory, event.transcript)
    except RecordError as e:
        return Decision("send back", "record does not parse", f"{e}\n{UNPARSED}")
    turn = written_this_turn(session)
    said = {}
    if not again and (unrecorded := answered_for_tickets(session)):
        said["ticket question answered, unrecorded"] = UNRECORDED.format(answered=", ".join(unrecorded))
    if stamped and not again:
        try:
            check_written(session, {path.resolve() for path in stamped}, turn)
        except RecordError as e:
            said[UNFIT] = f"{e}\n{UNCHECKED}"
    if not again and (left := unnarrated(session)):
        said["notes with no record"] = UNNARRATED.format(notes=left)
    if said:
        return Decision("send back", " and ".join(said), "\n\n".join(said.values()))
    if turn is None and reply:
        now = datetime.now(UTC)
        return Decision("render", "chat reply recorded", chat=(chat_path(directory / "turns", now), chat_record(event.reply, now)))
    if turn is None:
        return Decision("render", "no record written this turn")
    asked = waiting(session)
    return Decision("render", "record written this turn", headline=plain(turn.headline), shown=shown(asked), waiting=asked)


def unnarrated(session: Session) -> Path | None:
    """The notes written since this turn began that have no record."""
    written = numbered(session.directory / NOTES)
    if not written or (session.directory / "turns" / written[-1].name).exists():
        return None
    changed = datetime.fromtimestamp(written[-1].stat().st_mtime, UTC)
    return written[-1] if session.began is None or changed > session.began else None


def answered_for_tickets(session: Session) -> list[str]:
    """Each question put to the user for a ticket that their answer settled while its ticket holds it
    open, as `Q8 (<ticket> D5)`: the page clears it on the answer, the ticket only once it is recorded."""
    return [f"{q.tag} ({q.ticket})" for t in session.turns for q in t.questions
            if isinstance(q, Question) and q.ticket and q.named is not None and q.named.open
            and q.tag in session.settled and session.settled[q.tag].how == "answered"]


def shown(asked: tuple[str, ...]) -> str:
    """The line under the headline of a turn whose answer is on the page, up to its link: whether a
    question waits on the user there, given the lines `waiting` names them in."""
    return f"session page · {'waiting on you' if asked else 'nothing waiting on you'}"


def waiting(session: Session) -> tuple[str, ...]:
    """A line for each open question, oldest first, then each open to-do: its tag, a ticket's
    question qualified by its ticket, `new` where a turn since the user's last message asked it, and
    its headline (`plain`)."""
    return tuple(f"{q.handle}{' new' if asked_since_spoke(session, t) else ''} · {plain(q.headline)}"
                 for t, q in [*open_questions(session), *open_todos(session)])


def plain(markdown: str) -> str:
    """A line of a record as the page's reader reads it, since the terminal renders no markdown: a
    link as its text, emphasis and code without their marks."""
    return strip_tags(inline(markdown, paths=False))


def asked_since_spoke(session: Session, turn: Turn) -> bool:
    """Whether the turn's record was written by the turn that holds the user's last message or a
    later one. A record with no write time is not."""
    return turn.written is not None and (session.spoke is None or turn.written > session.spoke)


class HubConnection(http.client.HTTPConnection):
    """HTTP to the container hub, over its socket."""

    def __init__(self, path: str, timeout: float):
        super().__init__("localhost", timeout=timeout)
        self.path = path

    def connect(self) -> None:
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.path)


def ask_hub(method: str, path: str, body: dict | None = None, timeout: float = 1) -> dict:
    """What the container hub on this host answers; empty where none does, or it refuses."""
    hub = HubConnection(os.path.expanduser(os.environ.get(HUB_SOCKET_VARIABLE) or HUB_SOCKET), timeout)
    try:
        hub.request(method, path, None if body is None else json.dumps(body))
        answer = hub.getresponse()
        said = json.loads(answer.read()) if answer.status == 200 else None
    # Refused, absent or timed out (OSError); something on the socket that speaks no HTTP
    # (HTTPException), or answers with a body that is no JSON (ValueError).
    except (OSError, http.client.HTTPException, ValueError):
        return {}
    finally:
        hub.close()
    return said if isinstance(said, dict) else {}


def hub_unit(session_id: str) -> str:
    """The container hub's tab at the session's unit, where a hub on this host answers its health
    check with its address; empty where none does."""
    url = ask_hub("GET", HUB_HEALTH).get("url")
    return url + HUB_UNIT.format(session=session_id) if isinstance(url, str) and url else ""


def file_links(session_id: str, cwd: Path, page: str) -> dict[str, list[str]]:
    """File each file the page links that the hub would refuse in the session's unit, so its link opens. Hands back
    those filed and those the hub did not take, by path; one that holds a secret is never handed over."""
    ends = time.monotonic() + HUB_WAIT
    urls = {file.as_uri(): str(file) for file in linked_files(page) if not holds_secret(file)}
    refused = ask_hub("POST", HUB_REFUSED, {"targets": list(urls)}, HUB_WAIT).get("copies", []) if urls else []
    came: dict[str, list[str]] = {}
    for url in refused:
        body = {"target": url, "session": session_id, "cwd": str(cwd), "aside": True, "by": "turn"}
        filed = "id" in ask_hub("POST", HUB_OPEN, body, max(0, ends - time.monotonic()))
        came.setdefault("filed" if filed else "not_filed", []).append(urls[url])
    return came


def pages_shown(session: Session, turn: Turn) -> dict | None:
    """The log's fields for the pages an agent made that the turn's record links, None where it links none: each page's
    path and its content (`cold_stamp.digest`), so that one shown again unchanged is no new round; and the mx the session
    runs."""
    pages = []
    for file in linked_by(session, turn):
        if made_page(file):
            pages.append({"path": str(file), "digest": digest(file.read_text(errors="replace"))})
    if not pages:
        return None
    return {"shown": pages, "turn": turn.number, "mx": mx_at()}


def open_in_browser(target: str) -> str:
    """Open a page, file or URL in the browser, without waiting on it, and say what came of that. A
    host with no `xdg-open`, or one that fails to start, leaves the turn as it was."""
    if not (opener := shutil.which("xdg-open")):
        return "no xdg-open on PATH"
    try:
        subprocess.Popen([opener, target], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
    except OSError as e:
        return f"{opener} did not start: {e}"
    return f"started {opener}"


def look_back(directory: Path, transcript: Path) -> subprocess.Popen:
    """Start the look for earlier sessions on the subject of the session whose directory is `directory`."""
    return started("earlier.py", directory, transcript)


def find_questions(directory: Path, transcript: Path) -> subprocess.Popen:
    """Start the finder of the user's questions on the session whose directory is `directory`."""
    return started("find_questions.py", directory, transcript)


def started(script: str, *given: Path) -> subprocess.Popen:
    return subprocess.Popen([sys.executable, str(Path(__file__).with_name(script)), *map(str, given)],
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def end_turn(hook: dict, opens: Callable[[str], str], looks: Callable[[Path, Path], object], finds: Callable[[Path, Path], object]) -> None:
    """Decide on the turn the hook JSON describes and apply it: `opens` puts a page in front of the user and says what
    came of that, `looks` starts the look for earlier sessions, `finds` the finder of the user's questions."""
    event = read(hook)
    if not left_alone():
        carry_earlier_records(event.cwd, event.session)
    directory = session_directory(event.cwd, event.session)
    decision = decide(hook, directory)
    session_log.log(event.session, verb=decision.verb, why=decision.why, directory=directory and str(directory))
    if decision.verb == "render":
        make_session_directory(event.cwd, event.session)
        if decision.chat:
            decision.chat[0].parent.mkdir(parents=True, exist_ok=True)
            write_whole(*decision.chat)
        note_account(directory)
        unit = hub_unit(event.session) if on_the_hub() else ""
        came: dict[str, list[str]] = {}

        def serve_links(rendered: str) -> None:
            """Before the page is written: a hub tab reloads it then, and draws a link the hub refuses as one to copy."""
            if unit:
                came.update(file_links(event.session, event.cwd, rendered))

        with locked(directory):  # a render for an answer that just came in (answer_hook.py) never lands over this one
            session = read_session(directory, event.transcript)
            page = directory / PAGE
            # a pickup renders the page before the session's first turn, for what it carries (`pickup.py`)
            begun = min((t.written for t in (*session.turns, *session.chats) if t.written and t.path.name != CARRIED), default=None)
            first = not page.exists() or begun is not None and page.stat().st_mtime < begun.timestamp()
            write_page(session, datetime.now(), before=serve_links)
        if len(own_records(directory)) == 1 and not (directory / EARLIER).exists():
            looks(directory, event.transcript)
        finds(directory, event.transcript)
        opened = ("not opened: the hub shows it" if unit
                  else opens(str(directory / PAGE)) if first else "not reopened: no hub answers")
        session_log.log(event.session, opened=opened, page=str(directory / PAGE), **came)
        if decision.shown:
            line = f"{decision.shown} · {unit or (directory / PAGE).as_uri()}"
            event.answer(shown="\n".join((decision.headline, line, *decision.waiting)))
            if pages := pages_shown(session, written_this_turn(session)):
                session_log.log(event.session, **pages)
    elif decision.verb == "send back":
        event.answer(context=decision.reason)
    # the turn is over, and the page just rendered holds its calls where it holds the turn
    if decision.verb != "send back" and directory is not None and directory.is_dir():
        no_turn(directory)


def main() -> None:
    end_turn(json.load(sys.stdin), open_in_browser, look_back, find_questions)


if __name__ == "__main__":
    main()
