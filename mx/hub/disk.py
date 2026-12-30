"""What a read of the disk looked at, the kernel's notices of changes there, the answers of child processes, and who has
to be read again: a `reader` is any key a read goes by, and what it is a read of is not known here."""

import ctypes
import errno
import fnmatch
import itertools
import math
import os
import select
import shlex
import struct
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from contextlib import contextmanager
from pathlib import Path


class Disk:
    """One hub's reads of the disk, and what it is told of changes there."""

    PACE = 2.0
    """Seconds from one round of the disk watch to the next, at least, and between two of its looks at the sessions'
    processes and the clock: as often as a hub that cannot hear the disk reads it."""
    SETTLE = 0.2
    """Seconds the watch waits after a notice, for the writes that come with it."""

    def __init__(self, looks, clock=time):
        """`looks` is the adapters' module by which their own reads of the disk are noted and shared (`looks.py`)."""
        self.clock = clock
        self.stamp, self.globbed, self.wildcard = looks.stamp, looks.globbed, looks.WILDCARD
        self.looking = threading.local()
        """Of the read under way in this thread: its Looks (`current`) and its reader (`reader`), where the disk watch records
        them (Watch.read), and whether it went without an answer of a child process that is still to come (`unanswered`), or
        rests on one that may be another at the next read (`passing`), for whoever clears that before the read. `memo` is
        `shared` while the thread reads for the disk watch, for the reads the adapters make (looks.once)."""
        self.reading = threading.RLock()
        """One read of the disk at a time, and the disk watch's tables changed under it alone. A read that waits on
        another finds what that one kept and reads only what changed since. Reads at once would each
        read it all while nothing is kept yet, as those of the tabs that connect once a hub is started do."""
        self.watch = Watch(self)
        self.shared = Shared(self)
        self.behind = Behind(self)
        looks.heard = self.looked
        looks.kept = lambda key, read: (getattr(self.looking, "memo", None) or Memo()).once(key, read)

    def looked(self, path: Path | str, names: str | None = None) -> None:
        """Note, for the read under way, that it looked at `path`, or listed the directory's names matching `names`."""
        if self.watch.on and (current := getattr(self.looking, "current", None)) is not None:  # the watch first: called at every stat
            current.seen.add((os.fspath(path), names))

    def looked_until(self, at: float) -> None:
        """Note, for the read under way, that what it read stays true until `at` alone, by the clock's time()."""
        if self.watch.on and (current := getattr(self.looking, "current", None)) is not None and at < current.until:
            current.until = at

    @contextmanager
    def recording(self):
        """What the code in the block looks at, apart from the read around it."""
        outer, self.looking.current = getattr(self.looking, "current", None), Looks()
        try:
            yield self.looking.current
        finally:
            self.looking.current = outer

    def is_dir(self, path: Path | str) -> bool:
        self.looked(path)
        return os.path.isdir(path)

    def is_file(self, path: Path | str) -> bool:
        self.looked(path)
        return os.path.isfile(path)

    def exists(self, path: Path | str) -> bool:
        self.looked(path)
        return os.path.exists(path)


class Looks:
    """What a read looked at: `seen` holds (path, None) for a path it stat'ed or read, there or not, and (directory,
    pattern) for a directory it listed the names matching the pattern of, one ending in `/` matching directories
    alone; `until` is when what it read off the clock goes stale, by the clock's time()."""

    def __init__(self):
        self.seen: set[tuple[str, str | None]] = set()
        self.until = math.inf


class Memo:
    """What one read has read, each value once, by its key."""

    def __init__(self):
        self.held: dict = {}
        self.stamps: dict[str, tuple | None] = {}
        """The stamp of each path a read of the hub asked for by its spelling, for that read alone."""
        self.this_read: dict = {}
        """Values shared across one read of the hub alone, never kept across reads."""

    def once(self, key, read):
        if key not in self.held:
            self.held[key] = read()
        return self.held[key]

    def for_read(self, key, read):
        """`read()`, once for this read of the hub alone, never kept for the next."""
        if key not in self.this_read:
            self.this_read[key] = read()
        return self.this_read[key]


class Shared(Memo):
    """The memo of the disk watch's reads of the hub: what units share, kept from one read to the next until a notice names
    something it was read from. Each value is a reader of its own, and one that is another than before has every other
    reader that asked for it (Watch.users) read again."""

    def __init__(self, disk: Disk):
        super().__init__()
        self.disk = disk
        self.read_by: dict = {}
        """How each value held is read."""
        self.before: dict = {}
        """What each value let go of was, until it is read again: what the readers of it last had."""
        self.passing: dict[object, bool] = {}
        """The keys whose value stands for one read alone, as one that rests on an answer of a child process still to come
        does (Behind.get), each with whether it went without one (`looking.unanswered`)."""

    def begin(self, anew: bool) -> None:
        """A read of the hub begins: `anew`, with nothing kept."""
        for held in (self.held, self.read_by, self.before, self.passing) if anew else ():
            held.clear()
        self.stamps.clear()
        self.this_read.clear()

    def once(self, key, read):
        watch, looking = self.disk.watch, self.disk.looking
        watch.used(("shared", key))
        if key not in self.held:
            self.passing.pop(key, None)
            outer = getattr(looking, "passing", False), getattr(looking, "unanswered", False)
            looking.passing = looking.unanswered = False
            try:
                value = watch.read(("shared", key), read)
                passing, unanswered = looking.passing, looking.unanswered
            finally:
                looking.passing, looking.unanswered = outer
            if key in self.before:
                if (before := self.before.pop(key)) == value:
                    value = before  # the one object, so that the next comparison is of itself
                else:
                    watch.dirty |= watch.users.get(("shared", key), set()) - {getattr(looking, "reader", None)}
            self.held[key], self.read_by[key] = value, read
            if passing:
                self.passing[key] = unanswered
        if key in self.passing:
            looking.passing, looking.unanswered = True, getattr(looking, "unanswered", False) or self.passing[key]
        return self.held[key]

    def read_again(self, dirty: set) -> set:
        """The readers in `dirty` that are no shared value and no answer, with those that asked for one that is another now: each shared
        value named there is read again here, and one that is what it was, as after a write that changes nothing it is
        read from, has nobody read again."""
        watch = self.disk.watch
        self.this_read.clear()
        for key in self.passing.keys() & self.held.keys():
            self.before[key] = self.held.pop(key)
        again: set = set()
        while dirty:
            keys = [r[1] for r in dirty if type(r) is tuple and r[0] == "shared"]
            again |= {r for r in dirty if type(r) is not tuple or r[0] not in ("shared", "behind")}
            watch.dirty = {u for r in dirty if type(r) is tuple and r[0] == "behind" for u in watch.users.get(r, ())}
            for key in self.held.keys() & keys:  # all let go before any is read, which may ask for another of them
                self.before[key] = self.held.pop(key)
            for key in self.read_by.keys() & keys:
                try:
                    self.once(key, self.read_by[key])  # which has its users read again where it changed
                except Exception:  # as the read of each unit that asks for it finds, and says
                    watch.dirty |= watch.users.get(("shared", key), set())
            dirty = watch.dirty - again
        return again

    def unused(self) -> set:
        """The readers of values that none has asked for since the read that began anew."""
        return {r for r in self.disk.watch.held if type(r) is tuple and r[0] == "shared" and r[1] not in self.held}

    def drop(self, key) -> None:
        for held in (self.held, self.read_by, self.before, self.passing):
            held.pop(key, None)


NONE_YET = object()
"""What Behind.get gives for an answer it has none of yet, where the caller gives no default."""
ASKS_AT_ONCE = 8
"""Child processes Behind runs at once: a hub's first read asks for every agent repo's tracker and log, and every
running session's handoffs and pane, together."""
ASK_WAIT = 120.0
"""Seconds a child process Behind runs has to answer, before its key's answer counts as failed rather than stale for
good: git's log of a repo of tens of thousands of commits takes a few."""
RETRY_FIRST, RETRY_LAST = 3.0, 300.0
"""Seconds until an ask that failed is asked again for the same stamp, doubling at each failure from the first to the
last: a failure no file tells the end of, such as a timeout under load or a ticket caught mid-write."""


class Behind:
    """The answers reads take from child processes (`tracker data`, git, tmux), each given as it was last asked, and
    asked again in a thread of its own once the stamp of what it is asked from changes: no read waits on one, nor on
    another read's. An answer that comes in changed is heard by the disk watch as a change on disk is (Watch.drain),
    by every reader that asked for it. An ask that fails leaves the answer before it standing, and is asked again once
    its stamp changes or its retry comes (RETRY_FIRST); a stamp of None is asked again at every get, in turn. One ask
    per key runs at a time, and of the gets that come while it runs, the last is asked next; an answer that comes in
    after a later ask's is dropped. Why a key's asks fail, and the end of it, is heard as a changed answer is. Every table changes under `lock`."""

    def __init__(self, disk: "Disk"):
        self.disk = disk
        self.lock = threading.Condition()
        self.answers: dict = {}  # key -> (stamp, answer)
        self.failed: dict = {}  # key -> (the stamp its last ask failed at, when it is asked again, the wait before that, why)
        self.order: dict = {}  # key -> the number of the ask the held answer or failure came from
        self.asking: dict = {}  # key -> the stamp of the ask under way
        self.next: dict = {}  # key -> (stamp, ask) got while one was under way
        self.changed: set = set()  # keys whose answer came in changed since the disk watch last took them
        self.asked: set = set()  # keys got since the last prune
        self.count = itertools.count()
        self.wake = os.eventfd(0, os.EFD_NONBLOCK | os.EFD_CLOEXEC)  # readable once `changed` holds a key
        self.slots = threading.BoundedSemaphore(ASKS_AT_ONCE)
        self.waits = False
        """Each get waits on its answer, as an action does: set by a test's world, whose checks read right after a
        write."""

    def get(self, key, stamp, ask, default=None, wait: bool = False):
        """ask()'s answer for `stamp`: the one it last gave, `default` where it gave none yet, and asked in the
        background unless that one was for `stamp`. With `wait`, asked here, or the ask for `stamp` under way waited
        on, and given whatever it gave."""
        self.disk.watch.used(("behind", key))
        with self.lock:
            self.asked.add(key)
            held = self.answers.get(key)
            if held and stamp is not None and held[0] == stamp and self.failed.pop(key, None):  # what failed was an ask for another
                self.tell(key)
            if stamp is not None and (held and held[0] == stamp or self.retry_waits(key, stamp)):
                return held[1] if held else default
            self.disk.looking.passing = True  # until the answer for `stamp` is in, or its failure
            if not (wait or self.waits):
                if not held:
                    self.disk.looking.unanswered = True
                if key not in self.asking:
                    self.start(key, stamp, ask)
                elif self.asking[key] != stamp or stamp is None:
                    self.next[key] = stamp, ask
                else:  # the one under way is the newest again
                    self.next.pop(key, None)
                return held[1] if held else default
            if stamp is not None and self.asking.get(key) == stamp:
                self.lock.wait_for(lambda: self.asking.get(key) != stamp)
                return self.answers[key][1] if key in self.answers else default
            n = next(self.count)
        self.answer(key, stamp, ask, n, tell=False)  # the stamp moved with a file the disk watch hears of for every reader
        with self.lock:
            return self.answers[key][1] if key in self.answers else default

    def retry_waits(self, key, stamp) -> bool:
        """Whether the last ask for `stamp` failed and its retry has not come, which the read under way is told."""
        failed = self.failed.get(key)
        if not failed or failed[0] != stamp:
            return False
        self.disk.looked_until(failed[1])
        return self.disk.clock.time() < failed[1]

    def peek(self, key):
        """The stamp and the answer held for `key`, None where there is none."""
        with self.lock:
            return self.answers.get(key)

    def failure(self, key) -> str | None:
        """Why the last ask of `key` failed; None where it gave an answer, or none has ended yet."""
        with self.lock:
            return self.failed[key][3] if key in self.failed else None

    def start(self, key, stamp, ask) -> None:
        self.asking[key] = stamp
        threading.Thread(target=self.run, args=(key, stamp, ask, next(self.count)), daemon=True).start()

    def run(self, key, stamp, ask, n) -> None:
        with self.slots:
            self.answer(key, stamp, ask, n)
        with self.lock:
            del self.asking[key]
            if (queued := self.next.pop(key, None)) and (queued[0] != stamp or stamp is None):
                self.start(key, *queued)
            self.lock.notify_all()

    def answer(self, key, stamp, ask, n, tell: bool = True) -> None:
        """Ask, and keep what it gives unless a later ask's answer came in first, a failure said once for each stamp it
        fails at; `tell` the disk watch where the answer changed."""
        try:
            got, failure = ask(), None
        except Exception as e:  # what it read changing under it, or a refusal: the answer before stands
            got, failure = None, e
        with self.lock:
            if self.order.get(key, -1) > n:
                return
            self.order[key] = n
            before = self.failed.pop(key, None)
            if failure is not None:
                again = before is not None and before[0] == stamp
                wait = min(2 * before[2], RETRY_LAST) if again else RETRY_FIRST
                self.failed[key] = stamp, self.disk.clock.time() + wait, wait, str(failure)
                changed = False
            else:
                held = self.answers.get(key)
                same = held is not None and held[1] == got  # the same answer, as the readers that kept it have it
                self.answers[key] = stamp, held[1] if same else got
                changed = tell and not same
            if changed or (before and before[3]) != (None if failure is None else str(failure)):
                self.tell(key)
        if failure is not None and not again:
            print(f"{' '.join(map(str, key))}: {failure}", file=sys.stderr, flush=True)

    def tell(self, key) -> None:
        self.changed.add(key)
        os.eventfd_write(self.wake, 1)

    def take(self) -> set:
        """The keys whose answer came in changed since the last take."""
        with self.lock:
            try:
                os.eventfd_read(self.wake)
            except BlockingIOError:
                pass
            taken, self.changed = self.changed, set()
            return taken

    def settled(self, within: float | None = None) -> None:
        """Wait until no ask is under way, at most `within` seconds."""
        with self.lock:
            self.lock.wait_for(lambda: not self.asking, within)

    def prune(self) -> set:
        """Let go of the answers no get asked for since the last prune, and return their keys: a read of every unit asks
        for all the hub still uses."""
        with self.lock:
            gone = {k for k in self.answers.keys() | self.failed.keys() if k not in self.asked and k not in self.asking}
            for key in gone:
                self.answers.pop(key, None)
                self.failed.pop(key, None)
                self.order.pop(key, None)
                self.disk.watch.users.pop(("behind", key), None)
            self.asked = set()
            return gone


IN_MODIFY, IN_ATTRIB, IN_CLOSE_WRITE, IN_MOVED_FROM, IN_MOVED_TO, IN_CREATE, IN_DELETE = 0x2, 0x4, 0x8, 0x40, 0x80, 0x100, 0x200
IN_DELETE_SELF, IN_MOVE_SELF, IN_UNMOUNT, IN_Q_OVERFLOW, IN_IGNORED, IN_ONLYDIR, IN_ISDIR = (
    0x400, 0x800, 0x2000, 0x4000, 0x8000, 0x1000000, 0x40000000)
NAMED = IN_CREATE | IN_DELETE | IN_MOVED_FROM | IN_MOVED_TO
"""A name came or went."""
GONE = IN_DELETE_SELF | IN_MOVE_SELF | IN_UNMOUNT | IN_IGNORED
"""The watched directory itself went."""


class Inotify:
    """The kernel's notices of the changes in some directories (inotify(7)), through libc's calls."""

    def __init__(self):
        self.libc = ctypes.CDLL(None, use_errno=True)
        self.fd = self.call(self.libc.inotify_init1, os.O_NONBLOCK | os.O_CLOEXEC)

    def call(self, function, *args) -> int:
        if (answer := function(*args)) < 0:
            raise OSError(ctypes.get_errno(), os.strerror(ctypes.get_errno()))
        return answer

    def add(self, directory: str, mask: int = NAMED | IN_MODIFY | IN_ATTRIB | IN_DELETE_SELF | IN_MOVE_SELF) -> int:
        """The watch on the directory, the one it already has where it has one under any name."""
        return self.call(self.libc.inotify_add_watch, self.fd, os.fsencode(directory), mask | IN_ONLYDIR)

    def remove(self, wd: int) -> None:
        self.libc.inotify_rm_watch(self.fd, wd)  # one the kernel has dropped already answers EINVAL

    def read(self) -> list[tuple[int, int, str]]:
        """The notices waiting, each (watch, what happened, the name in its directory it happened to)."""
        notices = []
        while True:
            try:
                data = os.read(self.fd, 1 << 16)
            except BlockingIOError:
                return notices
            at = 0
            while at < len(data):
                wd, mask, _, size = struct.unpack_from("iIII", data, at)
                notices.append((wd, mask, os.fsdecode(data[at + 16:at + 16 + size].rstrip(b"\0"))))
                at += 16 + size


class Watch:
    """The disk watch. Every read of a unit, and of what the units share, notes what it looked at (Looks); the kernel
    is asked about the directories those files sit in, or the nearest that is there, and a reader is read again only
    once a notice names one of its files, a session's process exits (pidfd), or what it read off the clock goes stale.
    Its tables change under `Disk.reading` alone."""

    def __init__(self, disk: "Disk"):
        self.disk = disk
        self.on, self.notices = False, None
        self.wds: dict[str, int] = {}
        self.dirs: dict[int, set[str]] = {}  # one directory under two names has one watch
        self.names: dict[str, dict[str, set]] = {}  # directory -> name -> its readers
        self.patterns: dict[str, dict[str, set]] = {}  # directory -> pattern -> readers of the names matching it
        self.held: dict[object, frozenset[tuple[str, str, bool]]] = {}  # reader -> (directory, name, a pattern)
        self.users: dict[object, set] = {}  # a reader of what units share (once) -> the readers that asked for it
        self.seen: dict[object, tuple] = {}  # reader -> its Looks.seen as watched, and `named` then where one climbed
        self.named = 0  # the names that came or went that a look watched from a directory above it waits on
        self.until: dict[object, float] = {}  # reader -> when what it read off the clock goes stale (time.time())
        self.pids: dict[object, dict[int, int]] = {}  # reader -> a pidfd for each process it read running, readable at exit
        self.dirty, self.whole = set(), True  # the readers to read again; all of them
        self.fresh: set[str] = set()  # watched since the read began, and so its readers are read once more
        self.since, self.last, self.failing = None, -math.inf, frozenset()  # first change untold, last round
        self.reads = self.told = 0  # the reads that read anything again; how many the listeners were told of
        self.checked, self.checking = time.monotonic(), False  # the last read of every unit that a change unheard of shows in; one due
        self.told_apart: dict[object, threading.Event] = {}  # reader -> what it is told by (apart)
        self.looked_apart: dict[object, Callable[[], object]] = {}  # reader -> what looks at its files, from the start on
        self.wake = os.eventfd(0, os.EFD_NONBLOCK | os.EFD_CLOEXEC)  # readable once a caller asks for a round without taking `reading`
        self.ask_lock = threading.Lock()
        self.asked = threading.Event()
        self.asked_readers: set = set()
        self.wanted = False

    def __del__(self) -> None:
        if (wake := getattr(self, "wake", None)) is not None:
            try:
                os.close(wake)
            except OSError:
                pass

    def ask(self, *readers) -> None:
        """Wake the disk watch for a round without taking `Disk.reading`, marking `readers` due where any are named."""
        with self.ask_lock:
            self.asked_readers.update(readers)
            self.asked.set()
        try:
            os.eventfd_write(self.wake, 1)
        except OSError:
            pass

    def take_ask(self) -> tuple[bool, set]:
        """Drain the wake descriptor and return whether a round was asked for and any readers marked due."""
        try:
            os.eventfd_read(self.wake)
        except (BlockingIOError, OSError):
            pass
        with self.ask_lock:
            asked = self.asked.is_set()
            self.asked.clear()
            readers, self.asked_readers = self.asked_readers, set()
        return asked, readers

    def is_due(self, reader) -> bool:
        """Whether `reader` is known to be due for the next read, without taking `Disk.reading`."""
        with self.ask_lock:
            if reader in self.asked_readers:
                return True
        return self.on and (self.whole or reader in self.dirty)

    def has_pending(self) -> bool:
        """Whether disk notices, behind answers, or dirty readers wait for a read, without taking `Disk.reading`."""
        with self.ask_lock:
            if self.asked_readers:
                return True
        if not self.on or (notices := self.notices) is None:
            return False
        if self.whole or self.dirty:
            return True
        waiting = select.poll()
        try:
            waiting.register(notices.fd, select.POLLIN)
            waiting.register(self.disk.behind.wake, select.POLLIN)
            return bool(waiting.poll(0))
        except OSError:
            return False

    def start(self) -> bool:
        """Ask the kernel about the disk; where it cannot be, say why (off)."""
        try:
            self.notices, self.on = Inotify(), True
        except OSError as e:
            self.off(f"inotify: {e}")
        for reader, look in self.looked_apart.items():
            self.read(reader, look)
        return self.on

    def apart(self, reader, look: Callable[[], object] | None = None) -> threading.Event:
        """`reader` is read by something other than the reads of the hub, which waits on the event given here: set once a
        file `reader` was read from changed, or a notice was lost, or the watch is off. With `look`, its files are listened
        to from the watch's start, as `look` looks at them."""
        self.told_apart[reader] = threading.Event()
        if look:
            self.looked_apart[reader] = look
        return self.told_apart[reader]

    def tell_apart(self, readers: set) -> set:
        """Those of the readers that the reads of the hub read, the others told."""
        for reader in readers & self.told_apart.keys():
            self.told_apart[reader].set()
        return readers - self.told_apart.keys()

    def off(self, why: str) -> None:
        """Read the disk every PACE for the rest of the hub's life, saying why."""
        pidfds = [fd for fds in self.pids.values() for fd in fds.values()]
        for fd in [*pidfds, *([self.notices.fd] if self.notices else [])]:
            os.close(fd)
        self.pids.clear()
        self.on, self.notices, self.whole = False, None, True
        self.tell_apart(set(self.told_apart))
        print(f"watching the disk by reading it every {self.disk.PACE:g} s: {why}", file=sys.stderr, flush=True)

    def heard(self) -> set | None:
        """The readers to read again, as the notices since the last read say, with the users of what they share that is
        no longer what it was: None for every one."""
        if not self.on:
            self.take_ask()
            return None
        self.drain()
        self.fresh.clear()
        whole, dirty = self.whole, self.dirty
        self.whole = False
        try:
            if not whole:
                dirty = self.tell_apart(self.disk.shared.read_again(dirty))
        finally:
            self.dirty = set()
        self.settled()
        self.reads += bool(whole or dirty)
        return None if whole else dirty

    def used(self, shared) -> None:
        """The reader under way asked for what units share: read again once it changes."""
        if (reader := getattr(self.disk.looking, "reader", None)) is not None and self.on:
            self.users.setdefault(shared, set()).add(reader)

    @contextmanager
    def building(self):
        """The block builds a view of what unit_inputs has read already, and asks for what units share as no reader of it."""
        outer, self.disk.looking.reader = getattr(self.disk.looking, "reader", None), None
        try:
            yield
        finally:
            self.disk.looking.reader = outer

    def read(self, reader, read):
        """read(), listening for changes to what it looked at, as `reader`'s."""
        if not self.on:
            return read()
        outer = getattr(self.disk.looking, "reader", None), getattr(self.disk.looking, "current", None)
        self.disk.looking.reader, self.disk.looking.current = reader, (looks := Looks())
        try:
            got = read()
        finally:
            self.disk.looking.reader, self.disk.looking.current = outer
        self.keep(reader, looks)
        return got

    def settled(self) -> None:
        """A read is done: the readers of each directory first watched while it ran are read once more."""
        for d in self.fresh:
            self.dirty |= self.tell_apart(self.readers_of(d))
        self.fresh.clear()

    def keep(self, reader, looks: Looks) -> None:
        """Listen for changes to what `reader` was just read from, and for it alone. A path relative to the hub's own
        directory names no file a unit is read from. A reader read again mostly looked where it looked before, and
        its watches stand, unless a look was watched from a directory above it and the name it waits on came since."""
        if not self.on:
            return
        self.until.pop(reader, None)
        if looks.until < math.inf:
            self.until[reader] = looks.until
        seen = frozenset(looks.seen)
        if (kept := self.seen.get(reader)) and kept[0] == seen and kept[1] in (None, self.named):
            return
        new, climbed = set(), False
        try:
            for path, names in seen:
                if os.path.isabs(path) and (heard := self.listen(path, names)):
                    new.add(heard)
                    climbed |= heard[0] != (path if names is not None else os.path.dirname(path))
        except OSError as e:
            return self.off(f"ran out of watches ({e})")
        for d, name, pattern in self.held.get(reader, frozenset()) - new:
            (table := self.patterns if pattern else self.names)[d][name].discard(reader)
            if not table[d][name]:
                del table[d][name]
            if not (self.names.get(d) or self.patterns.get(d)):
                self.forget(self.wds.get(d), d)
        for d, name, pattern in new - self.held.get(reader, frozenset()):
            (self.patterns if pattern else self.names).setdefault(d, {}).setdefault(name, set()).add(reader)
        self.held[reader] = frozenset(new)
        self.seen[reader] = seen, self.named if climbed else None

    def drop(self, reader) -> None:
        """Listen for nothing of `reader`'s, which is gone."""
        self.keep(reader, Looks())
        self.held.pop(reader, None)
        self.seen.pop(reader, None)
        self.users.pop(reader, None)
        if type(reader) is tuple and reader[0] == "shared":
            self.disk.shared.drop(reader[1])
        for users in self.users.values():
            users.discard(reader)
        self.dirty.discard(reader)

    def listen(self, path: str, names: str | None) -> tuple[str, str, bool] | None:
        """Watch what a look was of: the directory a name sits in or a listing lists, or, where it is not there, the
        nearest directory above it for the name that is missing. None for one this user may not read, and for a path no
        file can be at: a name in it too long, or a link in it to itself."""
        d, name, pattern = (path, names, True) if names is not None else (*os.path.split(path), False)
        while d not in self.wds:
            try:
                wd = self.notices.add(d)
            except OSError as e:
                if e.errno in (errno.EACCES, errno.ENAMETOOLONG, errno.ELOOP):
                    return None
                if e.errno not in (errno.ENOENT, errno.ENOTDIR) or os.path.dirname(d) == d:
                    raise
                d, name, pattern = os.path.dirname(d), os.path.basename(d), False
                continue
            self.wds[d] = wd
            self.dirs.setdefault(wd, set()).add(d)
            self.fresh.add(d)
        return d, name, pattern

    def readers_of(self, d: str) -> set:
        return {r for table in (self.names, self.patterns) for readers in table.get(d, {}).values() for r in readers}

    def forget(self, wd: int | None, d: str, remove: bool = True) -> None:
        """The directory is no longer the one the watch is on, or no longer listened to."""
        if wd is not None and d in self.dirs.get(wd, ()):
            self.wds.pop(d)
            self.dirs[wd].discard(d)
            if not self.dirs[wd]:
                del self.dirs[wd]
                if remove:
                    self.notices.remove(wd)

    def processes(self, reader, pids: set[int]) -> None:
        """Hear each of these processes exit, and read `reader` again then: a session's, which leaves its registry file
        behind, and a job's runner killed before it wrote its status file."""
        held = self.pids.setdefault(reader, {})
        pids = pids if self.on else set()
        for pid in held.keys() - pids:
            os.close(held.pop(pid))
        for pid in pids - held.keys():
            try:
                held[pid] = os.pidfd_open(pid)
            except ProcessLookupError:  # exited since it was read
                self.dirty.add(reader)
            except (OSError, AttributeError) as e:  # AttributeError: a Python built without it (uv's 3.14.3)
                return self.off(f"pidfd: {e}")

    def drain(self, at: float | None = None) -> None:
        """Take the kernel's notices, the processes that exited, what went stale by the clock, the answers of child
        processes that came in changed (Behind), and any readers marked due by writes: who read what they name is read
        again, and every reader once a notice was lost (IN_Q_OVERFLOW)."""
        asked, readers = self.take_ask()
        if asked:
            self.wanted = True
            self.told = min(self.told, self.reads - 1)
        self.dirty |= readers | {("behind", key) for key in self.disk.behind.take()}
        for wd, mask, name in self.notices.read() if self.on else ():
            self.whole |= bool(mask & IN_Q_OVERFLOW)
            if mask & IN_Q_OVERFLOW:
                self.tell_apart(set(self.told_apart))
            for d in list(self.dirs.get(wd, ())):
                if mask & GONE:  # deleted, or moved with its watch: what is at the path later is watched anew
                    self.dirty |= (readers := self.readers_of(d))
                    for reader in readers:
                        self.seen.pop(reader, None)
                    self.forget(wd, d, remove=not mask & IN_IGNORED)
                    continue
                self.dirty |= (named := self.names.get(d, {}).get(name, set()))
                self.named += bool(named and mask & NAMED)
                for pattern, readers in self.patterns.get(d, {}).items() if mask & NAMED else ():
                    if self.matches(d, name, mask, pattern):
                        self.dirty |= readers
        for reader, held in self.pids.items():
            exits = select.poll()
            for fd in held.values():
                exits.register(fd, select.POLLIN)
            if held and exits.poll(0):
                self.dirty.add(reader)
        for reader in [r for r, at in self.until.items() if at <= self.disk.clock.time()]:
            self.dirty.add(reader)
            del self.until[reader]
        self.dirty = self.tell_apart(self.dirty)
        if (self.dirty or self.whole or self.wanted) and self.since is None:
            self.since = time.monotonic() if at is None else at

    def matches(self, d: str, name: str, mask: int, pattern: str) -> bool:
        """A name that came or went is one a listing by `pattern` lists. A pattern `<names>/<next>` lists the
        directories alone, as the listing goes on into them for `next`: one made that holds no `next` (a lock directory) is none, and one that goes takes its own watches' notices with it. A link to a
        directory is one, as the listing takes it."""
        names, slash, after = pattern.partition("/")
        if slash:
            if not mask & (IN_CREATE | IN_MOVED_TO) or not os.path.isdir(made := os.path.join(d, name)):
                return False
            if after and not self.disk.wildcard.search(after) and not os.path.exists(os.path.join(made, after)):
                return False
        return fnmatch.fnmatchcase(name, names)

    def due(self) -> float | None:
        """When the next round is to read the hub, by time.monotonic(): SETTLE after the first change the listeners
        were not told of, a read by the tab's own request included, and PACE after the round before at the soonest.
        None where nothing waits."""
        if not (self.dirty or self.whole or self.wanted or self.reads > self.told):
            return None
        self.since = time.monotonic() if self.since is None else self.since
        return max(self.since + self.disk.SETTLE, self.last + self.disk.PACE)

    def wait(self, timeout: float) -> bool:
        """Wait at most `timeout` seconds for the kernel's notices, an answer of a child process (Behind), or a wake from
        a reader (ask); True where some are waiting. poll(), since select() refuses a descriptor past 1023."""
        notices, waiting = self.notices, select.poll()
        if notices is None:  # a read turned the watch off meanwhile
            return False
        waiting.register(notices.fd, select.POLLIN)
        waiting.register(self.disk.behind.wake, select.POLLIN)
        waiting.register(self.wake, select.POLLIN)
        return bool(waiting.poll(math.ceil(timeout * 1000)))


def refusal(command: str, run=subprocess.run) -> str | None:
    """Runs a command that starts something and returns at once: why it did not, or None once it did."""
    try:
        ran = run(shlex.split(command), capture_output=True, text=True, timeout=ASK_WAIT, check=False)
    except (OSError, subprocess.TimeoutExpired) as e:
        return str(e)
    return ran.stderr.strip()[-300:] if ran.returncode else None


def still_runs(process: dict) -> bool:
    """Whether the process a state file names, by its "pid" and "started", its start time in /proc, runs: neither gone, nor dead
    and not yet reaped, nor another one under its pid."""
    try:
        said = Path(f"/proc/{process['pid']}/stat").read_text().rsplit(")", 1)[1].split()
    except OSError:
        return False
    return said[0] != "Z" and said[19] == process["started"]
