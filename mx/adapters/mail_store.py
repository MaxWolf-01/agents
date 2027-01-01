"""Where the messages that wait for a session are kept: each a message of `unfinished`, `mail:<message id>`.

Its notice lies beside it, `kept-<message id>.json` in the directory of the session's mailbox: the message as a file, never forced to the disk.
By the notices whoever starts no Python (`claude/claude_mail.sh`, `pi/inbox.ts`), watches a directory or reads a copy of this machine knows what
waits. So does an mx from before this store, which has such files alone and may still run a session here: it leaves a message as a file of another
name, and takes a file away once its session has the message.

- A notice is written before its record is, and goes before that ends. So where a record has none, an older mx took the message, unless the
  machine has started anew since: then the disk may have lost the notice, or what is in it, and it is written again.
- A file that is no notice is an older mx's message, and is taken in.

All of it happens while the database is held for writing, so that no two of these programs see each other halfway.
"""

import base64
import contextlib
import hashlib
import json
import os
import secrets
import sqlite3
import sys
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from urllib.parse import quote, unquote

HERE = Path(__file__).resolve().parents[1]
sys.path += [str(HERE / "unfinished"), str(HERE)]  # in mx, and as `dispatch` stages it beside the adapters
from unfinished import NAME, Unfinished, fresh, now, on_disk  # noqa: E402

READ = "read"  # the one end after which a message that comes again stays away: one sent on, or taken back, may return
NOTICE = "kept-"
ASIDE = "aside-"  # how the pi extension of an older mx names a file it is about to delete


def name_of(id: str) -> str:
    name = f"mail:{id}"
    return name if NAME.fullmatch(name) else f"mail:{hashlib.sha256(id.encode()).hexdigest()}"


def notice_name(id: str) -> str:
    return f"{NOTICE}{quote(id, safe='')}.json"


def loaded_message(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("id"), str) or not isinstance(data.get("body"), str):
        return None
    return data


def files_in(folders: Iterable[Path]) -> Iterator[tuple[Path, dict]]:
    """Every readable message among these mailboxes."""
    for folder in folders:
        for path in sorted(folder.glob("*.json")):
            if (message := loaded_message(path)) is not None:
                yield path, message


def over(work: dict, how: str) -> dict:
    """What is remembered of a message that no longer waits: that it came."""
    return {**work, "ended": now(), "about": {"session": work["about"]["session"], "id": work["about"]["message"]["id"], "how": how}}


def waits(work: dict | None) -> bool:
    return bool(work) and not work["ended"]


class MailStore:
    """`root` is the directory the mailboxes are below, `box` says in which the mailbox of a session is now, `boxes` which there are, `files_of`
    where the files attached to a message lie, `is_here` whether a directory is one a session of this machine reads, and `boot` names this start of it."""

    def __init__(self, root: Path, box: Callable[[str], Path], boxes: Callable[[], list[Path]], files_of: Callable[[str], Path], is_here: Callable[[Path], bool], boot: str):
        self.root = root
        self.box, self.boxes, self.files_of, self.is_here, self.boot = box, boxes, files_of, is_here, boot
        self.store = Unfinished().store

    def change(self, id: str, how: Callable[[dict | None], dict | None]) -> dict | None:
        return self.store.change("work", name_of(id), how)

    def notice(self, about: dict) -> Path:
        return self.root / about["notice"]

    # --- what is asked of it

    def keep(self, session: str, message: dict, file: Path | None = None) -> Path | None:
        """Has the message wait, and gives its notice; None where the session has read it before. `file` is one that holds it already."""
        message = self.with_files_placed(message)
        notice = new = None

        def how(old: dict | None) -> dict | None:
            nonlocal notice, new
            notice = new = None
            if waits(old):
                notice = self.notice(old["about"])
                if not old["about"].get("opened") and not notice.exists():  # an older mx has moved it
                    self.write(notice, message, file)
                return None
            if old and old["about"]["how"] == READ:
                return None
            notice = new = self.box(session) / notice_name(message["id"])
            self.write(new, message, file)
            return fresh(name_of(message["id"]), {"session": session, "message": message, "notice": str(new.relative_to(self.root)), "boot": self.boot}, [], None)
        try:
            self.change(message["id"], how)
        except (OSError, sqlite3.Error):
            if new:  # the sender is told that it was not taken
                new.unlink(missing_ok=True)
            raise
        return notice

    def end(self, path: Path, id: str, how: str) -> bool:
        """It no longer waits, and its file at `path` is gone; whether it waited until now."""
        waited = False

        def ends(old: dict | None) -> dict | None:
            nonlocal waited
            waited = waits(old)
            for at in {path, self.notice(old["about"])} if waits(old) else {path}:
                if (loaded_message(at) or {}).get("id") == id:  # and not what an older mx has put in its place
                    self.gone(at)
                    waited = True
            return over(old, how) if waits(old) else None
        self.change(id, ends)
        return waited

    def open(self, id: str, by: dict) -> None:
        """Its session has been shown it, as the output of a command of the process `by`: until that is known to be on the disk it is kept."""
        def opens(old: dict | None) -> dict | None:
            return {**old, "about": {**old["about"], "opened": by}} if waits(old) else None
        if opened := self.change(id, opens):
            self.drop(self.notice(opened["about"]), id)  # the notice goes last, as one that went first would have been taken by an older mx

    def judge(self, id: str, has_it: bool) -> None:
        """Ends one that was opened, or has it wait again."""
        def how(old: dict | None) -> dict | None:
            if not waits(old) or not old["about"].get("opened"):
                return None
            if has_it:
                return over(old, READ)
            about = {key: one for key, one in old["about"].items() if key != "opened"}
            self.write(at := self.box(about["session"]) / notice_name(id), about["message"])
            return {**old, "about": {**about, "notice": str(at.relative_to(self.root)), "boot": self.boot}}
        self.change(id, how)

    def settle(self) -> list[dict]:
        """Brings records and files together: takes in what an older mx left, lets go of what it took, writes again what the disk lost, and puts
        each notice where its session's mailbox is now. Gives what was opened and is yet to be judged, each {"session", "message", "opened"}."""
        # In this order: a notice is there for every record that is.
        kept = [work["about"] for work in self.store.unfinished("mail:")]
        works = {self.notice(about): about for about in kept if not about.get("opened")}
        there = {path: loaded_message(path) for folder in self.boxes() for path in folder.glob("*.json")}
        for path, message in there.items():
            if path not in works and (path.name.startswith(NOTICE) if message is None else not path.name.startswith(ASIDE)):
                self.take_in(path, message["id"] if message else unquote(path.stem.removeprefix(NOTICE)))
        for at, about in works.items():
            if at not in there or about["boot"] != self.boot or at.parent != self.box(about["session"]):
                self.put_right(about["message"]["id"], at)
        return [about for about in kept if about.get("opened")]

    # --- how its files are brought together with it

    def drop(self, path: Path, id: str) -> None:
        """Removes a notice that a move or an end has left behind, or one that was cut off."""
        def without(old: dict | None) -> dict | None:
            if not (waits(old) and not old["about"].get("opened") and self.notice(old["about"]) == path):
                self.gone(path)
            return None
        self.change(id, without)

    def take_in(self, path: Path, id: str) -> None:
        if path.name == notice_name(id) and self.store.read("work", name_of(id)):
            return self.drop(path, id)
        aside = path.with_name(f"older-{secrets.token_hex(4)}.json")  # taken in as any other, should this be cut off
        with contextlib.suppress(FileNotFoundError):  # another was faster, or its session has it
            path.rename(aside)
            if message := loaded_message(aside):
                self.keep(path.parent.name, message, aside)
            self.change(id, lambda _: self.gone(aside))

    def put_right(self, id: str, was: Path) -> None:
        def how(old: dict | None) -> dict | None:
            if not waits(old) or old["about"].get("opened"):
                return None
            about = old["about"]
            at, to = self.notice(about), self.box(about["session"]) / notice_name(id)
            if not at.exists() and about["boot"] == self.boot:
                moved = any(message["id"] == id and not path.name.startswith(ASIDE) for path, message in files_in(self.boxes()))
                return None if moved else over(old, "taken by an older mx")
            if at != to or not at.exists() or about["boot"] != self.boot:
                self.write(to, about["message"])
            return {**old, "about": {**about, "notice": str(to.relative_to(self.root)), "boot": self.boot}}
        self.change(id, how)
        self.drop(was, id)

    def write(self, at: Path, message: dict, file: Path | None = None) -> None:
        """Puts the notice there whole. A `file` that holds the message becomes it, so that no reader finds it twice."""
        at.parent.mkdir(parents=True, exist_ok=True)
        if file and file.exists() and file.parent == at.parent:
            file.replace(at)
            return
        text = json.dumps(message if self.is_here(at.parent) else self.with_files_in_it(message)) + "\n"
        partial = at.with_name(f".{at.name}.{os.getpid()}")
        partial.write_text(text)
        partial.replace(at)

    def with_files_placed(self, message: dict) -> dict:
        """The message as it is kept, its files on the disk beside it."""
        if not message.get("files"):
            return message
        place = self.files_of(message["id"])
        for file in message["files"]:
            if "base64" in file:
                place.mkdir(parents=True, exist_ok=True)
                at, holds = place / file["name"], base64.b64decode(file["base64"])
                if not at.exists() or at.read_bytes() != holds:  # a session may be reading the one that came before
                    partial = place / f".{at.name}.{os.getpid()}"
                    partial.write_bytes(holds)
                    partial.replace(at)
                for each in (at, place, place.parent, place.parent.parent):
                    on_disk(each)
        return message | {"files": [{"name": file["name"]} for file in message["files"]]}

    def with_files_in_it(self, message: dict) -> dict:
        """The message as another machine is given it."""
        if not message.get("files"):
            return message
        place = self.files_of(message["id"])
        return message | {"files": [file | {"base64": base64.b64encode((place / file["name"]).read_bytes()).decode()} if (place / file["name"]).exists() else file for file in message["files"]]}

    def gone(self, path: Path) -> None:
        path.unlink(missing_ok=True)
        self.tidy(path.parent)

    def tidy(self, folder: Path) -> None:
        """Removes a mailbox in which nothing waits, and with it what was noted of who was given what."""
        if any(folder.glob("*.json")):
            return
        for left in (*folder.glob(".given-*"), *folder.glob(f".{NOTICE}*")):  # the latter where a write was cut off
            left.unlink(missing_ok=True)
        with contextlib.suppress(OSError):
            folder.rmdir()
