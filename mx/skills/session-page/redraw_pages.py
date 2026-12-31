#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml", "markdown-it-py[linkify]"]
# ///
"""Draw the page of each open session anew with the mx this file is of, but for a session at work, whose page its turn's end draws.

`unfinished` runs it once for each version of mx put in place (`mx/adapters/unfinished_service.py`), with the work's name, which it does not read.
A page that cannot be drawn stays as it was, and holds up no other.
Each page is one JSON line in `session_log.LOG`.

Example:

    redraw_pages.py
"""

import argparse
import sys
from datetime import datetime
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[2] / "adapters")]

import front_end  # noqa: E402
import session_log  # noqa: E402
from base_harness import LiveSession, transcript_of  # noqa: E402
from live_hook import locked  # noqa: E402
from session_page import PAGE, pages_directory, read_session, write_page  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("work", nargs="?", help="the name of the unfinished work this is run for")
    parser.parse_args()
    for session in {(s.home, s.id): s for s in front_end.live_sessions()}.values():
        redraw(session)


def redraw(session: LiveSession) -> None:
    directory = pages_directory(session.home, session.id)
    if not (directory / PAGE).is_file():
        return
    try:
        with locked(directory):
            transcript = transcript_of(session.home, session.id)
            # asked at each page, since a turn may start while the others are drawn, and of each process that has the session open
            if any(at_work(s, transcript) for s in front_end.live_sessions() if (s.home, s.id) == (session.home, session.id)):
                return
            if transcript is None:
                raise FileNotFoundError("no transcript of it is on this machine")
            write_page(read_session(directory, transcript), datetime.now())
    except Exception as e:  # whatever one session's records hold, the others' pages are drawn
        session_log.log(session.id, redraw="page left as it was", why=repr(e)[:300])
    else:
        session_log.log(session.id, redraw="page rendered")


def at_work(session: LiveSession, transcript: Path | None) -> bool:
    """Whether a turn is under way. A registry may say `busy` of a session whose turn is over, which its transcript then tells."""
    if session.state != "busy":
        return session.state == "waiting"
    said = transcript and front_end.of(transcript).reading(transcript)
    return not (said and said.ended)


if __name__ == "__main__":  # pragma: no cover: test_an_mx_put_in_place_draws_the_pages_once runs it
    main()
