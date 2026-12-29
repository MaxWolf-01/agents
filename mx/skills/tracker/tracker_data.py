#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml"]
# ///
"""`tracker data` over a whole tracker, read on from its last answer: only the tickets that changed since are read again.

    tracker_data.py data    # prints what `tracker data` does

It loads no command line parser, for a caller that asks at every change.
A ticket is read again once its text is another, and checked again once a ticket it names came, went or states other properties.
What it keeps is the file `tracker-data` in the git directory of the checkout the tickets are in.
The file can be deleted at any time, and the next read then reads every ticket.
"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from hashlib import sha256
from pathlib import Path

import yaml

import history  # beside this script
import ticket_files  # beside this script
from ticket_files import (  # beside this script
    Property, Ticket, Tracker, answered, git_at, listing_text, name_in, own_data, read, refs_of, refusals_of, refuse, relatives, text_at,
    tracker_root, tried,
)

KEPT = "tracker-data"


def print_data() -> int:
    """`tracker data` on stdout, as `tracker data --help` says it."""
    root = tracker_root(Path.cwd())
    found = tried(root, "rev-parse", "--show-toplevel", "--absolute-git-dir", "HEAD")
    top, *rest = found.stdout.splitlines() or [""]
    file, tip = (Path(rest[0]) / KEPT, rest[1]) if found.returncode == 0 else (None, "HEAD")
    tracker = Tracker(root, {}, {}, {}, agent=git_at(Path(top)) if top else None, tip=tip, repos_toml=listing_text(root))

    before = loaded(file, reader(tracker)) if file else Kept()
    now = read_again(tracker, {path: text_at(path) for path in sorted(root.glob("*.md"))}, before)
    if file and now != before:
        keep(file, reader(tracker), now)
    print(data_of(root, now.entries))
    return 0


@dataclass(frozen=True)
class Entry:
    """What a read keeps of one ticket.

    The rules read another ticket's `slug`, `parent` and `properties` alone, so entries stand in for the tickets a changed one is checked against.
    """

    slug: str
    digest: str  # its text's
    parent: str | None
    names: list[str]  # the tickets it names: its parent, what blocks it, and those whose properties it cites
    properties: list[Property]
    shown: str = field(default="", repr=False)  # `own_data` as `data` prints it, but for the brace that closes it


@dataclass(frozen=True)
class Kept:
    """A read of a whole tracker whose every ticket the rules took."""

    tip: str = ""  # the agent repo's commit it was read at
    entries: Mapping[str, Entry] = field(default_factory=dict)


# ---- the read --------------------------------------------------------------


def read_again(tracker: Tracker, texts: Mapping[Path, str], before: Kept) -> Kept:
    """The tracker whose ticket files are `texts`, read on from `before`; refused as a read of every ticket is.

    `tracker` holds everything but the tickets.
    """
    entries: dict[str, Entry] = {}
    changed: dict[str, Ticket] = {}
    for path, text in texts.items():
        entry, digest = before.entries.get(path.stem), sha256(text.encode(errors="surrogateescape")).hexdigest()
        if entry is None or entry.digest != digest:
            ticket = changed[path.stem] = read(path, text)
            entry = entry_of(ticket, digest)
        entries[path.stem] = entry

    tracker = replace(tracker, tickets=entries)
    other = no_longer_the_same(tracker, before)
    checked = [changed.get(path.stem) or read(path, text) for path, text in texts.items()
               if path.stem in changed or not other.isdisjoint(entries[path.stem].names)]
    if (found := [refusal for ticket in checked for refusal in refusals_of(ticket, tracker)]) and before.entries:
        return read_again(tracker, texts, Kept())  # a refusal names every ticket a cycle holds, the unchanged ones too
    refuse(found)
    return Kept(tracker.tip, {slug: replace(one, shown=shown(changed[slug])) if slug in changed else one for slug, one in entries.items()})


def entry_of(ticket: Ticket, digest: str) -> Entry:
    names = {str(ref) for _, ref in refs_of(ticket)} | {ref.partition("#")[0] for ref, _ in ticket.cites}
    return Entry(ticket.slug, digest, ticket.parent, sorted(names), ticket.properties)


def no_longer_the_same(tracker: Tracker, before: Kept) -> set[str]:
    """The names a ticket may carry that no longer give it what they did at `before`.

    That is a ticket that came, went or states other properties, and a retired one its history may now say something else of.
    A cycle is no reason of its own: a new parent closes one only through the ticket that names it, which has changed itself and is refused.
    """
    now, then = tracker.tickets, before.entries
    other = {slug for slug in now.keys() | then.keys()
             if slug not in now or slug not in then or ids(now[slug]) != ids(then[slug])}
    # `before` was taken whole, so what a ticket named there that was no ticket was a retired one
    retired = {name for one in then.values() for name in one.names if name not in then}
    if retired and tracker.agent:
        removed = tracker.agent.removed_since(before.tip, tracker.tip, name_in(tracker.agent, tracker.root))
        other |= retired if removed is None else {name for name in retired if name_in(tracker.agent, tracker.root / f"{name}.md") in removed}
    return other


def ids(entry: Entry) -> list[str]:
    return [one.id for one in entry.properties]


# ---- what is printed -------------------------------------------------------


def data_of(root: Path, entries: Mapping[str, Entry]) -> str:
    """The text `json.dumps` with an indent of 2 gives the whole of what `data` prints."""
    tracker = Tracker(root, entries, {}, {})
    tickets = [one.shown + "," + indented(relatives(slug, tracker), 4).removeprefix("{") for slug, one in entries.items()]
    listed = "[\n    " + ",\n    ".join(tickets) + "\n  ]" if tickets else "[]"
    return f'{{\n  "root": {json.dumps(str(root))},\n  "tickets": {listed}\n}}'


def shown(ticket: Ticket) -> str:
    return indented(own_data(ticket), 4).removesuffix("\n    }")


def indented(value: object, by: int) -> str:
    return json.dumps(value, indent=2).replace("\n", "\n" + " " * by)


# ---- the file --------------------------------------------------------------
# One line of JSON, then every entry's `shown`, one after the other, which nothing has to parse.


def reader(tracker: Tracker) -> str:
    """What reads a ticket as it does: this code, what it runs on, where the tracker is and the repos it lists."""
    code = [Path(module.__file__).read_text() for module in (sys.modules[__name__], ticket_files, history)]
    return sha256(json.dumps([sys.version, yaml.__version__, code, str(tracker.root), tracker.repos_toml]).encode()).hexdigest()


def loaded(file: Path, by: str) -> Kept:
    """What `keep` wrote; nothing where another reader did, or no whole file is there."""
    try:
        with open(file, encoding="ascii", newline="") as written:
            said, body = json.loads(written.readline()), written.read()
    except (OSError, ValueError):
        return Kept()
    if said["by"] != by or sum(said["lengths"]) != len(body):
        return Kept()
    entries, start = {}, 0
    for (slug, digest, parent, names, properties), length in zip(said["entries"], said["lengths"]):
        entries[slug] = Entry(slug, digest, parent, names, [Property(*one) for one in properties], body[start:start + length])
        start += length
    return Kept(said["tip"], entries)


def keep(file: Path, by: str, kept: Kept) -> None:
    """Written whole or not at all, beside another read's write too; where the git directory takes no file, the next read does without."""
    entries = kept.entries.values()
    head = {"by": by, "tip": kept.tip, "lengths": [len(one.shown) for one in entries],
            "entries": [(one.slug, one.digest, one.parent, one.names, [(p.id, p.text, p.line) for p in one.properties]) for one in entries]}
    beside = file.with_name(f"{file.name}.{os.getpid()}")
    try:
        with open(beside, "x", encoding="ascii", newline="") as written:
            written.writelines([json.dumps(head), "\n", *(one.shown for one in entries)])
        os.replace(beside, file)
    except OSError:
        beside.unlink(missing_ok=True)


def main(argv: list[str]) -> int:
    if argv != ["data"]:
        print(__doc__)
        return 0 if {"-h", "--help"} & set(argv) else 2
    return answered(print_data)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
