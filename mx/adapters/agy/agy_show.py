"""What a front end shows of an Antigravity session, and the command lines it starts and resumes one with
(`front_end.py`)."""

import json
import os
import shlex
from datetime import datetime
from functools import cache
from pathlib import Path

import agy
import agy_sessions
from agy_sessions import EFFORTS, PICK_FLAGS, effort_in
from agy_transcript import agy_time, transcript_of, usage
from base_harness import Copied, Indexed, Reply, SessionState, flags, loaded_json
from looks import globbed, looked, stamp
from transcripts import loaded

NAME = "Antigravity"
COPIED = Copied(".gemini/antigravity-cli/brain", (f".gemini/antigravity-cli/brain/*/{agy.LOG}", ".local/state/mx/agy-sessions/*.json"))
HOME_VARIABLES = ()
TO_HIGH = ("low", "medium", "high")
OFFERED = {
    "gemini-4-neon": EFFORTS,
    "gemini-4-carbon": TO_HIGH,
    "claude-opus-5-5": TO_HIGH,
    "claude-sonnet-5-5": TO_HIGH,
}
"""As agy 1.6.2's `agy models` lists them, which names every model an account has, once per effort it takes."""
MODES = ("accept-edits", "auto", "plan")
"""As agy 1.6.2's --help lists them."""
ACCOUNTS = False
NAMES_ITS_SESSIONS = True
MOVES = False
CLEAR_CARRIES = False
QUEUES = True
RELOAD = ""


def owns_transcript(path: Path) -> bool:
    return path.name == agy.LOG.name


def is_home(home: Path) -> bool:
    return home in (own := agy.home(), resolved(own))


@cache
def resolved(home: Path) -> Path:
    return home.resolve()


def homes_in(root: Path) -> list[Path]:
    return []


def label(home: Path) -> str:
    return "agy"


def home_of(transcript: Path) -> Path:
    return agy.home()


listed: dict[Path, tuple[tuple, dict[str, list[Path]]]] = {}
"""The transcripts of a home by session, with those that were there and the subagents left out when they were looked for."""


def has_run(home: Path) -> bool:
    return bool(transcripts(home))


def transcripts(home: Path) -> dict[str, list[Path]]:
    there = tuple(path for path in (d / agy.LOG for d in globbed(agy.agy_directory() / "brain", "*/")) if stamp(path))
    subagents = {session for session, parent in kept("parent_conversation_id").items() if parent}
    if home not in listed or listed[home][0] != (there, subagents):
        listed[home] = (there, subagents), {s: [p] for p in there if (s := agy.conversation_of(p)) not in subagents}
    return listed[home][1]


def written(home: Path, session: str) -> list[Path]:
    return [path] if (path := transcript_of(home, session)) else []


def replies(transcript: Path) -> list[Reply]:
    """agy says nothing of what it wrote to a cache."""
    sessions, parents = [agy.conversation_of(transcript)], kept("parent_conversation_id")
    for session in sessions:  # which grows by each one's subagents
        sessions += [child for child, parent in parents.items() if parent == session]
    found = []
    for session in sessions:
        path = transcript_of(agy.home(), session)
        for line in loaded(path.read_text(errors="replace").split("\n")) if path else ():
            if used := usage(line):
                model, count = line.get("model") or "", lambda name, used=used: used.get(name) or 0
                found.append(Reply(f"{session}/{line['step_index']}", datetime.fromisoformat(agy_time(line, line["created_at"])).timestamp(),
                                   model.removesuffix(f"-{agy_sessions.effort_in(model)}"), count("input_tokens"),
                                   count("cache_read_input_tokens"), 0, 0, count("output_tokens")))
    return found


rows: dict[str, tuple[tuple, dict[str, str]]] = {}
"""Each column `kept` read of agy's database, with the stamps of its files then."""


def kept(column: str) -> dict[str, str]:
    """Each conversation's `column`, as last read where the database cannot be read now. A write goes to the file beside
    the database first (`-wal`)."""
    database = agy.agy_directory() / "conversation_summaries.db"
    at = stamp(database), stamp(f"{database}-wal")
    if column not in rows or rows[column][0] != at:
        if (read := agy_sessions.summaries_read(column) if at[0] else []) is None:
            return rows.get(column, (at, {}))[1]
        rows[column] = at, dict(read)
    return rows[column][1]


prompts: dict[Path, tuple[int, float | None]] = {}
"""How far each transcript was read, to a whole line, and its last prompt by then."""


def reading(path: Path) -> SessionState | None:
    looked(path)
    try:
        size = path.stat().st_size
    except OSError:
        prompts.pop(path, None)
        return None
    upto, prompted = prompts.get(path, (0, None))
    if size < upto:  # rewritten, not grown
        upto, prompted = 0, None
    with path.open("rb") as f:
        f.seek(upto)
        added = f.read(size - upto)
    whole = added[:added.rfind(b"\n") + 1]
    for line in loaded(raw for raw in whole.splitlines() if b"USER_INPUT" in raw):
        if line.get("type") == "USER_INPUT":
            prompted = datetime.fromisoformat(line["created_at"]).timestamp()
    prompts[path] = upto + len(whole), prompted
    return SessionState(title=kept("title").get(agy.conversation_of(path)) or "", prompted=prompted)


def indexed(path: Path, st: os.stat_result, held: Indexed) -> Indexed:
    cwd, person = started_in(path)
    return Indexed(st.st_size, st.st_mtime_ns, st.st_size, None, kept("title").get(agy.conversation_of(path)), cwd or None, person, beside(path))


def beside(path: Path) -> str:
    return json.dumps([kept("title").get(agy.conversation_of(path)), *started_in(path)])


def started_in(transcript: Path) -> tuple[str, bool]:
    looked(known := agy.about(agy.home(), agy.conversation_of(transcript)))
    said = loaded_json(known)
    return said.get("cwd", ""), bool(said.get("interactive"))


def ran_with(transcript: Path) -> dict[str, str]:
    return agy_sessions.ran_on(agy.conversation_of(transcript))


def branch_of(transcript: Path) -> str:
    return ""


def turns_ended(lines: bytes) -> int:
    return 0


def bring(transcript: Path, home: Path) -> Path:
    raise NotImplementedError("an Antigravity session is not moved (MOVES)")


def started(session: str, home: Path, picked: dict[str, str], prompt: str) -> str:
    """agy gives the conversation an id of its own, at its first prompt."""
    return shlex.join(["agy", *flags(PICK_FLAGS, at_effort(picked)), "--prompt-interactive", prompt])


def at_effort(picked: dict[str, str]) -> dict[str, str]:
    """agy 1.6.2 refuses an effort beside a model whose name says one, so the name says the one picked."""
    model, effort = picked.get("model", ""), picked.get("effort", "")
    if not (named := effort_in(model)):
        return picked
    at = model.lower().rindex(named)
    said = (effort.capitalize() if model[at].isupper() else effort) or model[at:at + len(named)]
    return picked | {"model": model[:at] + said + model[at + len(named):], "effort": ""}


def resumed(session: str, home: Path, picked: dict[str, str]) -> str:
    return agy_sessions.resume(session, picked)


def forked(session: str, source: str, home: Path, picked: dict[str, str]) -> str:
    raise NotImplementedError("an Antigravity session is not forked from a copy, as homes_in finds none in one")


def resume_in_a_shell(session: str, home: Path) -> str:
    return agy_sessions.resume(session)


def unreleased(session: str, home: Path, released: str) -> str:
    return ""


def plugin_installed(home: Path) -> str | None:
    return None


def plugin_loaded(home: Path, session: str) -> str | None:
    return None
