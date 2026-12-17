"""A real `claude -p` session running this checkout's mx plugin, for the hooks' full-path checks."""

import json
import os
import shutil
import subprocess
import uuid
from pathlib import Path

MX = Path(__file__).resolve().parent.parent


def claude_p(prompt: str, env: dict, cwd: Path,
             mode: str = "bypassPermissions") -> tuple[list[str], list[tuple[int, str]]]:
    """A `claude -p` session on this checkout's mx plugin and the env of the user settings (claude/settings.json), as
    a session max starts has them: its transcript's lines, and each tool result with the line it is on."""
    session = str(uuid.uuid4())
    ran = subprocess.run(
        ["claude", "-p", "--setting-sources", "", "--strict-mcp-config", "--plugin-dir", str(MX),
         "--settings", json.dumps({"env": settings_env()}), "--permission-mode", mode, "--model", "sonnet",
         "--session-id", session, prompt],
        capture_output=True, text=True, env=env, cwd=cwd, timeout=600, stdin=subprocess.DEVNULL)
    assert ran.returncode == 0, ran.stderr
    config = Path(os.environ.get("CLAUDE_CONFIG_DIR", Path.home() / ".claude"))
    lines = next(config.glob(f"projects/*/{session}.jsonl")).read_text().splitlines()
    results = [(at, json.dumps(block.get("content"))) for at, line in enumerate(lines)
               for block in (json.loads(line).get("message") or {}).get("content") or []
               if isinstance(block, dict) and block.get("type") == "tool_result"]
    return lines, results


def settings_env() -> dict:
    """The env of the user settings, with the shell they name taken from beside the `job` on PATH, and bash where
    there is none: the settings name the shell by a path on max's machines."""
    env = json.loads((MX.parent / "claude" / "settings.json").read_text())["env"]
    return env | {"CLAUDE_CODE_SHELL": str(claude_shell() or "bash")}


def claude_shell() -> Path | None:
    """Claude Code's shell that moves a long Bash call to `job`, from the dotfiles bin/ the `job` on PATH is in, where
    that bin/ has one: dotfiles and mx are released apart."""
    job = shutil.which("job")
    shell = job and Path(job).parent / "claude-shell" / "bash"
    return shell if shell and shell.exists() else None


def unspawned(env: dict) -> dict:
    return {k: v for k, v in env.items() if k not in {"CLAUDECODE", "CLAUDE_CODE_SESSION_ID", "MX_SPAWNED"}}


def bash_results(lines: list[str]) -> list[tuple[str, str]]:
    """Each Bash call's command as the agent wrote it, and its result's text."""
    blocks = [block for line in lines for block in (json.loads(line).get("message") or {}).get("content") or []
              if isinstance(block, dict)]
    results = {b["tool_use_id"]: b["content"] for b in blocks if b.get("type") == "tool_result"}
    def text(content) -> str:
        return content if isinstance(content, str) else "".join(part.get("text", "") for part in content or [])
    return [(b["input"].get("command"), text(results.get(b["id"]))) for b in blocks
            if b.get("type") == "tool_use" and b["name"] == "Bash"]


def logged_job(tmp_path: Path) -> tuple[str, Path]:
    """A PATH whose `job` is the one on PATH with the command each `job call` names (its --as) noted in a log, and
    that log."""
    real = Path(shutil.which("job"))
    (tmp_path / "logged").mkdir()
    log = tmp_path / "logged" / "calls"
    (tmp_path / "logged" / "job").write_text(
        f'#!/bin/sh\n[ "$1" = call ] && for a; do [ "$as" = 1 ] && printf \'%s\\n\' "$a" >> {log}; '
        f'[ "$a" = --as ] && as=1 || as=; done\nexec {real} "$@"\n')
    (tmp_path / "logged" / "job").chmod(0o755)
    return f"{tmp_path / 'logged'}:{os.environ['PATH']}", log
