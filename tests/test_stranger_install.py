"""mx on a machine that is not max's: an empty Debian with git and Claude Code, a new user, and the README's two steps.

The oracle is agent/tickets/mx-sets-up-on-somebody-elses-machine.md, its Acceptance criteria. The model's API is
stood in for by stranger-api.py, so no session in there is a real model's.
"""

import json
import os
import shutil
import socket
import subprocess
import time
import urllib.request
from collections.abc import Iterator
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
IMAGE = """FROM debian:stable-slim
RUN apt-get -qq update && apt-get -qq install -y git curl ca-certificates procps perl make >/dev/null
RUN useradd -m sam
USER sam
RUN curl -fsSL https://claude.ai/install.sh | bash
"""
PROJECT = r"""git config --global user.email sam@example.com; git config --global user.name sam
git config --global init.defaultBranch master
git init -q ~/project && cd ~/project && echo agent/ >.gitignore && printf 'install:\n\ttrue\n' >Makefile
git add . && git commit -qm init && git init -q agent && mkdir agent/tickets
tracker new first --priority 2 --size S --status open --title First
dispatch claim first; echo 'Work the ticket.' | dispatch prompt first"""
SPAWN = "dispatch ctl spawn first claude-haiku-5-5 --effort low"


def docker(*args: str, stdin: str = "") -> tuple[int, str]:
    done = subprocess.run(["docker", *args], input=stdin, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=600, check=False)
    return done.returncode, done.stdout.strip()


@pytest.fixture
def box(tmp_path: Path) -> Iterator[str]:
    """The container's name. It is on this host's network, since on some of max's machines a container's own reaches nothing."""
    if not shutil.which("docker") or docker("info")[0]:
        pytest.skip("no docker here")
    code, said = docker("build", "-q", "--network", "host", "-t", "mx-stranger-base", "-", stdin=IMAGE)
    if code:
        pytest.skip(f"the image does not build, as without a network: {said[-300:]}")
    for part in (".claude-plugin", "mx"):
        shutil.copytree(REPO / part, tmp_path / "marketplace" / part, symlinks=True)
    name = f"mx-stranger-{os.getpid()}"
    try:
        docker("run", "-d", "--rm", "--init", "--name", name, "--network", "host", "mx-stranger-base", "sleep", "1200")
        docker("cp", "-q", str(tmp_path / "marketplace"), f"{name}:/marketplace")
        docker("cp", "-q", str(REPO / "tests" / "stranger-api.py"), f"{name}:/api.py")
        yield name
    finally:
        docker("rm", "-f", name)


@pytest.mark.full_path
@pytest.mark.starts_process
def test_the_readmes_steps_alone_lead_to_a_dispatched_worker_and_a_missing_tool_is_named(box: str) -> None:
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    at_home = (f"export HOME=/home/sam ANTHROPIC_BASE_URL=http://127.0.0.1:{port} ANTHROPIC_API_KEY=not-a-key\n"
               "plugin=$(ls -d ~/.claude/plugins/cache/MaxWolf-01/mx/*/ 2>/dev/null); PATH=${plugin}bin:$HOME/.local/bin:$PATH\n"
               "cd ~/project 2>/dev/null || cd\n")

    def sam(command: str) -> tuple[int, str]:
        return docker("exec", "-u", "sam", "-e", "USER=sam", box, "bash", "-c", at_home + command)

    code, said = sam("claude plugin marketplace add /marketplace && claude plugin install mx@MaxWolf-01")
    assert code == 0, said

    code, said = sam("mx-check")
    missing = [line.split(maxsplit=2) for line in said.splitlines() if line.startswith("missing")]
    assert (code, [tool for _, tool, _ in missing]) == (1, ["uv", "tmux", "jq"]) and all(use for *_, use in missing), said
    hooks = json.loads((REPO / "mx" / "hooks" / "hooks.json").read_text())["hooks"]["UserPromptSubmit"]
    for hook in [h["command"] for group in hooks for h in group["hooks"]]:
        assert sam(f"export CLAUDE_PLUGIN_ROOT=$plugin; echo '{{}}' | {hook}") == (0, ""), "without uv, every prompt would show it fail"
    assert "mx needs uv" in json.loads(sam("mx-check --hook")[1])["systemMessage"]
    assert sam("review --help") == (1, "review: no python3 on PATH, and none that uv has installed")

    sam("curl -LsSf https://astral.sh/uv/install.sh | sh")
    code, said = sam(PROJECT)
    assert sam("tracker get first status") == (0, "claimed"), said
    for tool in ("tmux", "jq"):
        code, said = sam(SPAWN)
        assert code and f"no {tool} on PATH here" in said, said
        docker("exec", "-u", "root", box, "apt-get", "-qq", "install", "-y", tool)
    code, said = sam("mx-check")
    assert code == 0, said

    docker("exec", "-d", "-u", "sam", box, "/home/sam/.local/bin/uv", "run", "--no-project", "python", "/api.py", str(port))
    answers(port)
    assert sam("hosts place personal 2>/dev/null") == (0, f"sam@{os.uname().nodename}\tnot isolated")
    code, said = sam("spawn hello 'Say hi.' --model claude-haiku-5-5 --effort low --kind make; job wait hello --deadline 90; job log hello all")
    assert "Nothing to do here" in said, said
    code, said = sam(SPAWN)
    assert code == 0, said
    code, said = sam("dispatch ctl wait first --deadline 120 && dispatch ctl log first")
    assert code == 0 and "exited" in said and "crash" not in said, said


def answers(port: int) -> None:
    """Back once the stand-in accepts, which it says nowhere: it runs in the container, detached."""
    until = time.monotonic() + 60
    while True:
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5).close()
            return
        except OSError:
            assert time.monotonic() < until, "the stand-in API did not accept within 60 s"
            time.sleep(0.2)
