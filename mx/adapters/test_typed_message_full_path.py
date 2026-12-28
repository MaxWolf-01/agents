"""What a send leaves on the machine once it is over, a real tmux copying the pane's output to it.
Run: make test-full-path, or pytest on this file."""

import subprocess
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from typed_message import Wake


@pytest.mark.full_path
@pytest.mark.starts_process
def test_the_shell_tmux_starts_for_a_send_ends_with_it_however_soon_that_is(tmp_path: Path, awaited: Callable[..., None]) -> None:
    def tmux(*args: str) -> subprocess.CompletedProcess:
        return subprocess.run(["tmux", "-S", str(tmp_path / "tmux"), "-f", "/dev/null", *args], capture_output=True, text=True)

    tmux("new-session", "-d", "sleep", "infinity")
    try:
        pane = tmux("list-panes", "-F", "#{pane_id}").stdout.strip()
        for i in range(200):
            with Wake(tmux, time.monotonic() + 60) as wake:
                wake.listen(pane)
                assert wake.piped
                time.sleep(i % 20 * 0.0002)  # the shell takes a few ms to open the pipe, and some sends end amid that
        awaited("exec cat", within=20)
    finally:
        tmux("kill-server")
