"""The landscape of the work: its last drawing, the drawing under way, and what the user looks at on it."""

import json
import subprocess
import threading
import urllib.parse
from pathlib import Path

from .loads import BIN
from .kept import Kept, write_whole
from .pages import STAND_IN
from .queue import Queue
from .sources import git_env
from .units import Units


DRAWS = BIN.parent / "landscape" / "draw_landscape.py"
"""The command that draws it, in a process of its own: what it reckons would hold up every answer of the hub's."""
ASKED = ("unit", "session", "title", "state", "dismissed", "board", "asks", "worked_on", "repo", "project", "status_line", "started", "last")
"""What the drawing asks of a unit, beside where its session page is."""
VIEW = {"view": str, "show": list, "ask": str, "height": str, "colour": str, "size": str, "selected": str, "thread": str, "back": str, "still": str, "time": str}
"""What the state of the view holds, as the page's address does, and how each is given."""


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
        try:
            return printed(subprocess.run(["nice", "-n", "10", str(DRAWS), "--last", str(self.drawn), "--names", str(self.names)], input=asked,
                                          capture_output=True, check=False, timeout=self.LONGEST, env=git_env()))
        except subprocess.TimeoutExpired as e:
            raise RuntimeError(f"it took over {self.LONGEST:.0f} s") from e

    def look(self, body: dict) -> tuple[int, dict]:
        """The view moved: by the user on the page `by` names, or, with no `by`, by whoever sets it on the open pages.
        What `view` leaves out stays as it is, and null puts it back to what an address without it opens."""
        moved = body["view"]
        if wrong := [key for key, value in moved.items() if key not in VIEW or not isinstance(value, VIEW[key] | None)]:
            return 400, {"error": f"the view holds no such {', '.join(wrong)}: it is {', '.join(f'{key} ({kind.__name__})' for key, kind in VIEW.items())}"}
        with self.lock:
            self.view = {key: value for key, value in {**self.view, **moved}.items() if value is not None}
        self.tell({"type": "landscape-view", "view": moved, "by": body.get("by")})
        return 200, self.state()

    def tell_drawing(self) -> None:
        self.tell({"type": "landscape", "drawing": self.drawing, "failed": self.failed})

    def tell(self, event: dict) -> None:
        with self.kept.lock:
            listening = self.kept.listeners + self.kept.page_listeners
        for q in listening:
            q.put(event)


def printed(run: subprocess.CompletedProcess[bytes]) -> bytes:
    """What the command printed. Raises with the last line it said where it failed, which of a traceback is the error."""
    if run.returncode:
        raise RuntimeError(run.stderr.decode(errors="replace").strip().split("\n")[-1] or f"it exited with {run.returncode}")
    return run.stdout


def page_directory(url: str) -> str:
    """The directory of the session page at `url`; empty for a session that has none yet."""
    return "" if url.startswith(STAND_IN) else str(Path(urllib.parse.unquote(url.removeprefix("/f"))).parent)
