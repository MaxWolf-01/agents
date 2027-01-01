"""Stand-ins for the base harnesses, for the checks of mx's session records.

Each hands mx's hooks what the real one hands them, by its own manifest, as from a process of a table laid out as Linux
lays out /proc: Claude Code 2.1.358, agy 1.6.2 and pi 1.11.0.
`test_record_full_path.py` has the real ones behind the same few calls.
"""

import importlib.util
import json
import os
import re
import shutil
import sys
import time
from collections.abc import Callable
from contextlib import redirect_stdout
from dataclasses import dataclass, field
from datetime import UTC, datetime
from importlib.machinery import SourceFileLoader
from io import StringIO
from itertools import count
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

import base_harness
import operation_hook
import pickup
import record_hook

HERE = Path(__file__).resolve().parent
MX = HERE.parent


def script(name: str) -> ModuleType:
    loader = SourceFileLoader(Path(name).stem.replace("-", "_"), str(HERE / name))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(module)
    return module


status_line, agy_registry = script("status-line"), script("agy/agy_registry.py")

HOOK_HAS = 120
"""Seconds the record's hook has, where the 4 it ships with (record_hook.py, DEADLINE) are not what a check is about: past them it keeps no record."""


@dataclass(frozen=True)
class Said:
    """What became of a prompt: why it was refused, empty where it was not; and what the user and the agent were told."""

    refused: str = ""
    shown: str = ""
    told: str = ""


@dataclass
class Machine:
    """A machine of the check's own, with one user."""

    host: str
    home: Path
    patch: pytest.MonkeyPatch
    contexts: count = field(default_factory=lambda: count(1))
    pids: count = field(default_factory=lambda: count(os.getpid() + 1))

    def __post_init__(self) -> None:
        self.table, self.cwd = self.home.parent / "proc", self.home / "ledger"
        self.table.mkdir(parents=True)
        self.cwd.mkdir(parents=True)

    def sits(self) -> None:
        """What runs from here on runs on this machine."""
        self.patch.setenv("HOME", str(self.home))
        for variable in ("XDG_STATE_HOME", "XDG_CONFIG_HOME", "MACHINES_FILE", "CLAUDE_CONFIG_DIR", "CLAUDE_ACCOUNT"):
            self.patch.delenv(variable, raising=False)
        self.patch.setattr(operation_hook, "PROC", self.table)
        self.patch.setattr(os, "uname", lambda: SimpleNamespace(nodename=self.host))

    def start(self, kind: "type[Harness]", context: str = "", ago: float = 60, prints: bool = False) -> "Harness":
        """The base harness started `ago` seconds ago, on a new context, or resumed on one; in print mode where it `prints`."""
        self.sits()
        return kind(self, next(self.pids), context or f"{next(self.contexts):08d}-{self.host}", ago, prints)

    def pulls(self, other: "Machine", at: float | None = None) -> None:
        """This machine's copy of the other's sessions, as `session-copies` leaves it."""
        copy = self.home / base_harness.COPIES / other.host / "max"
        shutil.rmtree(copy, ignore_errors=True)
        shutil.copytree(other.home, copy, ignore=shutil.ignore_patterns("session-copies"))
        copy.with_name("max.pulled.json").write_text(json.dumps({"at": at or time.time(), "home": "/home/max"}))


class Harness:
    """One process of a base harness."""

    name = ""

    def __init__(self, machine: Machine, pid: int, context: str, ago: float, prints: bool) -> None:
        self.machine, self.pid, self.context, self.prints = machine, pid, context, prints
        self.pane = f"%{pid}"  # empty outside tmux
        self.proc = machine.table / str(pid)
        (self.proc / "fd").mkdir(parents=True)
        ticks = int((time.clock_gettime(time.CLOCK_BOOTTIME) - ago) * os.sysconf("SC_CLK_TCK"))
        self.began = str(ticks + pid % 100)
        self.listed(pid, 1, self.began)
        (self.proc / "cmdline").write_text(f"{self.name}\0" + "-p\0--model\0a-model\0--effort=low\0" * prints)
        self.opens(context)

    def listed(self, pid: int, parent: int, began: str = "0") -> None:
        (self.machine.table / str(pid)).mkdir(exist_ok=True)
        (self.machine.table / str(pid) / "stat").write_text(f"{pid} (x) S {parent} {'0 ' * 17}{began}")

    def calls(self, does: Callable[[], object], given: dict | None = None, **env: str) -> str:
        """What a function of mx's prints, run as by a command of this process's."""
        self.listed(os.getpid(), self.pid)
        with pytest.MonkeyPatch.context() as patch, redirect_stdout(StringIO()) as said:
            for name in {n for a in base_harness.ADAPTERS.values() for n in getattr(a, "SESSION_VARIABLES", ())}:
                patch.delenv(name, raising=False)
            for name, value in ({"TMUX_PANE": self.pane} | self.variables() | env).items():
                patch.setenv(name, value)
            patch.setattr(sys, "stdin", StringIO(json.dumps(given)))
            patch.chdir(self.machine.cwd)
            does()
        return said.getvalue()

    def hook(self, given: dict, deadline: float = HOOK_HAS) -> dict:
        return json.loads(self.calls(lambda: record_hook.main(deadline), given) or "{}")

    def picks_up(self, wrote: str) -> str:
        """What `pickup.py` says it recorded of a handoff the context `wrote` left."""
        said: list[tuple[str, str]] = []
        self.calls(lambda: said.append(pickup.recorded(f"---\nsession: {wrote}\n---\n\n# Next\n")))
        return said[0][0]

    def killed(self) -> None:
        shutil.rmtree(self.proc)

    def titles(self, session: str, page: str) -> None:
        """The session page of a context has this H1."""
        at = self.pages() / "session-pages" / session / "session.md"
        at.parent.mkdir(parents=True, exist_ok=True)
        at.write_text(f"---\nsession: {session}\n---\n\n# {page}\n")

    def reads(self, given: dict) -> dict:
        """What its status line drew, without colours."""
        return {"drawn": re.sub(r"\033\[[\d;]*m", "", self.calls(lambda: status_line.draw(given, lambda cwd: "")))}

    # Each base harness's own.
    def variables(self) -> dict[str, str]: ...
    def pages(self) -> Path: ...
    def opens(self, context: str) -> None: ...
    def say(self, text: str = "go on", deadline: float = HOOK_HAS) -> Said: ...
    def ends_turn(self) -> None: ...
    def clear(self) -> Said: ...
    def fork(self) -> None: ...
    def resume(self, context: str) -> Said: ...
    def compact(self) -> Said: ...
    def uses(self, model: str, effort: str, used: float, tokens: int) -> None: ...
    def named(self, title: str) -> None: ...

    def turn(self, text: str = "go on") -> Said:
        if not (said := self.say(text)).refused:
            self.ends_turn()
        return said


def lines(path: Path, *said: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as log:
        log.writelines(json.dumps(line, separators=(",", ":")) + "\n" for line in said)


class Claude(Harness):
    name = "claude"

    def variables(self) -> dict[str, str]:
        return {"CLAUDE_PID": str(self.pid), "CLAUDE_CODE_SESSION_ID": self.context, "CLAUDE_CODE_SESSION_ATTENDED": "01"[not self.prints]}

    def pages(self) -> Path:
        return self.machine.home / ".claude"

    def transcript(self) -> Path:
        return self.pages() / "projects" / "-srv-ledger" / f"{self.context}.jsonl"

    def opens(self, context: str) -> None:
        self.context = context
        self.registers("idle")

    def registers(self, status: str) -> None:
        entry = self.pages() / "sessions" / f"{self.pid}.json"
        entry.parent.mkdir(parents=True, exist_ok=True)
        entry.write_text(json.dumps({"pid": self.pid, "sessionId": self.context, "status": status, "procStart": self.began, "kind": "interactive", "cwd": str(self.machine.cwd)}))

    def event(self, event: str, matched: str = "", deadline: float = HOOK_HAS, **fields: object) -> Said:
        manifest = json.loads((MX / "hooks" / "hooks.json").read_text())["hooks"][event]
        assert any("record_hook" in h["command"] for group in manifest if re.fullmatch(group.get("matcher") or ".*", matched) for h in group["hooks"])
        given = {"hook_event_name": event, "session_id": self.context, "cwd": str(self.machine.cwd), "transcript_path": str(self.transcript())}
        said = self.hook(given | fields, deadline)
        assert not said.get("reason") or said["decision"] == "block"
        return Said(said.get("reason", ""), said.get("systemMessage", ""), said.get("hookSpecificOutput", {}).get("additionalContext", ""))

    def say(self, text: str = "go on", deadline: float = HOOK_HAS) -> Said:
        said = self.event("UserPromptSubmit", prompt=text, deadline=deadline)
        if not said.refused:
            lines(self.transcript(), {"type": "user", "message": {"role": "user", "content": text}})
            self.registers("busy")
        return said

    def ends_turn(self) -> None:
        self.event("Stop", stop_hook_active=False, model="a-model-5", effort={"level": "low"})
        self.registers("idle")

    def came(self, via: str) -> Said:
        self.opens(f"{next(self.machine.contexts):08d}-{self.machine.host}")
        return self.event("SessionStart", via, source=via)

    def clear(self) -> Said:
        return self.came("clear")

    def fork(self) -> None:
        self.came("fork")

    def compact(self) -> Said:
        return self.event("SessionStart", "compact", source="compact")

    def resume(self, context: str) -> Said:
        """By `--resume`, or by a /resume in the running process."""
        self.opens(context)
        return self.event("SessionStart", "resume", source="resume")

    def uses(self, model: str, effort: str, used: float, tokens: int) -> dict:
        return self.reads({
            "session_id": self.context, "cwd": str(self.machine.cwd), "transcript_path": str(self.transcript()), "workspace": {"current_dir": str(self.machine.cwd)},
            "model": {"id": model, "display_name": model}, "effort": {"level": effort}, "cost": {"total_api_duration_ms": 1},
            "context_window": {"used_percentage": used, "total_input_tokens": tokens}})

    def named(self, title: str) -> None:
        lines(self.transcript(), {"type": "ai-title", "aiTitle": title})


def step(kind: str, content: str, index: int = 0) -> dict:
    return {"step_index": index, "source": "MODEL", "type": kind, "status": "DONE", "created_at": datetime.now(UTC).isoformat(), "content": content}


class Agy(Harness):
    name = "agy"
    steps = 0  # that its conversation was forked with

    def variables(self) -> dict[str, str]:
        return {"ANTIGRAVITY_CONVERSATION_ID": self.context}

    def pages(self) -> Path:
        return base_harness.state()

    def own(self) -> Path:
        return self.machine.home / ".gemini" / "antigravity-cli"

    def transcript(self) -> Path:
        return self.own() / "brain" / self.context / ".system_generated" / "logs" / "transcript_full.jsonl"

    def opens(self, context: str) -> None:
        """It holds the lock of the one conversation it has open."""
        self.context = context
        (self.own() / "presence").mkdir(parents=True, exist_ok=True)
        (held := self.proc / "fd" / "9").unlink(missing_ok=True)
        held.symlink_to(self.own() / "presence" / f"{context}.lock")

    def event(self, event: str, deadline: float = HOOK_HAS, **fields: object) -> dict:
        manifest = json.loads((MX / "hooks.json").read_text())
        assert all("record_hook" in hook["command"] for hook in manifest["session-record"][event])
        given = {"hookEventName": event, "conversationId": self.context, "rootConversationId": self.context, "cwd": str(self.machine.cwd),
                 "transcriptPath": str(self.transcript()), "invocationNum": 0, "lastUserInput": "go on", "modelName": "a-model-5"} | fields
        if manifest["sessions"].get(event):
            self.calls(agy_registry.main, given)
        return self.hook(given, deadline)

    def say(self, text: str = "go on", deadline: float = HOOK_HAS) -> Said:
        lines(self.transcript(), step("USER_INPUT", text, self.steps))
        said = self.event("PreInvocation", lastUserInput=text, deadline=deadline)
        shown = "".join(s["errorMessage"]["userMessage"] for s in said.get("injectSteps", []) if "errorMessage" in s)
        told = "".join(s["systemMessage"]["systemMessage"] for s in said.get("injectSteps", []) if "systemMessage" in s)
        refused = said.get("terminationBehavior") == "terminate"
        return Said(shown if refused else "", "" if refused else shown, told)

    def ends_turn(self) -> None:
        lines(self.transcript(), step("PLANNER_RESPONSE", "done"))
        self.event("PostInvocation")

    def clear(self) -> Said:
        self.opens(f"{next(self.machine.contexts):08d}-{self.machine.host}")
        return Said("", "", "")

    def fork(self) -> None:
        self.clear()
        self.steps = 3

    def resume(self, context: str) -> Said:
        """agy tells no hook of it, and draws its status line."""
        self.opens(context)
        return Said("", self.uses("a-model-5", "low", 1, 100)["drawn"], "")

    def compact(self) -> Said:
        """agy says so with the next prompt alone."""
        lines(self.transcript(), step("CHECKPOINT", "so far"))
        return self.say()

    def uses(self, model: str, effort: str, used: float, tokens: int) -> dict:
        return self.reads({
            "conversation_id": self.context, "cwd": str(self.machine.cwd), "workspace": {"current_dir": str(self.machine.cwd)}, "agent_state": "idle",
            "model": {"id": model, "display_name": model, "effort": effort}, "context_window": {"used_percentage": used, "total_input_tokens": tokens}})

    def named(self, title: str) -> None:
        import sqlite3
        from contextlib import closing
        with closing(sqlite3.connect(self.own() / "conversation_summaries.db")) as database, database:
            database.execute("CREATE TABLE IF NOT EXISTS conversation_summaries (conversation_id text, title text, parent_conversation_id text)")
            database.execute("INSERT INTO conversation_summaries VALUES (?, ?, '')", (self.context, title))


class Pi(Harness):
    """What `session.ts` hands on and writes down."""

    name = "pi"

    def __init__(self, *args: object) -> None:
        self.came: dict[str, str] = {"reason": "startup"}
        self.about: dict[str, object] = {}
        super().__init__(*args)
        if self.prints:
            self.uses("a-model-5", "low", 1, 100)

    def variables(self) -> dict[str, str]:
        return {"MX_PI_PID": str(self.pid), "PI_SESSION_ID": self.context, "MX_PI_MODE": "print" if self.prints else "tui", "MX_PI_PANE": f" {self.pane}", "TMUX": ""}

    def pages(self) -> Path:
        return base_harness.state() / "pi"

    def opens(self, context: str) -> None:
        self.context = context
        self.registers("idle")

    def registers(self, state: str) -> None:
        base_harness.write_whole(self.pages() / "running" / f"{self.pid}.json", {
            "session": self.context, "state": state, "changed": time.time(), "cwd": str(self.machine.cwd), "began": self.began, "mode": "tui"})

    def event(self, event: str, deadline: float = HOOK_HAS, **fields: object) -> Said:
        said = self.hook({"pi_event": event, "session": self.context, "transcript": "", "cwd": str(self.machine.cwd)} | self.about | fields, deadline)
        return Said(said.get("refuse", ""), said.get("shown", ""), said.get("context", ""))

    def say(self, text: str = "go on", deadline: float = HOOK_HAS) -> Said:
        said = self.event("input", prompt=text, deadline=deadline, **self.came)
        if not said.refused:
            self.came = {}
            self.registers("busy")
        return said

    def ends_turn(self) -> None:
        self.event("agent_settled")
        self.registers("idle")

    def clear(self) -> Said:
        self.came = {"reason": "new", "previous": self.context}
        self.opens(f"{next(self.machine.contexts):08d}-{self.machine.host}")
        return Said("", "", "")

    def fork(self) -> None:
        self.clear()
        self.came["reason"] = "fork"

    def resume(self, context: str) -> Said:
        """By `--session`, or by a /resume in the running process."""
        self.opens(context)
        return self.event("session_start", reason="resume")

    def compact(self) -> Said:
        return self.event("session_compact")

    def uses(self, model: str, effort: str, used: float, tokens: int) -> dict:
        self.about |= {"runs_on": {"model": model, "effort": effort}, "context": {"used": used, "tokens": tokens}}
        return {}

    def named(self, title: str) -> None:
        self.about["title"] = title


HARNESSES = (Claude, Agy, Pi)
