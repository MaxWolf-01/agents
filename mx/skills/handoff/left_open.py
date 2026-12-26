"""What a session leaves the context that picks its handoff up (`pickup.py`): the questions, to-dos and plan steps its
page holds open, and the jobs and dispatched workers that still run, its own and those of the contexts before it.

The new session's page takes them over as they stand: the questions and to-dos, under their own tags, as the record
`session_page.CARRIED`, and the plan steps as the new `plan`.
A context's jobs are those whose meta names it, and its workers those a `dispatch` command of its transcript spawned,
resumed or waited on.
"""

import os
import re
import subprocess
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path

from base_harness import homes, read_transcript, session_id, transcript_of
from narrator import LINK_TARGET
from session_page import (
    CARRIED, FRONTMATTER, LEAD, PAGE, STAMP, URL, Question, RecordError, Session, TicketQuestion, ToDo, account, file_part, local_file,
    located, open_todos, pages_directory, predecessor, read_session, split_sections, waits,
)
from session_plan import PLAN, PlanStep, plan_text, undone, walk
from transcripts import SHELLS

BIN = Path(__file__).resolve().parents[2] / "bin"
ASK_S = 20  # for one command's answer, since a worker host that is off holds `dispatch ps` until ssh gives up
DISPATCHED = re.compile(r"\bdispatch\s+(?:ctl\s(?:[^\n]*\s)?(?:spawn|resume)|wait)\s")
TICKET_LINE = re.compile(r"\s+- Ticket:")
BLIND_PATH = re.compile(r"^(\s+- Blind:\s*)(\S+)", re.M)

Ask = Callable[..., str]  # a command of mx's by its name and arguments, answered with its stdout


def asked(command: str, *args: str) -> str:
    return answer_of(subprocess.run([str(BIN / command), *args], capture_output=True, text=True, errors="replace", timeout=ASK_S,
                                    stdin=subprocess.DEVNULL, env={k: v for k, v in os.environ.items() if k != "COLUMNS"}))


def answer_of(done: subprocess.CompletedProcess) -> str:
    if not done.stdout:  # `dispatch ps` exits 1 beside a whole table where one host did not answer
        done.check_returncode()
    return done.stdout


@dataclass(frozen=True)
class LeftOpen:
    session: str
    page: Path | None = None  # None where the session has no page on this host
    questions: tuple[Question | TicketQuestion, ...] = ()
    todos: tuple[ToDo, ...] = ()
    written: tuple[str, ...] = ()  # each of the questions, then each of the to-dos, as its record has it, its links absolute
    steps: tuple[PlanStep, ...] = ()
    running: tuple[str, ...] = ()  # the jobs and workers, a line of markdown each
    unknown: tuple[str, ...] = ()  # what could not be learned of them, a line each
    at: datetime | None = None  # when the page's newest record was written, or the session began where it has none

    def __bool__(self) -> bool:
        return bool(self.questions or self.todos or self.steps or self.running or self.unknown)


def left_open(session: str, ask: Ask = asked) -> LeftOpen:
    """Raises RecordError where a record of the session's page does not parse."""
    contexts = line_of(session)
    (jobs, untold), (workers, silent) = jobs_of(contexts, ask), workers_of(commands_of(contexts), ask)
    said_in = transcript(session) or Path(os.devnull)
    left = LeftOpen(session, running=(*jobs, *workers), unknown=(*untold, *silent), at=began(said_in))
    if (directory := contexts[session]) is None:
        return left
    page = read_session(directory, said_in)
    steps = undone(tuple(moved(s, page) for s in page.plan))
    waited_on = {tag for s in walk(steps) for tag in s.waits} - page.settled.keys()
    # a ticket's ruling may only say where the question went, so it settles none a step still waits on
    questions = [(t, q) for t in page.turns for q in t.questions if waits(q, page.settled) or q.handle in waited_on]
    todos = open_todos(page)
    records = [*page.turns, *page.chats]
    return replace(
        left, page=directory / PAGE, questions=tuple(q for _, q in questions), todos=tuple(d for _, d in todos),
        written=tuple(as_written(turn.path, item, page) for turn, item in [*questions, *todos]),
        steps=steps, at=max((r.written or datetime.fromtimestamp(r.path.stat().st_mtime, UTC) for r in records), default=left.at))


# ---- the contexts --------------------------------------------------------------


def line_of(session: str) -> dict[str, Path | None]:
    """The session and each one before it that a handoff led on from, the newest first, with its directory where it has
    a page."""
    found: dict[str, Path | None] = {}
    # the session that asks knows the agent repo, which may hold the page of the one it asks for
    seen_from = pages_directory(account(), session_id() or session)
    while session and session not in found:
        found[session] = located(seen_from, session)
        seen_from = found[session] or seen_from
        session = predecessor(found[session]) if found[session] else ""
    return found


def transcript(session: str) -> Path | None:
    return next((t for home in homes() if (t := transcript_of(home, session))), None)


def began(transcript: Path) -> datetime | None:
    return next((datetime.fromisoformat(e["timestamp"]) for e in read_transcript(transcript) if "timestamp" in e), None)


def commands_of(sessions: Iterable[str]) -> list[str]:
    """Every shell command the sessions ran."""
    entries = (e for s in sessions if (t := transcript(s)) for e in read_transcript(t) if e.get("type") == "assistant")
    blocks = (b for e in entries for b in e.get("message", {}).get("content") or [] if isinstance(b, dict) and b.get("name") in SHELLS)
    return [command for b in blocks if isinstance(command := (b.get("input") or {}).get(SHELLS[b["name"]]), str)]


# ---- what still runs -------------------------------------------------------------


Runs = tuple[list[str], list[str]]  # what runs, and what could not be learned of it


def jobs_of(sessions: Iterable[str], ask: Ask) -> Runs:
    """The jobs the sessions started (`job --help` says what a job's meta holds)."""
    state = Path(os.environ.get("JOB_STATE_DIR") or Path.home() / ".local/state/jobs")
    named = {meta.parent.name for meta in state.glob("*/meta")
             if not (meta.parent / "status").exists() and starter(meta) in set(sessions)}
    if not named:
        return [], []
    try:
        running = [words for line in ask("job", "probe").splitlines() if (words := line.split())[1:2] == ["running"] and words[0] in named]
        return [f"job `{name}` since {since}: `{command_of(ask('job', 'log', name, '0'))}`" for name, _, _, since, *_ in running], []
    except (OSError, subprocess.SubprocessError) as why:
        return [], [f"whether {', '.join(f'job `{name}`' for name in sorted(named))} still runs: `job` gave no answer ({type(why).__name__})"]


def starter(meta: Path) -> str:
    """The session that started the job."""
    head = meta.read_text(errors="replace").partition("\ncmd=")[0]
    return next((line.removeprefix("session=") for line in head.splitlines() if line.startswith("session=")), "")


def command_of(log: str) -> str:
    """The command on the first line `job log` prints, `<name> running  <command>`, short enough for a list."""
    command = log.partition("\n")[0].partition("  ")[2].replace("`", "'")
    return command if len(command) <= 100 else f"{command[:100]}…"


def workers_of(commands: list[str], ask: Ask) -> Runs:
    """The workers one of the commands dispatched or waited on."""
    dispatches = [c for c in commands if DISPATCHED.search(c)]
    if not dispatches:
        return [], []
    try:
        rows = [cells for line in ask("dispatch", "ps").splitlines()[1:] if len(cells := line.split()) > 4]
    except (OSError, subprocess.SubprocessError) as why:
        return [], [f"which workers still run: `dispatch ps` gave no answer ({type(why).__name__})"]
    theirs = [f"worker `{slug}` on {host}, cut from {base}" for host, base, slug, state, *_ in rows
              if state == "running" and any(re.search(rf"(?<![\w-]){re.escape(slug)}(?![\w-])", c) for c in dispatches)]
    silent = [host for host, _, _, state, *_ in rows if state == "unreachable"]
    return theirs, [f"whether a worker runs on {', '.join(silent)}, which did not answer"] if silent else []


# ---- what the page holds open ----------------------------------------------------


def as_written(record: Path, asked: Question | TicketQuestion | ToDo, page: Session) -> str:
    """The question or to-do as its record has it, each link leading where it led on that session's page. One its ticket no
    longer holds open is the session's own from here on, with what the ticket says of it: the new page would show it as
    answered."""
    _, sections = split_sections(record, FRONTMATTER.sub("", record.read_text(), count=1), 1, {LEAD, "Questions", "To do", "Links", "Details"})
    items = (item for name in ("Questions", "To do") if name in sections for item in re.split(r"^(?=- \[)", sections[name][1], flags=re.M))
    item = next(item for item in items if item.startswith(f"- [{asked.handle}]"))
    if ticket := on_ticket(asked):
        first, *rest = item.splitlines()
        item = "\n".join([first + ticket, *(line for line in rest if not TICKET_LINE.match(line))])
    item = LINK_TARGET.sub(lambda m: f"]({absolute(m[1], page)})", item)
    return BLIND_PATH.sub(lambda m: m[1] + absolute(m[2], page), item).rstrip()


def moved(step: PlanStep, page: Session) -> PlanStep:
    return replace(step, see=tuple(absolute(path, page) for path in step.see), under=tuple(moved(s, page) for s in step.under))


def absolute(path: str, page: Session) -> str:
    """A path of the session's records as any other session's reads it; an anchor of its page with that page's address."""
    if path.startswith("#"):
        return f"{(page.directory / PAGE).as_uri()}{path}"
    file = file_part(path)
    return path if URL.match(path) else f"{local_file(file, page.root, page.directory)}{path[len(file):]}"


# ---- on the new page, and said ---------------------------------------------------


def put_on_page(left: LeftOpen) -> Path | None:
    """Give this session's page what was left open; the record that holds it, or None where the page cannot take it: a
    session with no directory or one that continues another, or one whose own records already use one of the tags."""
    if not left or left.at is None or not (own := session_id()):
        return None
    directory = pages_directory(account(), own)
    record = directory / "turns" / CARRIED
    if predecessor(directory) != left.session:
        return None
    if record.exists():
        return record
    record.parent.mkdir(exist_ok=True)
    record.write_text(record_of(left, left.at))
    try:
        read_session(directory, Path(os.devnull))
    except RecordError:
        record.unlink()
        return None
    if left.steps:
        plan = directory / PLAN
        own = plan.read_text().rstrip() if plan.exists() else ""
        plan.write_text(f"{own}\n{plan_text(left.steps)}".lstrip("\n"))
    return record


def record_of(left: LeftOpen, at: datetime) -> str:
    asked = len(left.questions)
    # `written` before this session began, so its Stop hook reads the record as none this turn wrote
    sections = [f"---\ndate: {at.astimezone():%Y-%m-%d}\n{STAMP}: {at.isoformat()}\n---", f"# Carried over from the context before: {counted(left)}",
                "\n".join([*(f"- Still running: {line}" for line in left.running), *(f"- Not known: {line}" for line in left.unknown)]),
                "\n".join(["## Questions\n", *left.written[:asked]] if asked else []),
                "\n".join(["## To do\n", *left.written[asked:]] if left.todos else [])]
    return "\n\n".join(filter(None, sections)) + "\n"


def counted(left: LeftOpen) -> str:
    counts = ((len(left.questions), "question", "questions"), (len(left.todos), "to-do", "to-dos"),
              (len(list(walk(left.steps))), "plan step", "plan steps"), (len(left.running), "run under way", "runs under way"))
    return ", ".join(f"{n} {one if n == 1 else more}" for n, one, more in counts if n) or "what still runs is not known"


def said(left: LeftOpen, record: str) -> str:
    """What the session that picks the handoff up reads, `record` where its page holds the same; empty where nothing was
    left open."""
    if not left:
        return ""
    listed = {
        "Questions": [f"- {q.handle} **{q.headline}** {getattr(q, 'detail', '')}".rstrip() + on_ticket(q) for q in left.questions],
        "To do": [f"- {d.handle} **{d.headline}** {d.detail}".rstrip() for d in left.todos],
        "Plan steps not done": plan_text(left.steps).splitlines(),
        "Still running": [f"- {line}" for line in left.running],
        "Not known": [f"- {line}" for line in left.unknown],
    }
    where = (f"This session's page holds all of it: {record} has each question and to-do whole, under its own tag, and `plan` the steps. "
             f"A turn's `answered:` or `superseded:` settles one as it does this session's own."
             if record else "This session's page does not hold them: ask again, under its own tags, what still waits on the user."
             if left.questions or left.todos else "")
    page = f"The page they stood on: {left.page.as_uri()}, where `#q7` opens Q7 and `#a2` opens A2." if left.page else ""
    parts = ["# Left open by the context before", "\n".join(filter(None, [where, page])),
             *(f"## {name}\n\n" + "\n".join(lines) for name, lines in listed.items() if lines)]
    return "\n\n".join(filter(None, parts)) + "\n"


def on_ticket(q: Question | TicketQuestion | ToDo) -> str:
    """What the ticket of a question it no longer holds open says of it."""
    if not isinstance(q, Question) or not q.ruled:
        return ""
    if q.named is None:
        return f" ({q.ticket}, no longer in the tracker)"
    return f" ({q.ticket}, " + (f"ruled {q.named.ruled}: {' '.join(q.named.answer.split())})" if q.named.ruled else "its ticket done with it unruled)")
