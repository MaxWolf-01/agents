#!/usr/bin/env python3
"""Cuts two programs that work through `unfinished`, and every call of it, at each change they make to the disk, and says what was lost or done twice.

    cut_checks.py cuts [<case>...]
                                one real run is recorded by strace; the disk is rebuilt as it stood at each system call that
                                changed it, once as a kill leaves it (all that was written is there) and once as a power
                                cut of one machine may (what no fsync had returned for is there, or not, or in part);
                                then the real programs go on from that disk, and what came of it is judged.
    cut_checks.py cuts --twice [<case>...]
                                the same after a kill: the recovery from each disk that a kill leaves is recorded as well, and
                                the power goes at each moment of it.
    cut_checks.py cut <case> <n> [--power [<machine>]]
                                one of those, shown: the disk, what is unfinished, and what the recovery does.
    cut_checks.py live [--jobs N] [--seconds S]
                                two watches run, jobs are started, and processes of them are killed at random moments.

The cases, in cases/: job-end, the end of a job on pc whose session is on the laptop, and hv-wait, a timer and a wait for a command.
Two are of a session's mail as the mailbox's own code carries it: mail, where a job's reminders and its end, a message and a letter reach a session on pc, and mail-moves,
where the session is taken over by the laptop meanwhile.
Two more take every call of the module in turn, each on the disk once it has returned: calls, and damaged, where the database is damaged
between them. `calls-normal` is calls with `synchronous=NORMAL`, and has to go wrong, which shows that the check finds what it is for.
A power cut is the strictest reading of POSIX: any part of what was not synced may be missing. ext4 keeps more than that.
"""
import argparse
import contextlib
import json
import os
import random
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from itertools import combinations
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import unfinished as module  # noqa: E402
from unfinished import States, Unfinished, Work  # noqa: E402

START = 1_800_000_000
MACHINES = ("pc", "laptop")
MEMORY = "/dev/shm" if Path("/dev/shm").is_dir() else None  # what is cut is rebuilt from the calls, so no fsync has to reach a disk
WORKERS = int(os.environ.get("MOST_JOBS") or 0) or max(2, (os.cpu_count() or 4) - 2)  # MOST_JOBS: the most a test run starts (Makefile)
PROGRAMS = {
    "job-end": """unfinished() { command unfinished "$@" || return; [ "$1" != put ] || echo "$2" >> "$WORLD/returned"; }; export -f unfinished
                  on pc job-end run build y4t9@laptop 'echo ran >> "$WORLD/effects"'
                  on laptop session y4t9""",
    "hv-wait": """on pc hv-wait.ts timer lunch 3600 'look at the queue'; echo wait:lunch >> "$WORLD/returned"
                  on pc hv-wait.ts on build 'merge it' echo 'Job build ended: exit 0.'; echo wait:build >> "$WORLD/returned"
                  on pc unfinished go
                  UNFINISHED_NOW=$((UNFINISHED_NOW + 3700)) on pc unfinished go
                  on pc session hypervisor""",
    "mail": """echo mail:j1 >> "$WORLD/returned"
               on pc mail tells j1:remind:600; on pc mail tells j1:remind:1200
               on pc mail tells m1; echo mail:m1 >> "$WORLD/returned"
               on pc mail tells letter-1 --letter; echo mail:letter-1 >> "$WORLD/returned"
               on pc mail session""",
    "mail-moves": """echo mail:j1 >> "$WORLD/returned"
                     on pc mail tells letter-1 --letter; echo mail:letter-1 >> "$WORLD/returned"
                     on pc mail gives
                     on pc mail tells m1; echo mail:m1 >> "$WORLD/returned"
                     on pc mail links
                     on laptop mail session""",
}
STANDS = {"mail": "on pc mail stands 0", "mail-moves": "on pc mail stands 0; on laptop mail stands 1"}  # what is there before a run
AGAIN = {"job-end": ["on laptop session y4t9"], "hv-wait": ["on pc session hypervisor"], "mail": ["on pc mail session"],
         "mail-moves": ["on pc mail back pc gives pc links laptop session"]}  # what goes on by itself once the machines are back
CALLS = ("calls", "damaged", "calls-normal")
SESSIONS = {"job-end": ("laptop", "y4t9"), "hv-wait": ("pc", "hypervisor"), "mail": ("pc", "ctx-1111"), "mail-moves": ("laptop", "ctx-1111")}
CHANGES = "openat,write,pwrite64,writev,pwritev,ftruncate,fallocate,fsync,fdatasync,rename,renameat,renameat2,unlink,unlinkat,mkdir,mkdirat,rmdir,link,linkat,copy_file_range"


def environment(world: Path, now: float | None = START) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith("UNFINISHED_")}
    return {**env, "WORLD": str(world), "PATH": f"{HERE.parent}/bin:{HERE}/cases:{env['PATH']}",
            **({"UNFINISHED_NOW": str(now)} if now else {})}


def new_world() -> Path:
    world = Path(tempfile.mkdtemp(prefix="unfinished-", dir=MEMORY))
    for machine in MACHINES:
        (world / machine).mkdir()
    return world


# --- a run as the changes it made to the disk


def recorded(case: str) -> tuple[list[tuple], int]:
    """And how many of them had been made before the run."""
    world = new_world()
    subprocess.run(["bash", "-c", STANDS.get(case, "")], env=environment(world), check=True, stdout=subprocess.DEVNULL)
    stood = standing(world)
    return numbered(stood + traced(world, ["bash", "-c", PROGRAMS.get(case, f"on pc python3 {HERE / 'cut_checks.py'} _calls {case}")])), len(stood)


def standing(world: Path) -> list[tuple]:
    """What is there, as changes that are all on the disk."""
    places = sorted(world.rglob("*"))
    made = [op for path in places if (at := str(path.relative_to(world))) not in MACHINES
            for op in ([("mkdir", at)] if path.is_dir() else [("create", at), ("write", at, 0, path.read_bytes()), ("sync", at)])]
    return made and made + [("sync", str(path.relative_to(world))) for path in places if path.is_dir()]


def traced(world: Path, command: list) -> list[tuple]:
    sizes = {str(file.relative_to(world)): file.stat().st_size for file in world.rglob("*") if file.is_file()}
    try:
        subprocess.run(["strace", "-f", "-y", "-xx", "-s", "10000000", "--seccomp-bpf", "-e", f"trace={CHANGES}", "-o", world / "trace", *command],
                       env=environment(world), check=True, stdout=subprocess.DEVNULL)
        return changes((world / "trace").read_text(), str(world), sizes)
    finally:
        shutil.rmtree(world)


def changes(trace: str, world: str, there: dict[str, int]) -> list[tuple]:
    """In the order they returned: (create|write|cut|sync|syncdir|rename|unlink|mkdir, path, ...), paths relative to the world."""
    text = lambda hexed: bytes.fromhex(hexed.replace("\\x", ""))
    begun, ops, sizes = {}, [], defaultdict(int, there)
    for line in trace.splitlines():
        pid, _, call = line.partition(" ")
        call = call.strip()
        if call.endswith("<unfinished ...>"):
            begun[pid] = call.removesuffix("<unfinished ...>")
            continue
        if resumed := re.match(r"<\.\.\. \w+ resumed>(.*)", call):
            call = begun.pop(pid) + resumed[1]
        if not (parts := re.match(r"(\w+)\((.*)\)\s+= (-?\d+)(?:<(.*?)>)?", call)) or parts[3].startswith("-"):
            continue
        name, args, gave, opened = parts.groups()
        # Each path from the directory it is relative to, where one is given.
        paths = [os.path.join(text(base).decode(), text(one).decode()) for base, one in re.findall(r'(?:(?:AT_FDCWD|\d+)<((?:\\x..)*)>, )?"((?:\\x..)*)"', args)] if not name.endswith(("write64", "write", "writev", "pwritev")) else []
        on = re.match(r"\d+<((?:\\x..)*)>", args)
        on = text(on[1]).decode() if on else None
        inside = lambda path: path[len(world) + 1:] if path and path.startswith(world + "/") else None
        if name == "openat":
            path = inside(text(opened).decode())
            if path and "O_CREAT" in args and path not in sizes:
                ops.append(("create", path))
                sizes[path] = 0
            if path and "O_TRUNC" in args and sizes[path]:
                ops.append(("cut", path, 0))
                sizes[path] = 0
        elif name in ("write", "pwrite64"):
            if path := inside(on):
                data, rest = re.match(r'\S+, "((?:\\x..)*)"(.*)', args).groups()
                data = text(data)[:int(gave)]
                at = int(rest.split(",")[2]) if name == "pwrite64" else sizes[path]
                ops.append(("write", path, at, data))
                sizes[path] = max(sizes[path], at + len(data))
        elif name == "ftruncate":
            if path := inside(on):
                size = int(args.rpartition(",")[2])
                ops.append(("cut", path, size))
                sizes[path] = size
        elif name in ("fsync", "fdatasync"):
            if on == world or (path := inside(on)):
                ops.append(("sync", "." if on == world else path))
        elif name.startswith("rename"):
            old, new = map(inside, paths)
            if old and new:
                ops.append(("rename", old, new))
                for path in [one for one in sizes if one == old or one.startswith(f"{old}/")]:
                    sizes[new + path[len(old):]] = sizes.pop(path)
        elif name == "rmdir" or "AT_REMOVEDIR" in args:
            if path := inside(paths[0]):
                ops.append(("rmdir", path))
        elif name.startswith("unlink"):
            if path := inside(paths[0]):
                ops.append(("unlink", path))
                sizes.pop(path, None)
        elif name.startswith("mkdir"):
            if path := inside(paths[0]):
                ops.append(("mkdir", path))
        elif inside(on) or any(map(inside, paths)):
            raise AssertionError(f"a change this check does not know: {name} {paths or on}")
    return [op for op in ops if not (op[0] == "create" and op[1].endswith("trace"))]


class Disk:
    """What stands on it after some of the changes. A file is known by its number, so that a rename moves it."""

    def __init__(self):
        self.files: dict[str, int] = {}
        self.data: dict[int, bytearray] = {}
        self.dirs: set[str] = set()


def numbered(ops: list[tuple]) -> list[tuple]:
    """The changes, each with the number of the file it is about before it."""
    at, count, out = {}, 0, []
    for op in ops:
        kind, path = op[:2]
        if kind == "create" or (kind in ("write", "cut") and path not in at):
            count += 1
            at[path] = count
        number = at.get(path)
        if kind == "rename":
            for one in [one for one in at if one == path or one.startswith(f"{path}/")]:
                at[op[2] + one[len(path):]] = at.pop(one)
        elif kind == "unlink":
            at.pop(path, None)
        out.append((number, *op))
    return out


def rebuilt(ops: list[tuple]) -> Disk:
    disk = Disk()
    for number, kind, path, *rest in ops:
        if kind == "create":
            disk.files[path] = number
            disk.data.setdefault(number, bytearray())
        elif kind == "write":
            at, data = rest
            file = disk.data.setdefault(number, bytearray())
            file.extend(bytes(max(0, at + len(data) - len(file))))
            file[at:at + len(data)] = data
        elif kind == "cut":
            file = disk.data.setdefault(number, bytearray())
            file[:] = file[:rest[0]].ljust(rest[0], b"\0")
        elif kind == "rename":
            if number is None:  # a directory, with all that is in it
                within = lambda one: one == path or one.startswith(f"{path}/")
                disk.files = {rest[0] + one[len(path):] if within(one) else one: its for one, its in disk.files.items()}
                disk.dirs = {rest[0] + one[len(path):] if within(one) else one for one in disk.dirs}
            else:
                disk.files.pop(path, None)
                disk.files[rest[0]] = number
                disk.data.setdefault(number, bytearray())
        elif kind == "unlink":
            disk.files.pop(path, None)
        elif kind == "mkdir":
            disk.dirs.add(path)
        elif kind == "rmdir":
            disk.dirs.discard(path)
    return disk


def unsynced(ops: list[tuple], machine: str) -> list[int]:
    """Which of the changes a power cut of that machine may take."""
    waiting: dict[int, tuple] = {}
    for i, (number, kind, path, *rest) in enumerate(ops):
        if kind == "sync":
            for j, (its, how, where, *to) in list(waiting.items()):
                entry = how in ("create", "rename", "unlink", "mkdir", "rmdir")
                if (number is not None and its == number and not entry) or (entry and path in {os.path.dirname(one) or "." for one in (where, *to) if isinstance(one, str)}):
                    del waiting[j]
        elif path.startswith(machine + "/"):
            waiting[i] = (number, kind, path, *rest)
    return list(waiting)


def torn(op: tuple) -> tuple:
    number, kind, path, at, data = op
    return number, kind, path, at, data[:len(data) // 2]


def known(disk: Disk) -> tuple:
    """What tells one disk from another."""
    return tuple(sorted((path, bytes(disk.data[number])) for path, number in disk.files.items())), tuple(sorted(disk.dirs))


def cuts(ops: list[tuple], since: int) -> dict[tuple, tuple[int, str, list[tuple]]]:
    """Every different disk a cut can leave from the `since`th change on: (after how many, what was cut, the changes that are there)."""
    found: dict[tuple, tuple] = {}

    def add(n: int, what: str, there: list[tuple]) -> None:
        found.setdefault((known(rebuilt(there)), started_anew(there, what)), (n, what, there))

    for n in range(since, len(ops) + 1):
        done = ops[:n]
        add(n, "kill", done)
        for machine in MACHINES:
            may_go = unsynced(done, machine)
            if len(may_go) <= 6:
                gone = [set(some) for size in range(1, len(may_go) + 1) for some in combinations(may_go, size)]
            else:
                gone = [set(may_go), *({one} for one in may_go), *(set(may_go) - {one} for one in may_go), *(set(may_go[i:]) for i in range(1, len(may_go)))]
            for some in gone:
                add(n, f"power {machine}", [op for i, op in enumerate(done) if i not in some])
            for i in may_go:
                if done[i][1] == "write" and len(done[i][4]) > 1:
                    add(n, f"power {machine}", [torn(op) if j == i else op for j, op in enumerate(done)])
    return found


def started_anew(there: list[tuple], what: str) -> str | None:
    """The machine that lost its power, where a program asks for that."""
    machine = what.rpartition(" ")[2]
    return machine if "power" in what and any(op[2].startswith(f"{machine}/.local/state/mx/") for op in there) else None


def written(disk: Disk) -> Path:
    world = new_world()
    for path in sorted(disk.dirs):
        if (world / path).parent.is_dir():  # an entry of a directory that is itself gone
            (world / path).mkdir(exist_ok=True)
    for path, number in disk.files.items():
        if (world / path).parent.is_dir():
            (world / path).write_bytes(disk.data[number])
    return world


def killed_then_cut(case: str, ops: list[tuple], n: int) -> list[tuple]:
    """A kill after n changes, and a power cut that takes all it may at each moment of what goes on from there."""
    raw = [op[1:] for op in ops[:n]]
    then = raw + traced(written(rebuilt(ops[:n])), [sys.executable, __file__, "_recover", case])
    then, found = numbered(then), {}
    for m in range(n, len(then) + 1):
        for machine in MACHINES:
            if m > n and then[m - 1][1] != "sync" and then[m - 1][2].startswith(f"{machine}/"):
                continue  # what is not forced to the disk yet is taken again, so the disk is the one before
            gone = set(unsynced(then[:m], machine))
            there = [op for i, op in enumerate(then[:m]) if i not in gone]
            found.setdefault((known(rebuilt(there)), started_anew(there, f"power {machine}")), (case, n, f"kill, then power {machine}", there, must(then[:m]), []))
    return list(found.values())


# --- what came of it


def recovered(world: Path, case: str, say=lambda *_: None) -> dict:
    """Both machines come back, and the session is prompted from time to time, until nothing goes on any more."""
    machine, session = SESSIONS[case]
    errors = []
    works = every(world)
    for hours in range(0, 40, 3):
        env = environment(world, START + hours * 3600)
        commands = [["on", name, "unfinished", "go"] for name, work in works if work["go"]] + [one.split() for one in AGAIN[case]]
        for command in [one for i, one in enumerate(commands) if one not in commands[:i]]:
            done = subprocess.run(command, env=env, capture_output=True, text=True, timeout=120)
            errors += done.stderr.strip().splitlines()[-1:] if done.returncode else []
            say(hours, command, done)
        works = every(world)
        if all(work["stands"] == "set aside" for _, work in works):
            break
    transcript = next((world / machine).rglob(f"{session}.jsonl"), None)
    # What no harness forces to the disk may come back with a hole where a write is missing that another followed.
    told = [json.loads(line) for line in transcript.read_text().replace("\0", "\n").splitlines() if line.startswith("{") and line.endswith("}")] if transcript else []
    return {"told": told, "ran": (world / "effects").read_text().count("ran") if (world / "effects").exists() else 0,
            "left": [f"{work['name']} {work['stands']}: {work['why']}" for _, work in works], "errors": errors}


def every(world: Path) -> list[tuple[str, dict]]:
    """The unfinished work of both machines."""
    works = []
    for machine in MACHINES:
        try:
            works += [(machine, work) for work in Unfinished(world / machine / "unfinished").all()]
        except Exception as why:
            works.append((machine, {"name": f"the store of {machine}", "stands": "set aside", "why": repr(why), "go": []}))
    return works


def wrong(case: str, came: dict, must: set[str]) -> str | None:
    bodies = Counter(line["id"] for line in came["told"])
    if came["left"]:
        return f"left over: {came['left'][0]}"
    if twice := [name for name, times in bodies.items() if times > 1]:
        return f"told twice: {twice[0]}"
    if torn := [line["id"] for line in came["told"] if not line.get("whole", True)]:
        return f"without its file: {torn[0]}"
    if case == "job-end":
        if came["ran"] > 1:
            return "the command ran twice"
        if came["ran"] and not bodies:
            return "the job ran, and nobody was told"
        if bodies and "exit 0" in came["told"][0]["body"] and not came["ran"]:
            return "told of an end that never was"
    if lost := [name for name in must if name not in bodies]:
        return f"lost: {lost[0]}"
    return None


# --- every call in turn


def calls(case: str) -> None:
    """After each call that has returned, a line of $WORLD/returned with all that is there."""
    if case == "calls-normal":
        durable = module.connected
        module.connected = lambda *args: (db := durable(*args), db.execute("PRAGMA synchronous = NORMAL"))[0]
    unfinished, states = Unfinished(), States()
    os.environ["UNFINISHED_WORK"] = "a:1"
    held = Work(unfinished, "a:1")
    count = lambda old: {"highest": old["highest"] + 1 if old else 1}
    ruined = lambda: zeroed(unfinished.store.number_file(), 0)
    steps = [lambda: unfinished.put("a:1", {"n": 1}, ["true"]), lambda: unfinished.put("a:2", None, ["true"], START + 60), lambda: states.change("numbers", count),
             lambda: held.begin("one"), lambda: held.finish("one", "gave"), lambda: states.change("numbers", count),
             lambda: unfinished.put("a:3", {"body": "x" * 9000}), lambda: unfinished.end("a:1"), lambda: unfinished.put("a:1"), lambda: unfinished.end("a:3"), lambda: unfinished.end("a:2")]
    if case == "damaged":
        steps = [lambda: unfinished.put("a:1", {"n": 1}), lambda: unfinished.put("a:2", {"body": "x" * 9000}), lambda: states.change("numbers", count), unfinished.store.copy, ruined,
                 lambda: unfinished.put("a:3"), lambda: states.change("numbers", count), lambda: unfinished.end("a:1"), unfinished.store.copy, ruined, lambda: unfinished.end("a:2")]
    with open(Path(os.environ["WORLD"]) / "returned", "a") as file:
        for call in steps:
            call()
            file.write(json.dumps(all_there(unfinished) if call is not ruined else None) + "\n")
            file.flush()


def zeroed(file: Path, block: int) -> None:
    with file.open("r+b") as whole:
        whole.seek(block * 4096)
        whole.write(bytes(4096))


def all_there(unfinished: Unfinished) -> dict:
    return {**{name: unfinished.show(name) for name in ("a:1", "a:2", "a:3")}, "numbers": States(unfinished.at).show("numbers"),
            "unfinished": sorted(work["name"] for work in unfinished.all("a:"))}


def judged_calls(world: Path, snapshots: list[dict | None]) -> str | None:
    returned = len((world / "returned").read_text().splitlines()) if (world / "returned").exists() else 0
    known = [{"a:1": None, "a:2": None, "a:3": None, "numbers": None, "unfinished": []}]
    for one in snapshots:
        known.append(one or known[-1])
    try:
        with open(os.devnull, "w") as nowhere, contextlib.redirect_stderr(nowhere):
            found = json.loads(json.dumps(all_there(Unfinished(world / "pc/unfinished"))))
            Unfinished(world / "pc/unfinished").put("b:1")
    except Exception as why:
        return f"unreadable: {type(why).__name__}: {why}".replace(str(world), "")
    if found in known[returned:returned + 2]:
        return None
    return "a call that had returned is gone" if found in known else "a state that never was"


# --- the commands


def prepared(case: str) -> tuple[dict, list[tuple]]:
    """What a run did to the disk, and each disk to try with what judging it takes."""
    ops, since = recorded(case)
    snapshots = [json.loads(line) for line in bytes(rebuilt(ops).data[next(op[0] for op in ops if op[2] == "returned")]).splitlines()] if case in CALLS else []
    return ({"case": case, "changes": len(ops) - since, "syncs": sum(op[1] == "sync" for op in ops[since:])},
            [(case, n - since, what, there, must(ops[:n]), snapshots) for n, what, there in cuts(ops, since).values()])


def after_a_kill(case: str) -> tuple[dict, list[tuple]]:
    ops, since = recorded(case)
    kills = {known(rebuilt(ops[:n])): (case, ops, n) for n in range(since, len(ops) + 1)}
    return {"case": case}, list(kills.values())


def tried(one: tuple) -> dict:
    case, n, what, there, needed, snapshots = one
    os.environ["UNFINISHED_NOW"] = str(START)
    world = written(rebuilt(there))
    if machine := started_anew(there, what):
        (world / machine / "boot").write_text("another")
    try:
        if case in CALLS:
            return {"n": n, "what": what, "wrong": judged_calls(world, snapshots)}
        came = recovered(world, case)
        return {"n": n, "what": what, "wrong": wrong(case, came, needed), "told": [line["body"] for line in came["told"]], "ran": came["ran"]}
    finally:
        shutil.rmtree(world)


def opened(one: tuple) -> str:
    """The disk as whoever opens it first finds it, SQLite having undone what was cut off in its middle. The programs go on alike from two that
    are one here, so they do from one of them."""
    os.environ["UNFINISHED_NOW"] = str(START)
    world = written(rebuilt(one[3]))
    try:
        found = {str(file.relative_to(world)): file.read_bytes().hex() for file in world.rglob("*") if file.is_file() and "/unfinished/" not in str(file)}
        for machine in MACHINES:
            at = world / machine / "unfinished"
            found[machine] = [sorted(one.name for one in at.iterdir()), sorted(at.glob("*/placed")) != []] if at.exists() else None
            if at.exists():
                found[f"{machine} has"] = Unfinished(at).store.using(lambda db: db.execute("SELECT kind, name, record FROM records ORDER BY kind, name").fetchall())
        return json.dumps([found, started_anew(one[3], one[2]), sorted(one[4])])
    finally:
        shutil.rmtree(world)


def check(cases: list[str], twice: bool = False) -> list[dict]:
    with ProcessPoolExecutor(WORKERS) as pool:
        made = list(pool.map(after_a_kill if twice else prepared, cases))
        if twice:
            made = [(report, list({known(rebuilt(one[3])): one for some in pool.map(killed_then_cut, *zip(*kills, strict=True)) for one in some}.values())) for report, kills in made]
        found = []
        for report, disks in made:
            alike = list(pool.map(opened, disks, chunksize=20)) if report["case"] in PROGRAMS else range(len(disks))
            one_of = dict(zip(alike, disks, strict=True))
            came = dict(zip(one_of, pool.map(tried, one_of.values(), chunksize=1 if report["case"] in PROGRAMS else 100), strict=True))
            found.append({**report, "tried": len(one_of), "results": [{**came[key], "n": disk[1], "what": disk[2]} for key, disk in zip(alike, disks, strict=True)]})
        return found


def wrongs(reports: list[dict]) -> list[str]:
    """What went wrong, less what has to."""
    return [f"{report['case']}, after {one['n']} changes, {one['what']}: {one['wrong']}" for report in reports if report["case"] != "calls-normal" for one in report["results"] if one["wrong"]]


def must(done: list[tuple]) -> set[str]:
    """The messages that have to come: those of the work whose `put` had returned, which each case notes in $WORLD/returned."""
    names = b"".join(op[4] for op in done if op[1] == "write" and op[2] == "returned").decode().split()
    return {name if name.startswith("mail:") else f"mail:{'y4t9' if name.startswith('job:') else 'hypervisor'}:{name.partition(':')[2]}" for name in names if name[0] != "{"}


def table(reports: list[dict]) -> None:
    for report in reports:
        for kind in ("kill", "power", "kill, then power"):
            results = [one for one in report["results"] if one["what"].removesuffix(" pc").removesuffix(" laptop") == kind]
            if not results:
                continue
            bad = Counter(one["wrong"].partition(":")[0] for one in results if one["wrong"])
            print(f"{report['case']:12} {kind:16} {len(results):5} disks ({report['tried']} that differ once opened)  {sum(bad.values()):4} wrong  {dict(bad) if bad else ''}")


def shown(case: str, n: int, power: str | None) -> None:
    ops, since = recorded(case)
    done = ops[:since + n]
    lost = set(unsynced(done, power)) if power else set()
    print(f"{len(ops) - since} changes to the disk; cut after {n}: {done[-1][1:4] if done else 'nothing yet'}")
    if power:
        print(f"power cut on {power}, which takes {len(lost)} changes that were not synced")
    world = written(rebuilt([op for i, op in enumerate(done) if i not in lost]))
    if power:
        (world / power / "boot").write_text("another")
    env = environment(world)
    for machine in MACHINES:
        print(f"\n\033[1m{machine}\033[0m $ unfinished list")
        subprocess.run(["on", machine, "unfinished", "list"], env=env)

    def say(hours: int, command: list[str], done: subprocess.CompletedProcess) -> None:
        if done.stdout.strip() or done.returncode:
            print(f"\n+{hours} h  \033[1m{command[1]}\033[0m $ {' '.join(command[2:])}\n{(done.stdout + done.stderr).strip()}")
    came = recovered(world, case, say)
    print(f"\nthe command ran {came['ran']} times\nthe session was told: {[line['body'] for line in came['told']]}\n{wrong(case, came, must(done)) or 'nothing lost, nothing twice'}")
    print(f"\nits files: {world}")


def live(jobs: int, seconds: float) -> list[str]:
    """What was lost or done twice."""
    world, draw = new_world(), random.Random()
    env = {**environment(world, None), "UNFINISHED_WAITS": "0.3 0.5 1"}
    watches: dict[str, subprocess.Popen] = {}
    bad: list[str] = []

    def watched() -> None:
        for machine in MACHINES:
            if machine in watches and watches[machine].poll() not in (None, -signal.SIGKILL):
                bad.append(f"a watch ended by itself, exit {watches[machine].poll()}")
            if machine not in watches or watches[machine].poll() is not None:
                watches[machine] = subprocess.Popen(["on", machine, "unfinished", "watch"], env=env, start_new_session=True, stderr=subprocess.DEVNULL)

    def ours() -> list[int]:
        found = []
        for proc in Path("/proc").glob("[0-9]*"):
            try:
                if f"WORLD={world}".encode() in (proc / "environ").read_bytes():
                    found.append(int(proc.name))
            except OSError:
                pass
        return found

    kills, started, until = 0, 0, time.monotonic() + seconds
    while time.monotonic() < until or started < jobs:
        watched()
        if started < jobs:
            subprocess.Popen(["on", "pc", "job-end", "run", f"j{started}", "y4t9@laptop", f'echo {started}. >> "$WORLD/effects"'], env=env, start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            started += 1
        subprocess.Popen(["on", "laptop", "session", "y4t9"], env=env, stderr=subprocess.DEVNULL)
        time.sleep(draw.random() * 0.15)
        if (alive := ours()):
            for pid in alive if draw.random() < 0.05 else [draw.choice(alive)]:  # now and then the whole machine
                try:
                    os.kill(pid, signal.SIGKILL)
                    kills += 1
                except ProcessLookupError:
                    pass
    asides, works = 0, []
    for _ in range(120):
        watched()
        subprocess.run(["on", "laptop", "session", "y4t9"], env=env, stderr=subprocess.DEVNULL)
        works = every(world)
        for machine, one in works:
            if one["stands"] == "set aside":
                asides += 1
                subprocess.run(["on", machine, "unfinished", "resume", one["name"]], env=env)
        if not works:
            break
        time.sleep(0.5)
    known = json.loads(subprocess.run(["on", "pc", "python3", "-c", f"import sys, json; sys.path.insert(0, '{HERE}'); from unfinished import Unfinished; k = Unfinished(); "
                                       f"print(json.dumps([n for n in range({jobs}) if k.show(f'job:j{{n}}')]))"], env=env, capture_output=True, text=True).stdout)
    ran = Counter((world / "effects").read_text().split())
    transcript = (world / "laptop/y4t9.jsonl").read_text().splitlines()
    told = Counter(json.loads(line)["id"] for line in transcript)
    ends = {json.loads(line)["id"]: json.loads(line)["body"] for line in transcript}
    bad += [f"ran twice: {n}" for n in ran if ran[n] > 1] + [f"told {told[f'mail:y4t9:j{n}']} times: {n}" for n in known if told[f"mail:y4t9:j{n}"] != 1]
    bad += [f"false end: {n}" for n in known if "exit 0" in ends.get(f"mail:y4t9:j{n}", "") and not ran[f"{n}."]] + [f"left: {work['name']}" for _, work in works]
    for pid in ours():
        os.kill(pid, signal.SIGKILL)
    cut = sum("cut off" in body for body in ends.values())
    print(f"{kills} kills, {len(known)} of {jobs} jobs begun, {cut} told as cut off, {len(known) - cut} with their exit, {asides} set aside and taken up again; {bad or 'nothing lost, nothing twice'}")
    shutil.rmtree(world, ignore_errors=True)
    return bad


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("what", choices=["cuts", "cut", "live", "_calls", "_recover"], metavar="cuts|cut|live")
    parser.add_argument("cases", nargs="*", help=argparse.SUPPRESS)
    parser.add_argument("--twice", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--power", nargs="?", const="pc", choices=MACHINES, help=argparse.SUPPRESS)
    parser.add_argument("--jobs", type=int, default=40, help=argparse.SUPPRESS)
    parser.add_argument("--seconds", type=float, default=20, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.what == "_calls":
        calls(args.cases[0])
    elif args.what == "_recover":
        recovered(Path(os.environ["WORLD"]), args.cases[0])
    elif args.what == "cut":
        shown(args.cases[0], int(args.cases[1]), args.power)
    elif args.what == "live":
        return bool(live(args.jobs, args.seconds))
    else:
        reports = check(args.cases or list(SESSIONS if args.twice else [*PROGRAMS, *CALLS]), args.twice)
        table(reports)
        return bool(wrongs(reports))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
