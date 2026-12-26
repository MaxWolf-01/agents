"""What a front end shows of a Claude Code session, and the command lines it starts and resumes one with
(`front_end.py`)."""

import json
import os
import re
import shlex
import shutil
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import claude_sessions
from base_harness import Copied, Indexed, Reply, SessionState, flags
from looks import globbed, looked
from transcripts import loaded

HOLDS = ("async_launched", "resumedAgentId", "derived-from", "api-request", "installed_plugins.json")
NAME = "Claude Code"
COPIED = Copied(".claude*", ("projects", "session-pages"), "sessions/*.json")
HOME_VARIABLES = ("CLAUDE_CONFIG_DIR",)
OFFERED = ("fable", "opus", "sonnet", "haiku")
EFFORTS = ("low", "medium", "high", "xhigh", "max")
MODES = ("manual", "acceptEdits", "auto", "plan", "dontAsk", "bypassPermissions")
"""As Claude Code 2.1.309's --help lists them; a model may be any other name it takes too."""
PICK_FLAGS = {"model": "--model", "effort": "--effort", "mode": "--permission-mode"}
MODEL_NAME = re.compile(r"[A-Za-z0-9._\[\]-]+")
ACCOUNTS = True
NAMES_ITS_SESSIONS = False
MOVES = True
CLEAR_CARRIES = True
RELOAD = "/reload-plugins"

# ---- where it keeps them ------------------------------------------------------


def homes_in(root: Path) -> list[Path]:
    return sorted(globbed(root, ".claude*/"))


def label(home: Path) -> str:
    """`.claude` is claude, `.claude-work` work."""
    return home.name.removeprefix(".claude-").lstrip(".")


def home_of(transcript: Path) -> Path:
    return transcript.parents[2]


found: dict[Path, tuple[tuple, dict[str, list[Path]]]] = {}
"""Each home's transcripts by session, with what its project directories held when they were looked for: each one and
when it last changed, which a transcript written or deleted changes."""


def has_run(home: Path) -> bool:
    """Whether a session ever ran under it; a lock directory beside ~/.claude.json is spelled as a profile is."""
    return (home / "projects").is_dir()


def transcripts(home: Path) -> dict[str, list[Path]]:
    projects = home / "projects"
    looked(projects, "*/")
    try:
        held = tuple(sorted((d.path, d.stat().st_mtime_ns) for d in os.scandir(projects) if d.is_dir()))
    except OSError:
        held = ()
    for path, _ in held:
        looked(path, "*.jsonl")
    if home not in found or found[home][0] != held:
        by_session: dict[str, list[Path]] = {}
        for path in projects.glob("*/*.jsonl"):
            by_session.setdefault(path.stem, []).append(path)
        found[home] = held, by_session
    return found[home][1]


def written(home: Path, session: str) -> list[Path]:
    return list((home / "projects").glob(f"*/{session}.jsonl"))


def drop_ended(home: Path, runs: Callable[[int, str], bool]) -> None:
    """Claude Code leaves the entry of a process that was killed behind."""
    for path in home.glob(COPIED.registry):
        try:
            entry = json.loads(path.read_text())
            running = runs(int(entry["pid"]), str(entry.get("procStart") or ""))
        except (OSError, ValueError, KeyError, TypeError):
            running = False
        if not running:
            path.unlink(missing_ok=True)


def bring(transcript: Path, home: Path) -> Path:
    """Under the name of the directory its own host kept it in: Claude Code's, which shortens a long path. Its agents'
    transcripts and kept tool results are beside it."""
    local = home / "projects" / transcript.parent.name / transcript.name
    local.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(transcript, local)
    if (beside := transcript.with_suffix("")).is_dir():
        shutil.copytree(beside, local.with_suffix(""), dirs_exist_ok=True)
    return local


def replies(transcript: Path) -> list[Reply]:
    """A reply is written as several lines, the last of them whole. A subagent's are in a file of its own."""
    found: dict[str, Reply] = {}
    for path in (transcript, *sorted(transcript.with_suffix("").glob("subagents/**/*.jsonl"))):
        with path.open(errors="replace") as text:
            for line in loaded(line for line in text if '"usage"' in line):
                if line.get("type") == "assistant" and any((reply := reply_in(line))[3:8]):
                    found[reply.id] = reply
    return list(found.values())


def reply_in(line: dict) -> Reply:
    message, usage = line["message"], line["message"].get("usage") or {}
    count = lambda name: usage.get(name) or 0
    hour = (usage.get("cache_creation") or {}).get("ephemeral_1h_input_tokens") or 0
    return Reply(message.get("id") or line["uuid"], datetime.fromisoformat(line["timestamp"]).timestamp(), message.get("model") or "",
                 count("input_tokens"), count("cache_read_input_tokens"), count("cache_creation_input_tokens") - hour, hour,
                 count("output_tokens"), usage.get("speed") == "fast")


# ---- its command lines --------------------------------------------------------


def under(home: Path) -> str:
    """The account a command runs on, its variable unset for ~/.claude, since the shell may hold another account's."""
    if home.resolve() == (Path.home() / ".claude").resolve():
        return "env -u CLAUDE_CONFIG_DIR claude"
    return f"CLAUDE_CONFIG_DIR={shlex.quote(str(home))} claude"


def started(session: str, home: Path, picked: dict[str, str], prompt: str) -> str:
    """Its first prompt is typed once it is idle."""
    return f"{under(home)} {shlex.join(['--session-id', session, *flags(PICK_FLAGS, picked)])}"


def resumed(session: str, home: Path, picked: dict[str, str]) -> str:
    return f"{under(home)} {shlex.join(['--resume', session, *flags(PICK_FLAGS, picked)])}"


def forked(session: str, source: str, home: Path, picked: dict[str, str]) -> str:
    return f"{under(home)} {shlex.join(['--session-id', session, '--resume', source, '--fork-session', *flags(PICK_FLAGS, picked)])}"


def resume_in_a_shell(session: str, home: Path) -> str:
    account = "" if home == Path.home() / ".claude" else f"CLAUDE_CONFIG_DIR={shlex.quote(str(home))} "
    return account + claude_sessions.resume(session)


def unreleased(session: str, home: Path, released: str) -> str:
    """Looked for in every project directory, since the session may have run in several and have no transcript yet."""
    return f'test -z "$(find {shlex.quote(str(home))}/projects -maxdepth 2 -name {shlex.quote(session + released)})"'


# ---- its mx plugin ---------------------------------------------------------------


PLUGIN = "mx@MaxWolf-01"


def plugin_installed(home: Path) -> str | None:
    """As Claude Code records it, in a file it may be writing now."""
    looked(path := home / "plugins" / "installed_plugins.json")
    try:
        return str(json.loads(path.read_text())["plugins"][PLUGIN][0]["version"])
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        return None


def plugin_loaded(home: Path, session: str) -> str | None:
    """As mx's own hook records it (`hooks/plugin_updates.py`) in the plugin's data directory, which Claude Code names
    after the plugin's id, every character but a letter, digit, `_` or `-` a `-`."""
    looked(path := home / "plugins" / "data" / re.sub(r"[^A-Za-z0-9_-]", "-", PLUGIN) / "sessions" / session)
    try:
        return path.read_text().strip() or None
    except (OSError, ValueError):
        return None


# ---- its transcript, read on as it grows --------------------------------------

TITLE_LINE = re.compile(rb'\{"type":"(?:ai|custom)-title"')
USER_LINE = re.compile(rb'"type":"user"')
LAUNCH_LINE = re.compile(rb'"run_in_background":\s*true')
AGENT_LINE = re.compile(rb'"(?:status":"async_launched|resumedAgentId)"')
NOTIFIED_LINE = re.compile(rb'<tool-use-id>')
NOTIFIED = re.compile(r"<(?:tool-use|task)-id>(\S+?)</(?:tool-use|task)-id>")
TURN_START = re.compile(rb'\{"type":"api-request",')
TURN_END_LINE = re.compile(rb'"subtype":"turn_duration"')
HANDOFF_WRITE = re.compile(rb'"file_path":\s*"([^"]*/handoffs/[^"/]+\.md)"')
REFUSED_LINE = re.compile(rb'"content":"Unknown command: /')
DERIVED_LINE = re.compile(rb'\{"type":"derived-from"')
REFUSED = re.compile(r"Unknown command: (/\S+?)\.?(?:\s|$)")
REFUSALS_KEPT = 5


def lines_with(whole: bytes, mark: re.Pattern, opens: bool = False) -> list[tuple[int, bytes]]:
    """Each line of these JSONL lines that is an object holding `mark`, or with `opens` starts with it, as (where it
    starts, the line), in order. The mark alone is searched for and each find widened to its line: a pattern of the
    whole line (`^\\{.*mark.*$`) walks every line of a transcript a character at a time, 8 times slower."""
    found, last = [], -1
    for m in mark.finditer(whole):
        start = whole.rfind(b"\n", 0, m.start()) + 1
        if start == last or (m.start() != start if opens else not whole.startswith(b"{", start)):
            continue
        end = whole.find(b"\n", m.end())
        found.append((start, whole[start:len(whole) if end == -1 else end]))
        last = start
    return found


@dataclass(frozen=True)
class Read:
    """What was read of a transcript, and up to where."""

    size: int = 0
    mtime: float = 0
    upto: int = 0
    custom: str = ""
    ai: str = ""
    agents: dict[str, str] = field(default_factory=dict)  # every agent the session launched, its description by its id
    found: SessionState = SessionState()


transcripts_read: dict[Path, Read] = {}


def reading(path: Path) -> SessionState | None:
    """A transcript only grows, so what was read of it is kept, and a read takes only what was added since."""
    looked(path)
    try:
        st = path.stat()
    except OSError:
        transcripts_read.pop(path, None)
        return None
    held = transcripts_read.get(path, Read())
    if (st.st_size, st.st_mtime) == (held.size, held.mtime):
        return held.found
    if st.st_size < held.upto:  # rewritten, not grown
        held = Read()
    with path.open("rb") as f:
        f.seek(held.upto)
        added = f.read(st.st_size - held.upto)
    whole = added[:added.rfind(b"\n") + 1]  # a line still being written is read again once it is whole
    custom, ai, was = held.custom, held.ai, held.found
    for _, raw in lines_with(whole, TITLE_LINE, opens=True):
        try:
            line = json.loads(raw)
        except ValueError:
            continue
        if line["type"] == "custom-title":
            custom = line.get("customTitle") or custom
        else:
            ai = line.get("aiTitle") or ai
    # a tool's result is most of a transcript's user lines, and the largest: never parsed
    prompts = [at for _, raw in lines_with(whole, USER_LINE) if b'"toolUseResult"' not in raw and (at := prompted_at(raw))]
    background, agents, notified = still_running(whole, was.background, held.agents)
    named = [m[1].decode(errors="replace") for m in HANDOFF_WRITE.finditer(whole)]
    found = SessionState(title=custom or ai, prompted=max([was.prompted or 0, *prompts]) or None, ended=turn_marks(whole, was.ended),
                    background=background, notified=was.notified | notified, cleared_from=cleared_from(whole) or was.cleared_from,
                    handoffs=tuple(dict.fromkeys([*was.handoffs, *named])), refused=(*was.refused, *refusals(whole))[-REFUSALS_KEPT:])
    transcripts_read[path] = Read(st.st_size, st.st_mtime, held.upto + len(whole), custom, ai, agents, found)
    return found


def refusals(whole: bytes) -> list[dict]:
    """The slash commands Claude Code refused in these lines, each {"command", "says", "at"}: one it knows no command
    or skill by, which it answers in its terminal alone (2.1.346: a `system` line, `Unknown command: /wrp. Did you
    mean /wrap?`), starting no turn and writing no prompt."""
    found = []
    for _, raw in lines_with(whole, REFUSED_LINE):
        try:
            line = json.loads(raw)
        except ValueError:
            continue
        says = line.get("content")
        if line.get("type") == "system" and not line.get("isSidechain") and isinstance(says, str) and (m := REFUSED.match(says)):
            found.append({"command": m[1], "says": says, "at": epoch_of(line.get("timestamp"))})
    return found


def cleared_from(whole: bytes) -> str | None:
    """The session these lines' session was cleared from, where they hold the line Claude Code 2.1.353 writes first
    in a session a /clear started: {"type": "derived-from", "sessions": [{"id", "via": "clear"}]}."""
    for _, raw in lines_with(whole, DERIVED_LINE, opens=True):
        try:
            sessions = json.loads(raw).get("sessions") or []
        except ValueError:
            continue
        for s in sessions:
            if isinstance(s, dict) and s.get("via") == "clear" and s.get("id"):
                return str(s["id"])
    return None


def still_running(whole: bytes, before: dict[str, dict], agents: dict[str, str]) -> tuple[dict[str, dict], dict[str, str], frozenset]:
    """The commands and agents a session left running in the background and no task notification has said the end of
    yet, a command by the id of the tool call that started it, an agent by its own: {"what" (the description the
    agent gave it), "command" (`agent` for an agent), "at"}; every agent the session launched, its description by
    its id; and every id a notice in these lines names, which may be a run the session it was cleared from started.
    An agent runs in the background where its call's result says it was launched so (`async_launched`), and again
    from a SendMessage whose result says it resumed it (`resumedAgentId`). Claude Code notifies the session of
    each one's end, naming the call that launched it and an agent's id; either appears in a later line only there."""
    running, agents = dict(before), dict(agents)
    events: list[tuple[int, str, dict | None]] = []  # (where in the lines, the id, what started there or None for an end)
    for start, raw in lines_with(whole, LAUNCH_LINE):
        try:
            line = json.loads(raw)
        except ValueError:
            continue
        if line.get("type") != "assistant":
            continue
        for call in (line.get("message") or {}).get("content") or []:
            if not isinstance(call, dict):
                continue
            given = call.get("input") or {}
            if call.get("type") == "tool_use" and call.get("name") == "Bash" and given.get("run_in_background") is True:
                command = str(given.get("command") or "")
                events.append((start, str(call.get("id")), {"what": str(given.get("description") or command.split("\n")[0]),
                                                               "command": command, "at": epoch_of(line.get("timestamp"))}))
    for start, raw in lines_with(whole, AGENT_LINE):
        try:
            line = json.loads(raw)
        except ValueError:
            continue
        result = line.get("toolUseResult")
        if line.get("type") != "user" or not isinstance(result, dict):
            continue
        if result.get("status") == "async_launched" and result.get("agentId"):
            agent = str(result["agentId"])
            agents[agent] = str(result.get("description") or "an agent")
        elif result.get("resumedAgentId"):
            agent = str(result["resumedAgentId"])
        else:  # a command's output can quote either
            continue
        events.append((start, agent, {"what": agents.get(agent, "an agent"), "command": "agent", "at": epoch_of(line.get("timestamp"))}))
    for start, raw in lines_with(whole, NOTIFIED_LINE):
        try:
            line = json.loads(raw)
        except ValueError:
            continue
        said = (line.get("attachment") or {}).get("prompt") if line.get("type") == "attachment" else (line.get("message") or {}).get("content")
        if line.get("type") in ("user", "attachment") and isinstance(said, str):
            for notice in said.split("<task-notification>")[1:]:
                events += [(start, ended, None) for ended in NOTIFIED.findall(notice.split("</task-notification>")[0])]
    for _, key, started in sorted(events, key=lambda e: e[0]):  # an agent resumed after its end runs again
        if started:
            running[key] = started
        else:
            running.pop(key, None)
    return running, agents, frozenset(key for _, key, started in events if not started)


def turn_marks(whole: bytes, before: float | None) -> float | None:
    """When the session's last turn ended, after these lines, where no turn has started since; `before` where they
    hold neither. Claude Code 2.1.302 writes an `api-request` line at each call to the model from the session's main
    thread, its first right after the prompt that starts a turn, and a `turn_duration` line once the turn ends. An
    agent's calls go to a transcript of its own, and a local command (/reload-plugins) calls no model."""
    started = max((start for start, _ in lines_with(whole, TURN_START, opens=True)), default=-1)
    ended, at = -1, None
    for start, raw in lines_with(whole, TURN_END_LINE):
        if b'"toolUseResult"' in raw:  # a command's output can quote one
            continue
        try:
            line = json.loads(raw)
        except ValueError:
            continue
        if line.get("type") == "system" and line.get("subtype") == "turn_duration" and not line.get("isSidechain"):
            ended, at = start, epoch_of(line.get("timestamp"))
    if ended > started:
        return at
    return None if started >= 0 else before


def epoch_of(iso: object) -> float | None:
    """Seconds since the epoch of an ISO 8601 time as a transcript writes one; None for anything else."""
    try:
        return datetime.fromisoformat(str(iso).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def prompted_at(raw: bytes) -> float | None:
    """When a transcript line is a prompt the user sent the session: a `user` line that is no tool result, nothing a
    hook or a skill put in (`isMeta`), no subagent's, no compaction's summary, and no task notification or SDK
    caller's, which Claude Code 2.1.29x tells apart by the line's `origin` and `promptSource`. An earlier Claude Code
    writes neither, and its task notifications and command output are told apart by how they start. A
    /reload-plugins, which a front end types itself and which reaches no model, Claude Code 2.1.311 still writes as neither,
    and it is none."""
    try:
        line = json.loads(raw)
    except ValueError:
        return None
    content = (line.get("message") or {}).get("content")
    if line.get("type") != "user" or line.get("isMeta") or line.get("isSidechain") or line.get("isCompactSummary"):
        return None
    if isinstance(content, list):
        if any(isinstance(p, dict) and p.get("type") == "tool_result" for p in content):
            return None
        content = "".join(str(p.get("text") or "") for p in content if isinstance(p, dict))
    if not isinstance(content, str):
        return None
    if "origin" in line or "promptSource" in line:
        if (line.get("origin") or {}).get("kind") != "human":
            return None
    elif content.lstrip().startswith(("<task-notification", "<local-command", f"<command-name>{RELOAD}</command-name>")):
        return None
    try:
        return datetime.fromisoformat(line["timestamp"]).timestamp()
    except (KeyError, TypeError, ValueError):
        return None


def turns_ended(lines: bytes) -> int:
    """The turns of the session's main thread that ended in these lines."""
    return sum(1 for _, raw in lines_with(lines, TURN_END_LINE) if b'"toolUseResult"' not in raw and b'"isSidechain":true' not in raw)


def beside(path: Path) -> str:
    return ""


def started_in(transcript: Path) -> tuple[str, bool]:
    """The directory a transcript records its session running in, and whether a person started it: from its first line
    that says."""
    try:
        with transcript.open(errors="replace") as lines:
            for line in lines:
                if '"cwd"' in line:
                    try:
                        said = json.loads(line)
                    except ValueError:
                        continue
                    if said.get("cwd"):
                        return str(said["cwd"]), by_a_person(said)
    except OSError:
        pass
    return "", False


def by_a_person(line: dict) -> bool:
    """A dispatched worker's and an SDK's are Claude Code's `sdk` entrypoints."""
    return not str(line.get("entrypoint") or "").startswith("sdk")


RAN_WITH = re.compile(rb'"(?:model|effort|permissionMode)"')


def ran_with(transcript: Path) -> dict[str, str]:
    """The model, effort and permission mode a session last ran with, as its transcript records them, by the names
    PICK_FLAGS gives them: its main thread's last reply's model and effort (an assistant line's `message.model`
    and `effort`), and the permission mode of the user's last prompt (a user line's `permissionMode`), as Claude Code
    2.1.309 writes them. One recorded nowhere, or as nothing Claude Code takes as a flag (a `<synthetic>` reply's
    model, the `default` permission mode), is left out. A reply's model names no context window, so a model whose
    last request asked for the 1M one (an `api-request` line's `context-1m` beta) gets Claude Code's `[1m]`."""
    found: dict[str, str] = {}
    betas: list | None = None  # the last request's for the model found
    for line in reversed(transcript.read_bytes().splitlines()):
        if len(found) == 3 and betas is not None:
            break
        if not RAN_WITH.search(line):
            continue
        try:
            said = json.loads(line)
        except ValueError:
            continue
        if not isinstance(said, dict) or said.get("isSidechain"):
            continue
        message = said.get("message") if isinstance(said.get("message"), dict) else {}
        params = said.get("params") if isinstance(said.get("params"), dict) else {}
        if said.get("type") == "api-request" and betas is None and "model" in found and params.get("model") == found["model"]:
            betas = params.get("betas") if isinstance(params.get("betas"), list) else []
        elif said.get("type") == "assistant":
            if "model" not in found and MODEL_NAME.fullmatch(str(message.get("model") or "")):
                found["model"] = str(message["model"])
            if "effort" not in found and said.get("effort") in EFFORTS:
                found["effort"] = said["effort"]
        elif said.get("type") == "user" and "mode" not in found and "permissionMode" in said:
            found["mode"] = said["permissionMode"]
    if "model" in found and any(str(b).startswith("context-1m") for b in betas or []):
        found["model"] += "[1m]"
    return {k: v for k, v in found.items() if k != "mode" or v in MODES}


def branch_of(transcript: Path) -> str:
    """The git branch a transcript last records its session on, "" where it records none."""
    for line in reversed(transcript.read_bytes().splitlines()):
        if b'"gitBranch"' in line:
            try:
                return str(json.loads(line).get("gitBranch") or "")
            except (ValueError, AttributeError):
                continue
    return ""


TITLE_MARKS = ((b'\n{"type":"custom-title"', "customTitle"), (b'\n{"type":"ai-title"', "aiTitle"))


def indexed(path: Path, st: os.stat_result, held: Indexed) -> Indexed:
    """Its titles are its last lines of each kind (`reading`), its directory and who started it those of its first line
    that names them (`started_in`)."""
    if st.st_size < held.read:  # rewritten, not grown
        held = Indexed()
    elif held.cwd is not None and not held.person:  # listed nowhere, so never read on
        return held._replace(size=st.st_size, mtime_ns=st.st_mtime_ns)
    cwd, person = held.cwd, held.person
    try:
        with path.open("rb") as f:
            f.seek(held.read)
            added = f.read(st.st_size - held.read)
    except OSError:
        return held
    whole = b"\n" + added[:added.rfind(b"\n") + 1]  # a line still being written is read once it is whole
    titles = [held.given, held.made]
    for i, (mark, key) in enumerate(TITLE_MARKS):
        if (at := whole.rfind(mark)) != -1:
            titles[i] = json_line(whole, at + 1).get(key) or titles[i]
    at = 0
    while cwd is None and (at := whole.find(b'"cwd"', at + 1)) != -1:
        said = json_line(whole, whole.rfind(b"\n", 0, at) + 1)
        if said.get("cwd"):
            cwd, person = str(said["cwd"]), by_a_person(said)
    return Indexed(st.st_size, st.st_mtime_ns, held.read + len(whole) - 1, *titles, cwd, person)


def json_line(text: bytes, start: int) -> dict:
    """The JSON object on the line of `text` that starts at `start`, {} where it is none."""
    try:
        said = json.loads(text[start:text.find(b"\n", start)])
    except ValueError:
        return {}
    return said if isinstance(said, dict) else {}
