"""The landscape of the work: its last drawing, the drawing under way, and what the user looks at on it."""

import contextlib
import json
import os
import signal
import subprocess
import threading
import urllib.parse
from pathlib import Path

from .mx_programs import BIN
from .hub_state import Kept, write_whole
from .pages import STAND_IN
from .user_queue.ranking import Queue
from .session.facts import git_env
from .units import Units


DRAWS = BIN.parent / "landscape" / "draw_landscape.py"
"""The command that draws it, in a process of its own: what it reckons would hold up every answer of the hub's."""
ASKED = ("unit", "session", "title", "state", "dismissed", "board", "asks", "worked_on", "repo", "project", "account", "cwd", "status_line", "started", "last")
"""What the drawing asks of a unit, beside where its session page is."""
BROUGHT = ("height", "colour", "size", "back")
"""What a question brings with it."""
VIEW = {
    "view": ("land", "hour"), "show": list, "ask": ("quiet", "waiting", "pressing", "spent", "alive"),
    "height": ("priority", "urgency", "yours", "debt", "agents", "lately", "quiet", "age"),
    "colour": ("urgency", "priority", "who", "quiet", "lately", "agents", "yours", "age"),
    "size": ("yours", "agents", "lately", "priority", "quiet", "same"),
    "selected": str, "thread": str, "back": ("1h", "12h", "1d", "3d", "1w", "2w", "ever"), "still": ("3", "7", "14", "30", "60"), "time": str,
}
"""What the state of the view holds, as the page's address does: the words each may be, or the type of one that is free."""


class Landscape:
    """The landscape of this host's units. It is drawn as its page is opened, and at no other time."""

    FRESH = 60.0
    """Seconds a drawing stands before an opened page has another made."""
    LONGEST = 300.0
    """Seconds a drawing may take."""

    def __init__(self, kept: Kept, queue: Queue, units: Units, *, clock):
        self.kept, self.queue, self.units, self.clock = kept, queue, units, clock
        self.drawn = kept.state / "landscape.json"
        self.names = kept.state / "landscape-names.json"
        self.lock = threading.Lock()
        """Held while `drawing` or `view` is read and written back."""
        self.drawing = False
        self.failed = ""
        """Why the latest drawing failed, empty where it did not."""
        self.view: dict = {}
        """What the user looks at, as the page that was moved last has it."""

    def state(self) -> dict:
        return {"drawing": self.drawing, "failed": self.failed, "view": self.view}

    def open(self) -> tuple[int, dict]:
        """A page of it opened: the last drawing is made anew, unless one is under way or it is FRESH."""
        with self.lock:
            due = not self.drawing and not (self.drawn.is_file() and self.clock.time() - self.drawn.stat().st_mtime < self.FRESH)
            self.drawing = self.drawing or due
        if due:
            self.tell_drawing()
            threading.Thread(target=self.draw, daemon=True).start()
        return 200, self.state()

    def draw(self) -> None:
        """Make a drawing and keep it, or the last one with why this one failed."""
        failed = ""
        try:
            write_whole(self.drawn, self.run(json.dumps(self.asked()).encode()))
        except Exception as e:  # whatever failed it, the pages that wait on it hear so
            failed = str(e) or type(e).__name__
        with self.lock:
            self.drawing, self.failed = False, failed
        self.tell_drawing()

    def asked(self) -> dict:
        """What the command reads on stdin."""
        return {"units": [{**{key: u[key] for key in ASKED}, "page": page_directory(u["session_page"]["url"])} for u in self.units.hub_view()["units"]],
                "judged": self.queue.judgments()["items"]}

    def run(self, asked: bytes) -> bytes:  # pragma: no cover: test_the_landscape_page has a drawing made and has one fail
        """The drawing, as the command prints it. Raises where it fails."""
        command = ["nice", "-n", "10", str(DRAWS), "--last", str(self.drawn), "--names", str(self.names)]
        run = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=git_env(), start_new_session=True)
        try:
            said, wrong = run.communicate(asked, self.LONGEST)
        except subprocess.TimeoutExpired as e:
            raise RuntimeError(f"it took over {self.LONGEST:.0f} s") from e
        finally:  # `uv run` leads the group, and the program it starts would outlive it
            with contextlib.suppress(ProcessLookupError):
                os.killpg(run.pid, signal.SIGKILL)
        return printed(subprocess.CompletedProcess(command, run.returncode, said, wrong))

    def look(self, body: dict) -> tuple[int, dict]:
        """The view moved: by the user on the page `by` names, or, with no `by`, by whoever sets it on the open pages.
        What `view` leaves out stays as it is, but a question comes with its own measures and span, and null puts it back to what an address
        without it opens."""
        moved = dict(body["view"])
        if wrong := [key for key, value in moved.items() if key not in VIEW or value is not None and not fits(value, VIEW[key])]:
            return 400, {"error": f"the view holds no such {', '.join(wrong)}: it is {', '.join(f'{key} ({worded(kind)})' for key, kind in VIEW.items())}"}
        with self.lock:
            stays = {key: value for key, value in self.view.items() if not (moved.get("ask") and key in BROUGHT)}
            self.view = {key: value for key, value in {**stays, **moved}.items() if value is not None}
        self.kept.broadcast({"type": "landscape-view", "view": moved, "by": body.get("by")}, pages=True)
        return 200, self.state()

    def tell_drawing(self) -> None:
        self.kept.broadcast({"type": "landscape", "drawing": self.drawing, "failed": self.failed}, pages=True)


def fits(value: object, kind: type | tuple[str, ...]) -> bool:
    return isinstance(value, kind) if isinstance(kind, type) else value in kind


def worded(kind: type | tuple[str, ...]) -> str:
    return kind.__name__ if isinstance(kind, type) else ", ".join(kind)


def printed(run: subprocess.CompletedProcess[bytes]) -> bytes:
    """What the command printed. Raises with the last line it said where it failed, which of a traceback is the error."""
    if run.returncode:
        raise RuntimeError(run.stderr.decode(errors="replace").strip().split("\n")[-1] or f"it exited with {run.returncode}")
    return run.stdout


def page_directory(url: str) -> str:
    """The directory of the session page at `url`; empty for a session that has none yet."""
    return "" if url.startswith(STAND_IN) else str(Path(urllib.parse.unquote(url.removeprefix("/f"))).parent)
