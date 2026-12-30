"""What was read of files too many or too large to read again each time, kept in one SQLite file: a value for each thing
read, by its kind and key, under a mark that says what it was read from. A value whose mark is another by now is read
again. The file is a cache: deleted, it costs one long reading.
"""

import contextlib
import hashlib
import json
import os
import sqlite3
import sys
from collections.abc import Callable, Iterable
from concurrent.futures import Executor, as_completed, wait
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "adapters"))
from transcripts import lines_between, loaded  # noqa: E402

QUIET_S = 2  # a reading that takes longer is told of
TAIL = 256  # how many bytes before the end of the last reading say that the file only grew since


def store() -> Path:
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "mx" / "kept.sqlite"


def opened() -> sqlite3.Connection:
    """For one use: the readings run side by side in processes of their own, and none may carry a connection into another."""
    path = store()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch(mode=0o600)  # it holds the user's words, as the transcripts do
    database = sqlite3.connect(path, timeout=60, isolation_level=None)
    try:
        database.execute("PRAGMA journal_mode=WAL")
        database.execute("PRAGMA synchronous=NORMAL")
        database.execute("CREATE TABLE IF NOT EXISTS kept (kind TEXT, key TEXT, mark TEXT, value TEXT, PRIMARY KEY (kind, key)) WITHOUT ROWID")
    except sqlite3.OperationalError:  # another process holds it for longer than the timeout
        database.close()
        raise
    except sqlite3.DatabaseError:  # no database, or a broken one
        database.close()
        for part in ("", "-wal", "-shm"):
            Path(f"{path}{part}").unlink(missing_ok=True)
        return opened()
    return database


def get(kind: str, key: str) -> tuple[str, object] | None:
    with closing(opened()) as database:
        found = database.execute("SELECT mark, value FROM kept WHERE kind = ? AND key = ?", (kind, key)).fetchone()
    return (found[0], json.loads(found[1])) if found else None


def put(kind: str, key: str, mark: str, value: object) -> None:
    with closing(opened()) as database:
        database.execute("REPLACE INTO kept VALUES (?, ?, ?, ?)", (kind, key, mark, json.dumps(value)))


def forget(kind: str, gone: Callable[[str], bool]) -> None:
    """Drop what was read of things that are gone."""
    with closing(opened()) as database:
        keys = [key for (key,) in database.execute("SELECT key FROM kept WHERE kind = ?", (kind,)) if gone(key)]
        database.executemany("DELETE FROM kept WHERE kind = ? AND key = ?", [(kind, key) for key in keys])


def code(*files: str | Path) -> str:
    """A mark of the code that reads, so that what another version of it read is read again."""
    return hashlib.sha256(b"\0".join(Path(file).read_bytes() for file in files)).hexdigest()[:12]


def stats(files: Iterable[Path]) -> str:
    """A mark of the files as they are, those that are gone left out."""
    out = []
    for file in files:
        with contextlib.suppress(FileNotFoundError):
            at = file.stat()
            out.append(f"{file}\0{at.st_size}\0{at.st_mtime_ns}")
    return hashlib.sha256("\n".join(out).encode()).hexdigest()[:24]


def every(kind: str, marks: dict[str, str], read: Callable[[str], object], pool: Executor | None = None) -> dict[str, object]:
    """The value of each key: the one kept where its mark is still the same, else what `read` gives, kept as soon as it is
    there, so that a run cut off loses none of it. `read` runs in `pool`, or here where there is none."""
    with closing(opened()) as database:
        held = {key: value for key, mark, value in database.execute("SELECT key, mark, value FROM kept WHERE kind = ?", (kind,)) if marks.get(key) == mark}
    found = {key: json.loads(value) for key, value in held.items()}
    stale = [key for key in marks if key not in found]
    if pool is None:
        fresh = ((key, read(key)) for key in stale)
    else:
        begun = {pool.submit(read, key): key for key in stale}
        if left := len(wait(begun, timeout=QUIET_S).not_done):
            told(f"reading {left} {kind}; what is read is kept, so only what is new since takes time after this")
        fresh = ((begun[one], one.result()) for one in as_completed(begun))
    for key, value in fresh:
        put(kind, key, marks[key], value)
        found[key] = json.loads(json.dumps(value))
    return {key: found[key] for key in marks}


def told(text: str) -> None:
    print(f"{Path(sys.argv[0]).stem}: {text}", file=sys.stderr, flush=True)


def grown(kind: str, file: Path, by: str, add: Callable[[int, int, list], list], reads_on: bool = True) -> list:
    """What `add` gives of a file that is only ever added to, a list. `add` is given where to read from and to, in bytes, and
    the list of what stands before, which is empty wherever the file was not only added to since, or `reads_on` is false.
    A last line that is still being written waits for its end."""
    at = file.stat()
    mark = f"{by} {at.st_size} {at.st_mtime_ns}"
    was = get(kind, str(file))
    if was and was[0] == mark:
        return was[1]["read"]
    end = at.st_size if not reads_on else last_line_end(file, at.st_size)
    before = was[1] if was and reads_on and was[0].split()[0] == by and 0 < was[1]["end"] <= end and tail(file, was[1]["end"]) == was[1]["tail"] else {"end": 0, "read": []}
    read = add(before["end"], end, before["read"])
    put(kind, str(file), mark, {"end": end, "tail": tail(file, end), "read": read})
    return read


def lines_of(kind: str, log: Path, by: str, wanted: Callable[[dict], bool]) -> list[dict]:
    """The JSON objects of a log that are `wanted`, oldest first; none where there is no log."""
    def add(start: int, end: int, before: list) -> list:
        return before + [line for line in loaded(lines_between(log, start, end)) if isinstance(line, dict) and wanted(line)]

    return grown(kind, log, by, add) if log.exists() else []


def tail(file: Path, end: int) -> str:
    with file.open("rb") as f:
        f.seek(max(0, end - TAIL))
        return hashlib.sha256(f.read(min(TAIL, end))).hexdigest()[:16]


def last_line_end(file: Path, size: int) -> int:
    with file.open("rb") as f:
        while size > 0:
            start = max(0, size - 65536)
            f.seek(start)
            if (at := f.read(size - start).rfind(b"\n")) >= 0:
                return start + at + 1
            size = start
    return 0
