"""What a read of the files on disk looked at, told to whoever listens, so that a program that shows sessions hears of
a change from the kernel without knowing where a base harness keeps anything.

Only the standard library, since the live hook imports this on every tool call.
"""

import fnmatch
import os
import re
from collections.abc import Callable
from pathlib import Path
from stat import S_ISDIR

heard: Callable[[Path | str, str | None], None] | None = None
"""Called with (path, None) for a path that was read or asked after, there or not, and (directory, pattern) for a
directory whose names matching the pattern were listed; a pattern ending in `/` lists directories alone, and
`<names>/<next>` those holding `next`."""

kept: Callable[[object, Callable[[], object]], object] | None = None
"""Answers a read of one file or of one listing, (key, read): with what it last read under that key while it hears of no change to
what `read` looked at, else with read()."""

WILDCARD = re.compile(r"[*?[]")


def looked(path: Path | str, names: str | None = None) -> None:
    if heard:
        heard(path, names)


def once(key: object, read: Callable[[], object]) -> object:
    """read(), or what it last gave where whoever listens knows that it would give the same; a caller changes nothing in it."""
    return kept(key, read) if kept else read()


def stamp(path: Path | str) -> tuple | None:
    """What a file's stat says of its content, None where there is no file. A write of the same size in the same
    tick of the kernel's clock as the stat before it keeps the stamp, on kernels before 6.13, which brought finer
    times for a file whose time was just read (multigrain timestamps). A directory's stamp changes whenever a name in
    it comes or goes."""
    if heard:
        heard(path, None)
    try:
        s = os.stat(path)
    except OSError:
        return None
    if S_ISDIR(s.st_mode):
        looked(path, "*")
    return s.st_ino, s.st_mtime_ns, s.st_size, s.st_mode


def globbed(base: Path, pattern: str) -> list[Path]:
    """base.glob(pattern), for a pattern of names with no `**`. A pattern ending in `/` matches directories alone, as a
    wildcard before the last name does."""
    paths, parts = [base], pattern.rstrip("/").split("/")
    for i, part in enumerate(parts):
        last = i == len(parts) - 1
        files = last and not pattern.endswith("/")
        if not WILDCARD.search(part):
            paths = [p / part for p in paths if not last or stamp(p / part) is not None]
            continue
        listed = []
        for d in paths:
            looked(d, part if files else f"{part}/{parts[i + 1] if not last else ''}")
            try:
                with os.scandir(d) as entries:
                    listed += [Path(e.path) for e in entries if fnmatch.fnmatchcase(e.name, part) and (files or e.is_dir())]
            except OSError:
                continue
        paths = listed
    return paths
