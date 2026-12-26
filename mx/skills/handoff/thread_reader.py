#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# dependencies = ["tyro", "pyyaml", "markdown-it-py[linkify]"]
# ///
"""File a ticket for each thread the user raised in a session that has no home as its handoff is picked up.

A model (READER.md is its system prompt) reads what the user typed in the session, the last thing the agent wrote before each
of those messages, the handoff, and the tracker of every project the session touched: where it worked, and the paths its tool
calls name. Of a ticket it sees the title and the opening of the brief, of the rest of a tracker the titles.

Each thread it names becomes an open ticket in the tracker it belongs to, with the user's words, a priority and the reason for
it. A session it takes for the user's work for an employer gets tickets under ~/work alone. A thread that gets no ticket is
kept with the reason. What was found goes to stdout and into the session's directory (`found_threads.py`), from which the
page of each session that picked the handoff up shows it, and those pages are rendered again.

`pickup.py` starts it, once for a session. A reading that fails files nothing, exits 1 and can be run again; a session whose
reading succeeded is refused.

Examples:

    thread_reader.py ~/.claude/session-pages/46944b2a-c996-4889-b308-48c1d884a675 ~/lamp/agent 3f2a91c handoffs/2026-10-06-ledger.md
"""

import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Annotated

import tyro

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / beside) for beside in ("skills/session-page", "skills/tracker", "adapters")]
import found_threads  # noqa: E402
from agent_repo import TICKETS, tickets_at  # noqa: E402
from base_harness import homes, read_transcript, transcript_of  # noqa: E402
from earlier import OWN  # noqa: E402
from found_threads import THREADS, Thread  # noqa: E402
from session_page import PAGE, said, successors  # noqa: E402

INSTRUCTIONS = Path(__file__).with_name("READER.md")
MODEL_RUNS = Path(__file__).resolve().parents[1] / "model-runs" / "model-runs"
TRACKER = Path(__file__).resolve().parents[1] / "tracker" / "tracker.py"
MODEL, EFFORT = "claude-sonnet-5-6", "low"  # of the five tried in agent/prototypes/what-a-handoff-has-to-carry/ANSWER.md, in the agent repo
TIMEOUT_S = 300
REPLY = 1200  # characters of what the agent wrote before each message
OPENING = 260  # characters of a ticket's brief
RETIRED_DAYS = 40  # how long a ticket that left its tracker is still listed
WORK = Path.home() / "work"  # where the projects of the user's employer are
PICKED_UP = "Continue from "  # what the line a pickup starts on opens with, which no user worded
QUOTED = re.compile(r'"[^"\n]+"|“[^”]+”|^>.*', re.M)
NAMED = re.compile(r"(?<![\w.~/-])(?:~|/)[\w.@+/-]+")  # an absolute path in a tool call's input


@dataclass(frozen=True)
class Handoff:
    repo: Path  # the agent repo that holds it
    name: str  # its path in the agent repo
    text: str


@dataclass(frozen=True)
class Found:
    """What the model made of a session."""

    session: str
    handoff: Handoff
    threads: list[dict]  # as READER.md lists their fields
    employers_work: bool
    projects: dict[str, Path]  # each agent repo it was shown, by the name it was shown under
    typed: list[tuple[datetime, str]]  # what the user typed
    cost: float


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
    return told(kept, session)


def shown_again(directory: Path) -> None:
    from pickup import render

    for there in successors(directory).values():
        if (there / PAGE).exists():  # one with no page yet gets it as its first turn ends
            render(there)


# ---- what the model is given -----------------------------------------------------


def read_session_of(session: str, handoff: Handoff, at: float) -> Found:
    """What the model finds in the session as it stood at the time `at`, the trackers read as they stood then too."""
    transcript = next((t for home in homes() if (t := transcript_of(home, session))), None)
    if transcript is None:
        raise RuntimeError(f"no transcript of {session} on this host")
    entries = [e for e in read_transcript(transcript) if "timestamp" not in e or datetime.fromisoformat(e["timestamp"]).timestamp() <= at]
    typed = typed_in(entries)
    projects = named_apart([handoff.repo, *touched(entries)])
    given = "\n\n".join([*(tracker_text(name, repo, int(at)) for name, repo in projects.items()), f"<handoff>\n{handoff.text.strip()}\n</handoff>",
                         "<messages>\n" + "\n\n".join(talk(typed, replies(entries))) + "\n</messages>"])
    answer, cost = ask(given, list(projects))
    return Found(session, handoff, answer["threads"], answer["employers_work"], projects, typed, cost)


def handoff_at(repo: Path, commit: str, name: str) -> Handoff:
    return Handoff(repo, name, git(repo, "show", f"{commit}:{name}"))


def typed_in(entries: list[dict]) -> list[tuple[datetime, str]]:
    """What the user typed, short of the base harness's own commands and the line that picked a handoff up."""
    return [(at, text) for at, text in said(entries) if not OWN.match(text) and not text.startswith(PICKED_UP)]


def replies(entries: list[dict]) -> list[tuple[datetime, str]]:
    return [(datetime.fromisoformat(e["timestamp"]), b["text"].strip()) for e in entries
            if e.get("type") == "assistant" and not e.get("isSidechain") and "timestamp" in e
            for b in e["message"].get("content") or [] if isinstance(b, dict) and b.get("type") == "text" and b["text"].strip()]


def talk(typed: list[tuple[datetime, str]], replied: list[tuple[datetime, str]]) -> Iterator[str]:
    """The user's messages, each after the last thing the agent wrote before it, and the last thing it wrote at all."""
    lines = sorted([(at, "USER", text) for at, text in typed] + [(at, "AGENT", text) for at, text in replied], key=lambda line: line[0])
    for (at, who, text), (_, then, _) in zip(lines, [*lines[1:], (None, "USER", "")]):
        if who == "USER" or then == "USER":
            cut = who == "AGENT" and len(text) > REPLY
            yield f"[{at:%Y-%m-%dT%H:%M}] {who}: {text[:REPLY] + ' […]' if cut else text}"


def touched(entries: list[dict]) -> list[Path]:
    """The agent repo of each project the session worked in or named a path of in a tool call, in the order it came to them."""
    named = dict.fromkeys(path for e in entries for path in paths_in(e))
    tops = dict.fromkeys(top for path in named if (top := project_top(Path(path).expanduser())))
    return list(dict.fromkeys(tickets.parent for top in tops if (tickets := tickets_at(top))))


def paths_in(entry: dict) -> Iterator[str]:
    if isinstance(entry.get("cwd"), str) and entry["cwd"]:
        yield entry["cwd"]
    content = entry.get("message", {}).get("content") if entry.get("type") == "assistant" else None
    for block in content if isinstance(content, list) else ():
        if block.get("type") == "tool_use":
            given = block.get("input") or {}
            for key in ("file_path", "path", "command"):
                yield from NAMED.findall(str(given.get(key) or ""))


def project_top(path: Path) -> Path | None:
    """The nearest directory at or above `path` that is a checkout or holds a tracker."""
    # by os's own calls, which answer False for a path too long to be one
    return next((d for d in (path, *path.parents) if os.path.exists(d / ".git") or os.path.isdir(d / TICKETS)), None)


def named_apart(repos: Iterable[Path]) -> dict[str, Path]:
    names: dict[str, Path] = {}
    for repo in dict.fromkeys(r.resolve() for r in repos):
        name = repo.parent.name.lstrip(".")
        names[str(repo.parent) if name in names else name] = repo
    return names


def tracker_text(name: str, repo: Path, at: int) -> str:
    commit = git(repo, "rev-list", "-1", f"--before={at}", "HEAD").strip()
    if not commit:
        return f'<tracker name="{name}">\n</tracker>'
    held = [f for f in git(repo, "ls-tree", "-r", "--name-only", commit, "--", "tickets", "decisions", "research").splitlines()
            if f.endswith(".md") and f.count("/") <= 2]
    texts = dict(zip(held, blobs(repo, [f"{commit}:{f}" for f in held]), strict=True))
    gone = git(repo, "log", commit, f"--since={at - RETIRED_DAYS * 86400}", "--diff-filter=D", "--name-only", "--no-renames", "--format=", "--", "tickets")
    left = sorted({Path(f).stem for f in gone.splitlines() if f.endswith(".md") and f not in texts})
    return "\n".join([
        f'<tracker name="{name}">', "## Tickets", *(ticket_line(f, text) for f, text in texts.items() if f.startswith("tickets/")),
        "## Tickets finished or dropped before", ", ".join(left),
        "## ADRs and research", *(f"- {f}: {heading(text)}" for f, text in texts.items() if not f.startswith("tickets/")), "</tracker>"])


def ticket_line(file: str, text: str) -> str:
    status = (re.search(r"^status:\s*(\S+)", text, re.M) or [0, "?"])[1]
    brief = re.search(r"^## (?:Brief|What|Problem)\b.*?\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    opening = " ".join((brief[1] if brief else re.sub(r"\A---.*?^---", "", text, flags=re.S | re.M)).split())
    slug, title = Path(file).stem, heading(text)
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
        input=given, capture_output=True, text=True)
    if done.returncode:
        raise RuntimeError(f"{MODEL} exited {done.returncode}: {(done.stderr.strip() or done.stdout.strip())[-500:]}")
    result = json.loads(done.stdout)
    if not (answer := result.get("structured_output")):
        raise RuntimeError(f"{MODEL} gave no answer in the shape asked for: {str(result.get('result'))[:300]}")
    return answer, result.get("total_cost_usd") or 0


def schema(projects: list[str]) -> dict:
    text = {"type": "string"}
    thread = {"thread": text, "words": text, "why": text, "nearest": {"type": ["string", "null"]}, "why_not": text,
              "tracker": {"type": "string", "enum": projects}, "title": text, "priority": {"type": "integer", "minimum": 1, "maximum": 5},
              "why_priority": text, "size": {"type": "string", "enum": ["XS", "S", "M", "L"]}}
    return {"type": "object", "required": ["employers_work", "threads"], "properties": {
        "employers_work": {"type": "boolean"},
        "threads": {"type": "array", "items": {"type": "object", "required": list(thread), "properties": thread}}}}


# ---- what becomes of a thread ----------------------------------------------------


def filed(thread: dict, found: Found) -> Thread:
    """The thread with the ticket made for it, or with why it got none."""
    title, words = line(thread["title"]), line(thread["words"])
    repo = found.projects[thread["tracker"]]
    if not theirs(words, found):
        return Thread(title, words, note="the user typed no such words, nor does the handoff quote them")
    if found.employers_work and not repo.is_relative_to(WORK):
        return Thread(title, words, note="the session is about your employer's work, which goes into no other tracker")
    try:
        path = new_ticket(repo.parent, thread, slug_of(title), brief(thread, found))
    except (RuntimeError, OSError) as e:
        return Thread(title, words, note=str(e))
    return Thread(title, words, path, f"priority {thread['priority']}: {line(thread['why_priority'])}")


def theirs(words: str, found: Found) -> bool:
    """Whether the user typed the words, or the handoff has them in quotes."""
    return bool(said := squeezed(words)) and any(said in squeezed(text) for text in (*(text for _, text in found.typed), *QUOTED.findall(found.handoff.text)))


def brief(thread: dict, found: Found) -> str:
    words = line(thread["words"])
    on = next((f"{at.astimezone():%Y-%m-%d}, " for at, text in found.typed if squeezed(words) in squeezed(text)), "")
    near = f"\nThe nearest ticket then was `{thread['nearest']}`: {line(thread['why_not'])}" if thread["nearest"] else ""
    return (f"{line(thread['thread'])}\n"
            f"The user, {on}session {found.session[:8]}: \"{words}\"\n"
            f"Priority {thread['priority']}: {line(thread['why_priority'])}\n\n"
            f"The thread reader filed it, without asking the user, as the handoff `{Path(found.handoff.name).stem}` was picked up: {line(thread['why'])}{near}\n")


def new_ticket(project: Path, thread: dict, slug: str, text: str) -> str:
    done = subprocess.run([str(TRACKER), "new", slug, "--status", "open", "--priority", str(thread["priority"]), "--size", thread["size"],
                           "--title", line(thread["title"]), "--brief", "-"], cwd=project, input=text, capture_output=True, text=True)
    if done.returncode:
        raise RuntimeError(f"`tracker new {slug}` in {project}: {(done.stderr.strip() or done.stdout.strip())[-300:]}")
    return done.stdout.strip().splitlines()[-1]


def slug_of(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", re.sub(r"['’`]", "", title.lower())).strip("-")


def line(text: str) -> str:
    return " ".join(text.split())


def squeezed(text: str) -> str:
    return re.sub(r"\W+", " ", text).strip().lower()


def told(kept: list[Thread], session: str) -> str:
    """What the session that picked the handoff up reads of it."""
    if not kept:
        return f"Session {session[:8]} left no thread of the user's without a home."
    tickets, without = [t for t in kept if t.ticket], [t for t in kept if not t.ticket]
    parts = []
    if tickets:
        parts.append("\n".join([f"Filed, each a thread the user raised in session {session[:8]} that had no home:", "", *(f"- {Path(t.ticket).stem}, in {Path(t.ticket).parents[2]}" for t in tickets), "",
                                "Read each ticket. Where you know that its thread is finished or has a home, take it out, in the project it is in, with "
                                "`tracker drop <slug> --message \"drop <slug>: <why>\"`: this session's page shows the user that reason. "
                                "Correct a title, brief or priority that is wrong in the file."]))
    if without:
        parts.append("\n".join(["Named, and not filed:", "", *(f"- {t.title}: \"{t.words}\" ({t.note})" for t in without), "",
                                "Give each its home (`/mx:tracker`), unless the reason stands."]))
    return "\n\n".join(parts)


if __name__ == "__main__":
    main()
