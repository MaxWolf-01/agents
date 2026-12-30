"""The `claude` command line and environment of an unattended run (`base_harness.Ask`).

Each need becomes its flags where it was asked for, so the order a caller asks in is the order on the command line.
"""

import json
import os
import re
from pathlib import Path

from base_harness import Ask, Launch, Reading, Refused
from transcripts import loaded

HOLDS = (
    "--setting-sources", "--strict-mcp-config", "--permission-mode", "--allowedTools", "--disallowedTools", "--json-schema",
    "--session-id", "--fork-session", "--plugin-dir", "--no-session-persistence", "FORCE_PROMPT_CACHING_5M",
    "CLAUDE_CODE_RETRY_WATCHDOG", "CLAUDE_CODE_MAX_RETRIES", "CLAUDE_CODE_RETRY_WATCHDOG_MAX_USAGE_LIMIT_WAIT_MS",
)

# The needs that are one flag and its value.
FLAGS = {
    "model": "--model", "effort": "--effort", "system-prompt": "--system-prompt",
    "append-system-prompt": "--append-system-prompt", "append-system-prompt-file": "--append-system-prompt-file",
    "schema": "--json-schema", "agent": "--agent", "session": "--session-id", "resume": "--resume",
}
# The needs that say together what the run may do, written once, where the first of them was asked for.
HOLDS_TO = ("reads", "hides", "writes", "command", "refuse", "web")
RULES = {"command": "Bash({})", "refuse": "Bash({})", "writes": "Edit(/{}/**)", "hides": "Read(/{}/**)"}
# The needs that become no flag of their own here: another need's flags, the environment or the end of the command line
# carry them.
CARRIED = ("prompt", "plugin", "command-timeout", "no-subagents", "no-hooks", "short-cache", "apart", "unwaited")
# How long a run nobody waits on goes on retrying (https://code.claude.com/docs/en/errors#tune-retry-behavior).
OUTLASTS = {
    "CLAUDE_CODE_RETRY_WATCHDOG": "1",
    "CLAUDE_CODE_MAX_RETRIES": "2000",  # 32 to 40 s apart once an outage lasts, so about 20 hours of it
    "CLAUDE_CODE_RETRY_WATCHDOG_MAX_USAGE_LIMIT_WAIT_MS": "21600000",  # 6 hours: past any reset of the 5-hour session limit
}
# `--tools ""` and `--setting-sources ""` name what to load, and `--safe-mode` turns every customisation off, so a
# tool or customisation a later Claude Code adds stays out too.
BARE = ["--safe-mode", "--setting-sources", "", "--strict-mcp-config", "--tools", "", "--disable-slash-commands"]


def launch(ask: Ask) -> Launch:
    written = {need: lambda value, flag=flag: [flag, value] for need, flag in FLAGS.items()} | {
        "fork": lambda session: ["--resume", session, "--fork-session"],
        "permissions": lambda mode: ["--permission-mode", "bypassPermissions" if mode == "skip" else mode],
        "inherit": lambda source: inherited(source, ask),
        "bare": lambda _: BARE,
        "unsaved": lambda _: ["--no-session-persistence"],
        "held": lambda _: held(ask),
    } | dict.fromkeys(CARRIED, lambda _: [])
    asked = {"held" if need in HOLDS_TO else need: value for need, value in ask.needs}
    if unknown := asked.keys() - written.keys():
        raise Refused(f"a run on Claude Code has nothing for {', '.join(f'--{need}' for need in sorted(unknown))}")
    if "held" in asked and (free := asked.keys() & {"bare", "permissions"}):
        raise Refused(f"{', '.join(f'--{need}' for need in HOLDS_TO)} hold nothing on a --{min(free)} run")
    flags = [flag for need, value in asked.items() for flag in written[need](value)]
    prompt = ["--", ask.get("prompt")] if "prompt" in ask else []  # one that opens with a dash would be read as an option
    return Launch(["claude", "-p", *flags, "--verbose", "--output-format", "stream-json", *prompt], environment(ask),
                  sites_directory(ask.site) if "bare" in ask else None)


def read_run(stdout: str) -> Reading:
    """Its events are the ones `model-runs` reads. A run whose prompt a hook refused ends with 0 and as a success."""
    events = [line for line in loaded(stdout.splitlines()) if isinstance(line, dict)]
    result = next((event for event in reversed(events) if event.get("type") == "result"), {})
    if (result.get("prompt_ending") or {}).get("kind") != "blocked_by_hook":
        return Reading()
    return Reading(refused=next((event["prompt_submit_outcome"]["reason"] for event in reversed(events) if "prompt_submit_outcome" in event), "a hook refused its prompt"))


def bare_flags() -> list[str]:
    return BARE


def inherited(source: str, ask: Ask) -> list[str]:
    """Of this machine: all the user's own sessions load, the project's settings and AGENTS.md or CLAUDE.md, or nothing.
    Short of the first, never the user's settings, an MCP server or auto memory, nor the user's CLAUDE.md, which Claude
    Code also takes for a project's in any directory under the home, and reads in place of a project's AGENTS.md
    (https://code.claude.com/docs/en/memory, AGENTS.md)."""
    users = source == "user"
    settings = ({} if users else {"autoMemoryEnabled": False}) | ({"permissions": {"deny": ["Agent"]}} if "no-subagents" in ask else {})
    settings |= {"disableAllHooks": True} if "no-hooks" in ask else {}
    if source == "project":
        settings["claudeMdExcludes"] = [str(Path.home() / ".claude/CLAUDE.md")]
    return ["--setting-sources", {"user": "user,project,local", "project": "project", "nothing": ""}[source],
            *([] if users else ["--strict-mcp-config"]),
            *(["--plugin-dir", ask.get("plugin")] if "plugin" in ask else []),
            *(["--disable-slash-commands"] if source == "nothing" else []),
            *(["--settings", json.dumps(settings)] if settings else [])]


def places(need: str, value: str) -> list[str]:
    """A directory's rule for the path as given and, where a symlink lies on it, its real path: Claude Code matches a
    write against the real path, so a rule on the linked one alone refuses it (seen with Claude Code 2.1.354 under an
    agy worker, whose home is a folder of links)."""
    if need not in ("writes", "hides"):
        return [value]
    real = str(Path(value).resolve())
    return [value] if real == value else [value, real]


def held(ask: Ask) -> list[str]:
    """What the run may do, with every other call refused, since nobody is there to approve it."""
    allowed, refused = ([RULES[need].format(place) for need, value in ask.all(*kinds) for place in places(need, value)]
                        for kinds in (("command", "writes"), ("refuse", "hides")))
    denied = ["--disallowedTools", *refused] if refused else []
    web = ["WebSearch", "WebFetch"] if "web" in ask else []
    allowed += web
    if "reads" in ask:
        others = [place for _, place in ask.all("reads") if Path(place).resolve() != Path.cwd()]
        tools = ["Read", "Grep", "Glob", "Write", "Edit", *web, *(["Bash"] if "command" in ask else [])]
        return ["--restricted", *(["--add-dir", *others] if others else []), *denied,
                *(["--allowedTools", *allowed] if allowed else []),  # without a value it takes the next flag as one
                "--tools", ",".join(tools), "--permission-mode", "manual", "--permission-prompts", "none"]
    # A tool left off --tools is one no subagent has either. Claude Code's web-fetch subagent otherwise fetches some sites unasked.
    tools = ["Read", "Grep", "Glob", *(["Bash"] if "command" in ask else []), *(["Edit", "Write"] if "writes" in ask else []), *web]
    return ["--tools", ",".join(tools), "--permission-mode", "manual", *denied, "--allowedTools", "Read", "Grep", "Glob", *allowed]


def environment(ask: Ask) -> dict[str, str | None]:
    # FORCE_PROMPT_CACHING_5M (undocumented in Claude Code 2.1.309) writes the cache at the 5-minute rate, 1.25x input
    # instead of the 1-hour 2x. A tool call over 5 minutes makes the next call write its context again.
    env: dict[str, str | None] = {"FORCE_PROMPT_CACHING_5M": "1"} if "short-cache" in ask else {}
    # Unset on any other run, which may be started from inside one that has them.
    env |= OUTLASTS if "unwaited" in ask else dict.fromkeys(OUTLASTS)
    if "command-timeout" in ask:
        env |= dict.fromkeys(("BASH_DEFAULT_TIMEOUT_MS", "BASH_MAX_TIMEOUT_MS"), f"{ask.get('command-timeout')}000")
    return env


def sites_directory(site: str) -> Path:
    """An empty directory for each site, so the sessions its bare runs save group under one project and no project
    file is in reach."""
    if not re.fullmatch(r"[A-Za-z0-9._-]+", site):
        raise Refused("a --bare run's site names its directory, so it takes letters, digits, . _ and - only")
    here = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state") / "model-runs" / site
    here.mkdir(parents=True, exist_ok=True)
    return here
