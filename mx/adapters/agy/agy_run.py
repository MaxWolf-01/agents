"""The `agy` command line, home and gate of an unattended run (`base_harness.Ask`), and its events rewritten as the
stream-json events `model-runs` reads."""

import json
import os
import re
import shlex
import shutil
import sys
from pathlib import Path

from base_harness import NOT_ANSWERED, Ask, Launch, Reading, Refused, isolated

HOLDS = ("--dangerously-skip-permissions",)
HERE = Path(__file__).resolve().parent
FLAGS = {"model": "--model", "effort": "--effort", "agent": "--agent", "resume": "--conversation"}
# The needs another need's flags, the agent file or the gate carry, or that agy has no setting for and runs the same without.
CARRIED = ("bare", "system-prompt", "inherit", "writes", "command", "apart", "short-cache", "unwaited")
# What a home of the run's own carries.
AT_HOME = ("append-system-prompt-file", "plugin", "no-subagents", "session-to")
# agy's default permission mode runs a command outside its sandbox without asking, so each run is held in one of these
# ways, with what it may then inherit. Its rules and settings are the user's in every project.
HELD = {"bare": ("",), "writes": ("nothing",), "permissions": ("project", "user")}


def launch(ask: Ask) -> Launch:
    if unknown := {need for need, _ in ask.needs} - {*FLAGS, *CARRIED, *AT_HOME, "permissions"}:
        raise Refused(f"a run on agy has nothing for {', '.join(f'--{need}' for need in sorted(unknown))}")
    ways = [way for way in HELD if way in ask]
    if len(ways) != 1 or ask.get("inherit") not in HELD[ways[0]]:
        raise Refused("a run on agy is one of --bare, --inherit nothing with --writes, and --inherit project or user with --permissions skip")
    if ways == ["permissions"] and not (ask.get("permissions") == "skip" and isolated()):
        raise Refused("a run on agy that inherits the project or the user's setup skips its permissions, on a host whose ~/HOST.md says isolated: true")
    if ("system-prompt" in ask) != ("bare" in ask) or ("command" in ask) != ("writes" in ask):
        raise Refused("on agy --system-prompt goes with --bare, and --command with --writes")
    if at_home := [need for need in AT_HOME if need in ask]:
        if ways != ["permissions"] or "append-system-prompt-file" not in ask:
            raise Refused(f"{', '.join(f'--{need}' for need in at_home)}: on agy a run takes these with --permissions skip, --append-system-prompt-file among them")
        if "agent" in ask:
            raise Refused("on agy a run has one agent file, so --agent and --append-system-prompt-file do not go together")
    written = {need: lambda value, flag=flag: [flag, value] for need, flag in FLAGS.items()} | {
        "permissions": lambda _: ["--dangerously-skip-permissions"]}
    flags = [flag for need, value in ask.needs if need in written for flag in written[need](value)]
    env: dict[str, str | None] = {}
    cwd = None
    if ways != ["permissions"]:
        if "bare" in ask:
            own_directory(ask)
        else:
            flags += ["--settings", json.dumps(gated_directory(ask))]
        flags += ["--agent", "run", "--disable-slash-commands"]
        env, cwd = {"HOME": str(ask.scratch / "home")}, ask.scratch / "work"
    else:
        env = {"PATH": plain_bash_path(ask.scratch), "MODEL_RUNS_LOG": None}
        if at_home:
            flags += ["--agent", "run"]
            env |= agents_home(ask, env["PATH"])
    return Launch(["agy", *flags, "--input-format", "stream-json", "--output-format", "stream-json"], env, cwd,
                  lambda prompt: json.dumps({"event": "user", "message": {"content": prompt}}) + "\n")


def plain_bash_path(scratch: Path) -> str:
    """agy 1.6.2 ignores SIGHUP itself and hands that disposition to the `bash` its shell tool starts; a wrapper first on
    PATH removes itself from PATH and execs the real `bash` with SIGHUP back at its default."""
    path = os.environ.get("PATH", "")
    bash = shutil.which("bash", path=path) or "bash"
    bin_dir = scratch / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    wrapper = bin_dir / "bash"
    wrapper.write_text(
        f"#!/bin/sh\n"
        f"PATH=${{PATH#{shlex.quote(f'{bin_dir}:')}}}\n"
        f'exec env --default-signal=HUP {shlex.quote(bash)} "$@"\n'
    )
    wrapper.chmod(0o755)
    return f"{bin_dir}:{path}"


def own_directory(ask: Ask, prompt: str = "", tools: str = "") -> None:
    """An agent file is the one way to give agy a system prompt, and agy finds it by name under its working directory,
    so each such run has a directory of its own. `excludeDefaultComponents` drops the default prompt, tools, rules and
    plugins' rules but keeps the user's and the plugins' hooks, which no flag or setting of agy 1.5.29 turns off: they
    come from ~/.gemini/config, so the run's HOME has everything else of ~/.gemini, the login included, and not that."""
    agents = ask.scratch / "work" / ".agents" / "agents"
    link_gemini(ask.scratch / "home")
    agents.mkdir(parents=True)
    (agents / "run.md").write_text(
        f"---\nname: run\ndescription: One run.\nexcludeDefaultComponents: true\ntools: [{tools}]\n---\n{prompt or ask.get('system-prompt')}\n")


def link_gemini(home: Path) -> None:
    theirs, ours = Path.home() / ".gemini", home / ".gemini"
    ours.mkdir(parents=True)
    for entry in theirs.iterdir() if theirs.is_dir() else ():
        if entry.name not in ("config", "GEMINI.md", "AGENTS.md") and entry.exists():
            (ours / entry.name).symlink_to(entry)


def agents_home(ask: Ask, path: str) -> dict[str, str]:
    """A home for the run as `agy_worker.sh` makes one for a worker (`harness_prepare` says why each part is there), and
    the environment that has the run live in it. The conversation goes to the user's own directory, which is linked, so
    a later run resumes it."""
    home = ask.scratch / "home"
    link_gemini(home)
    for entry in Path.home().iterdir():
        if entry.name != ".gemini":
            (home / entry.name).symlink_to(entry)
    config = home / ".gemini" / "config"
    (config / "agents").mkdir(parents=True)
    (config / "agents" / "run.md").write_text(
        f"---\nname: run\ndescription: One run.\nmainAgent: true\ntools: [read_file, write_file, edit_file, run_command, search_web]\n---\n"
        f"{Path(ask.get('append-system-prompt-file')).read_text()}\n")
    if "session-to" in ask:
        noted = f"id=$(jq -r .rootConversationId) && echo \"$id\" > {shlex.quote(ask.get('session-to'))}"
        (config / "hooks.json").write_text(json.dumps({"session": {"PreInvocation": [{"type": "command", "timeout": 10, "command": noted}]}}))
    env = {"HOME": str(home)}
    if plugin := ask.get("plugin"):
        (config / "plugins").mkdir()
        (config / "plugins" / "mx").symlink_to(plugin)
        env |= {"MX_ADAPTERS": f"{plugin}/adapters", "PATH": f"{path}:{plugin}/bin"}
    return env


def gated_directory(ask: Ask) -> dict:
    """The settings the run needs beside its directory: agy asks about a write under a hidden directory outside /tmp, and
    a hook's allow does not lift that (https://github.com/google-antigravity/antigravity-cli/issues/2338), so a rule does.
    It stands in for the user's allow rules, while their ask and deny rules hold.
    agy goes on without a hook that crashes or times out, so the hook's own command answers for a gate that gave no
    answer."""
    writes = Path(ask.get("writes"))
    if not writes.is_dir():
        raise Refused("--writes takes a directory that is there")
    if len(ask.all("writes")) > 1:
        raise Refused("a run on agy writes under one directory")
    writes, commands = writes.resolve(), [pattern for _, pattern in ask.all("command")]
    listed = "\n".join(f"- `{pattern}`" for pattern in commands)
    own_directory(ask, f"""You work unattended, so nobody can approve a call: one that is refused stays refused, and you go on without it.
You read any file. You write only under {writes}. You have no search tool: `git grep` searches, where it is listed.
Your shell runs these commands and no other, `*` standing for arguments:
{listed}
Give one command per call, with no pipe, chain, redirection or `cd`. Each runs in {Path.cwd()}, the tree you work on; give your file tools absolute paths.""",
                  "read_file, write_file, edit_file, run_command")
    rules = ask.scratch / "rules.json"
    rules.write_text(json.dumps({"writes": str(writes), "cwd": str(Path.cwd()), "home": str(Path.home()), "commands": commands}))
    gate = shlex.join(["timeout", "20", sys.executable, str(HERE / "agy_gate.py"), str(rules)])
    failed = shlex.quote(json.dumps({"decision": "deny", "reason": "the gate failed"}))
    config = ask.scratch / "home" / ".gemini" / "config"
    config.mkdir()
    (config / "hooks.json").write_text(json.dumps({"gate": {"PreToolUse": [
        {"matcher": "*", "hooks": [{"type": "command", "timeout": 30, "command": f"{gate} || echo {failed}"}]}]}}))
    return {"permissions": {"allow": [f"write_file({writes})"]}}


# ---- what it printed ----------------------------------------------------------


def read_run(stdout: str) -> Reading:
    """agy exits 0 on runs that gave no whole answer, so the status is read off its result. Text that is no event stays
    where no result came. Tokens and turns are summed over this run's steps: on a resumed conversation agy's result
    holds the conversation's running totals."""
    lines = [event(line) for line in stdout.removesuffix("\n").split("\n")]
    events = [line for line in lines if isinstance(line, dict)]
    init = next((e for e in events if e["event"] == "init"), {})
    result = next((e["result"] for e in reversed(events) if e["event"] == "result"), None)
    steps = [e["step_update"] for e in events if e["event"] == "step_update"]
    calls = [s for s in steps if s.get("step_type") == "agent_response" and s.get("usage")]
    blocked, denied = blocked_calls(steps), denied_actions(result or {}, steps)
    end = ending(result, denied)
    says = [*(f"agy refused an action for want of approval: {call}" for call in denied),
            *(f"a deny rule or hook blocked a call: {call}" for call in blocked)]
    error = (result or {}).get("error") or ""
    refused = error if error.startswith(NOT_ANSWERED) else ""  # agy says no more of a hook that ended the run
    if result is not None and end != "success" and not refused:
        says.append(f"agy gave no whole answer ({end})" + (f": {error}" if error else ""))
    session = init.get("conversation_id") or None
    said = [{"type": "system", "subtype": "init", "session_id": session},
            *({"type": "assistant", "message": {"id": f"{c.get('conversation_id')}/{c.get('step_index')}",
                                                "model": init.get("init", {}).get("model"), "usage": tokens([c])}} for c in calls)]
    if result is not None:
        said.append({"type": "result", "subtype": end, "is_error": end != "success", "session_id": result.get("conversation_id") or None,
                     "num_turns": len(calls), "result": result.get("response"), "error": result.get("error"), "usage": tokens(calls)})
    text = [line for line in lines if isinstance(line, str)] if result is None else []
    named = {name: found for name, found in (("denied", denied), ("blocked", blocked)) if found}
    return Reading(1 if end != "success" else 4 if denied else 0, refused, tuple(says), named | {"tokens": {"cache_write": None}},
                   "".join(f"{line}\n" for line in [*text, *(json.dumps(e, separators=(",", ":")) for e in said)]))


def event(line: str) -> dict | str:
    """The event a line holds, or the line."""
    try:
        read = json.loads(line)
    except ValueError:
        return line
    return read if isinstance(read, dict) and "event" in read else line


def tokens(calls: list[dict]) -> dict[str, int]:
    names = {"input_tokens": "input_tokens", "output_tokens": "output_tokens", "cache_read_input_tokens": "cache_read_tokens"}
    return {name: sum(call["usage"].get(own) or 0 for call in calls) for name, own in names.items()}


def ending(result: dict | None, denied: list[str]) -> str:
    if result is None:
        return "no result"
    if result.get("finished_reason"):
        return result["finished_reason"]
    if result.get("status") != "SUCCESS":
        return "error"
    return "success" if (result.get("response") or "").strip() else "denied" if denied else "no answer"


def error_of(step: dict) -> str:
    return ((step.get("tool_info") or {}).get("error") or {}).get("message") or ""


def given(step: dict) -> dict:
    return (step.get("tool_info") or {}).get("parameters") or {}


def blocked_calls(steps: list[dict]) -> list[str]:
    """The calls a deny rule refused, then those the gate did."""
    tools = [s for s in steps if s.get("step_type") == "tool"]
    ruled = (re.search(r"Permission denied for (.*)\. Matches user-configured deny rule", error_of(s), re.S)
             for s in tools if s.get("state") == "ERROR")
    return [*(found[1] for found in ruled if found),
            *(f"{s.get('tool_name')}({given(s).get('CommandLine') or given(s).get('Path') or ''})" for s in tools
              if error_of(s).startswith("tool call denied by pre-tool hook"))]


def denied_actions(result: dict, steps: list[dict]) -> list[str]:
    """The actions refused for want of approval. agy's result says `command` alone; the refused call is a step that
    failed as denied, or ended with no output at all."""
    def refused(step: dict) -> bool:
        info = step.get("tool_info") or {}
        return (step.get("state") == "ERROR" and "user denied permission" in error_of(step)
                or step.get("state") == "DONE" and info.get("output") is None and info.get("error") is None)

    actions = [action.get("action") for action in result.get("denied_actions") or []]
    commands = [f"command({given(s).get('CommandLine') or ''})" for s in steps if s.get("tool_name") == "run_command" and refused(s)]
    return [a for a in actions if a != "command"] + commands if "command" in actions and commands else actions
