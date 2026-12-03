"""A real `claude -p` session running this checkout's mx plugin, for the hooks' full-path checks."""

import json
import os
import subprocess
import uuid
from pathlib import Path

MX = Path(__file__).resolve().parent.parent


def claude_p(prompt: str, env: dict, cwd: Path) -> tuple[list[str], list[tuple[int, str]]]:
    """A `claude -p` session on this checkout's mx plugin and the env of the user settings (claude/settings.json), as
    a session max starts has them: its transcript's lines, and each tool result with the line it is on."""
    session = str(uuid.uuid4())
    settings = {"env": json.loads((MX.parent / "claude" / "settings.json").read_text())["env"]}
    ran = subprocess.run(
        ["claude", "-p", "--setting-sources", "", "--strict-mcp-config", "--plugin-dir", str(MX),
         "--settings", json.dumps(settings), "--permission-mode", "bypassPermissions", "--model", "sonnet",
         "--session-id", session, prompt],
        capture_output=True, text=True, env=env, cwd=cwd, timeout=600, stdin=subprocess.DEVNULL)
    assert ran.returncode == 0, ran.stderr
    config = Path(os.environ.get("CLAUDE_CONFIG_DIR", Path.home() / ".claude"))
    lines = next(config.glob(f"projects/*/{session}.jsonl")).read_text().splitlines()
    results = [(at, json.dumps(block.get("content"))) for at, line in enumerate(lines)
               for block in (json.loads(line).get("message") or {}).get("content") or []
               if isinstance(block, dict) and block.get("type") == "tool_result"]
    return lines, results


def unspawned(env: dict) -> dict:
    return {k: v for k, v in env.items() if k not in {"CLAUDECODE", "CLAUDE_CODE_SESSION_ID", "MX_SPAWNED"}}
