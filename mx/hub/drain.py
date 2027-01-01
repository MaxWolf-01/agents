"""The drain as a hub tab sees and drives it: what each subscription has left, what the drain does with it, and what came of it.

The drain is a command (--drain), which answers on whichever host it is asked."""

import json
import subprocess
import threading
import time
from collections.abc import Iterable

from .hub_state import Kept

ACTS = ("set", "pause", "resume", "prompt", "retry")
"""What a page may have the drain do."""
NONE = "this hub follows no drain (--drain)"


class Drain:
    AGAIN = 60.0
    """Seconds until a drain that could not be followed is tried again: the host it runs on sends no word of being back."""
    LONGEST = 60.0
    """Seconds one answer of the command's may take."""

    def __init__(self, kept: Kept, command: tuple[str, ...]):
        self.kept, self.command = kept, command
        self.state: dict | None = None
        """What the drain last said of itself (`drain status --json`), None before it did."""
        self.failed = "" if command else NONE
        """Why it is not followed now, empty while it is."""

    def told(self) -> dict:
        return {"state": self.state, "failed": self.failed}

    def start(self) -> None:
        if self.command:
            threading.Thread(target=self.follow, daemon=True).start()

    def follow(self) -> None:  # pragma: no cover: test_the_drain_page follows one, and sees one that failed
        while True:
            # Its errors come down the same pipe: read apart, a full one would hold it up. One left by this hub's exec ends with its reader.
            try:
                with subprocess.Popen([*self.command, "watch"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) as run:
                    self.hear(run.stdout)
            except OSError as e:
                self.hear([f"the drain does not start: {e}"])
            time.sleep(self.AGAIN)

    def hear(self, lines: Iterable[str]) -> None:
        """Tell the tabs each state as it comes, and, once no more do, what was said last that was none."""
        said = ""
        for line in lines:
            try:
                state = json.loads(line)
            except ValueError:
                said = line.strip() or said
                continue
            if isinstance(state, dict) and "budgets" in state:
                self.tell(state, "")
        self.tell(self.state, said or "the drain is no longer followed")

    def tell(self, state: dict | None, failed: str) -> None:
        self.state, self.failed = state, failed
        self.kept.broadcast({"type": "drain", **self.told()}, pages=True)

    def act(self, body: dict) -> tuple[int, dict]:
        args = body["args"]
        if not isinstance(args, list) or not args or not all(isinstance(arg, str) for arg in args) or args[0] not in ACTS:
            return 400, {"error": f'"args" is a list of words that starts with one of {", ".join(ACTS)}'}
        status, said = self.ask(*args)
        return (status, {"error": said}) if status != 200 else (200, {"ok": True})

    def done(self, budget: str, since: str, before: str) -> tuple[int, dict]:
        status, said = self.ask("done", "--json", "--since", since, "--before", before, "--", budget)
        return (status, {"error": said}) if status != 200 else (200, json.loads(said))

    def result(self, job: str, item: str) -> tuple[int, dict]:
        status, said = self.ask("results", "--", job, item)
        return status, {"error" if status != 200 else "text": said}

    def ask(self, *args: str) -> tuple[int, str]:
        """What the command prints, or, where it fails, the last line of why."""
        if not self.command:
            return 409, NONE
        try:
            ran = self.run(args)
        except subprocess.TimeoutExpired:
            return 502, f"the drain did not answer in {self.LONGEST:.0f} s"
        except OSError as e:
            return 502, f"the drain does not start: {e}"
        if ran.returncode:
            return 409, next((line.strip(" │") for line in reversed(ran.stderr.splitlines()) if line.strip(" │╰╯─╭╮")), f"it ended with {ran.returncode}")
        return 200, ran.stdout

    def run(self, args: tuple[str, ...]) -> subprocess.CompletedProcess:  # pragma: no cover: test_the_drain_page has it act and refuse
        return subprocess.run([*self.command, *args], capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=self.LONGEST)
