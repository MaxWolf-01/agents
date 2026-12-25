#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# dependencies = ["tyro"]
# ///
"""Run the probes in a retro's run directory: patches that mutate a repo's code or add a test to it, each
applied to a copy of the repo's HEAD of its own, by `mutate` beside this script, and put to the repo's tests.

A group of probes is a directory, `lens-pass/probes/<repo>/<group>/`, `<repo>` a name under `code` in the run
directory's `run.json`. It holds the patches, `*.patch`, in the form `mutate --help` describes, and `tests`, the
test files they are put to, by path from the repo's root. Each patch's copy runs

    make -s test JOBS=1 TESTS="<those files>"

which runs those files' fast checks. In a repo whose recipe for `test` names no TESTS the group's baseline fails, and says so.
A file that holds no fast check leaves nothing to run, and the baseline passes all the same: its log then shows no test
that ran, and the group's verdicts say nothing.

A group's verdicts are printed, and written to its `verdicts.txt` as `mutate` prints them, beside the last
{log} KiB of each run's output. A group with a `verdicts.txt` is not run again. No group is started once the run
directory's groups have run for {budget} minutes, all calls together; those left are named.

Each group runs in a sandbox of its own, which holds whatever a patch changes, the repo's Makefile included:

- It is given a clone of HEAD without its history, the patches, the system's software (/usr, /nix/store), and uv with
  its Pythons and its cache, all read-only. Nothing else of the host is there: no home, no /run, no socket, no
  network, no process, no IPC, and of the environment only PATH and the names `KEPT` lists. uv takes the Python there
  that it takes in the repo on the host.
- uv's cache is readable, so it shows the source of a private project that was installed from it and not as editable.
- What it writes stays in memory and is gone when it ends. Its output comes back through a pipe, cut to size here.
- It runs in a systemd scope of at most {memory} GiB and {tasks} tasks. A group that outgrows the memory is
  killed whole, so it gets no verdicts rather than false ones. Where the scope's bounds are not in force, nothing runs.
  The host's other work goes first on the CPU.

Exits 1 when a group was left without verdicts, 0 otherwise.

Examples:

    probe.py ~/.local/share/retro/agents/runs/2026-10-21T031500Z
"""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

import tyro

SKILLS = Path(__file__).resolve().parent.parent
MUTATE = ("retro/mutate", "code-review/link-installs")  # the second is called by the first, from there
PROBES = Path("lens-pass/probes")
# Runs in each copy, its arguments the test files. make passes over a TESTS that no rule reads, so the recipe is asked first.
# A Makefile that stops on a file it does not know names it on stderr.
TEST = """asked=$(make -n test JOBS=1 TESTS=any-TESTS 2>&1)
[[ $asked == *TESTS* ]] || { echo "$asked"; echo "FAILED: the recipe of make test names no TESTS"; exit 1; }
exec make -s test JOBS=1 TESTS="$*\""""
VERDICTS = "verdicts.txt"
SPENT = "seconds-spent"  # beside the groups: how long each group that ran took, a line each
BUDGET = 60 * 60  # seconds; the lens pass has retro_decisions.STAGE_TIMEOUT for all its code lenses
RUN_TIMEOUT = 600  # seconds one patch's tests may take
MEMORY = min(8 << 30, (os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") // 4) >> 30 << 30)
"""Bytes a group may hold, every file it writes included."""
TASKS = 2048
LOG_BYTES = 256 << 10
KEPT = ("LANG", "LOCALE_ARCHIVE", "NIX_LD", "NIX_LD_LIBRARY_PATH", "UV_PYTHON_PREFERENCE")
SOFTWARE = (Path("/usr"), Path("/nix/store"))
ETC = ("passwd", "group", "nsswitch.conf", "localtime", "ld.so.cache", "alternatives", "ssl/certs/ca-certificates.crt")
# Runs in the scope, `$0` the bounds it was asked for: a host whose systemd may not set one leaves it unset and says nothing.
# The kill of the whole group is set here, not by OOMPolicy=kill: that ends the unit with the result `oom-kill`, and GNOME tells
# the user of each such unit that an application was stopped.
# It is set on a cgroup inside the scope, since systemd puts the scope's own memory.oom.group back to 0 at every daemon-reload.
BOUNDED = """at=/sys/fs/cgroup$(sed -n 's/^0:://p' /proc/self/cgroup)
is=$(cd "$at" && cat memory.max memory.swap.max pids.max | paste -sd ' ')
[ "$is" = "$0" ] || { echo "the scope's bounds are '$is', not '$0'"; exit 1; }
mkdir "$at/whole" && echo 0 > "$at/whole/cgroup.procs" && echo +memory > "$at/cgroup.subtree_control" &&
echo 1 > "$at/whole/memory.oom.group" || { echo "the scope cannot be set to be killed whole"; exit 1; }
exec "$@\""""
# Runs in the sandbox. Its stdout is the pipe to the host, and carries the archive alone.
RECORD = f"""exec 2>/dev/null
mkdir /tmp/home /tmp/group /tmp/out && cp /given/group/*.patch /tmp/group && "$@" > /tmp/verdicts 2>&1
tail -c {LOG_BYTES} /tmp/verdicts > /tmp/out/{VERDICTS}
cd /tmp/group && for log in *.log; do tail -c {LOG_BYTES} "$log" > "/tmp/out/$log"; done
cd /tmp/out && tar -c -- *"""


def probe(run: Path, budget: float = BUDGET) -> int:
    code = {name: Path(path) for name, path in json.loads((run / "run.json").read_text())["code"].items()}
    spent, left = run / PROBES / SPENT, 0
    for group in sorted(p for p in (run / PROBES).glob("*/*") if p.is_dir() and not (p / VERDICTS).is_file()):
        print(f"## {group.relative_to(run / PROBES)}", flush=True)
        if group.parent.name not in code:
            why = f"{group.parent.name} is none of {', '.join(code)}"
        elif spent.is_file() and sum(map(float, spent.read_text().split())) >= budget:
            why = f"the {budget / 60:.0f} minutes were up"
        else:
            began = time.monotonic()
            why = run_group(code[group.parent.name], group)
            with spent.open("a") as f:
                f.write(f"{time.monotonic() - began:.1f}\n")
        if why:
            left += 1
            print(f"not run: {why}", flush=True)
    return 1 if left else 0


def run_group(repo: Path, group: Path) -> str:
    """Put a group's patches to its tests; why it has no verdicts, or nothing."""
    patches = sorted(p.name for p in group.glob("*.patch"))
    tests = (group / "tests").read_text().split() if (group / "tests").is_file() else []
    if not patches or not tests:
        return "it holds no *.patch" if not patches else "its `tests` names no test file"
    # half the cores: a run's tests start processes of their own
    jobs = max(1, (os.cpu_count() or 2) // 2)
    seconds = RUN_TIMEOUT * -(-(len(patches) + 1) // jobs) + 120
    with tempfile.TemporaryDirectory(prefix="probe-") as made:
        given = Path(made)
        clone = subprocess.run(["git", "clone", "-q", "--depth", "1", "--no-tags", f"file://{repo}", str(given / "repo")],
                               capture_output=True, text=True)
        if clone.returncode:
            return f"its repo cannot be cloned: {clone.stderr.strip()}"
        (given / "group").mkdir()
        for name in patches:
            shutil.copy(group / name, given / "group" / name)
        for script in MUTATE:
            (given / script).parent.mkdir()
            shutil.copy(SKILLS / script, given / script)
        logs = [f"{patches[0]}.baseline.log", *(f"{p}.log" for p in patches)]
        out, code = piped([*scope(seconds), *sandbox(given, repo), "bash", "-c", RECORD, "record",
                           f"/given/{MUTATE[0]}", "--jobs", str(jobs), "--timeout", str(RUN_TIMEOUT),
                           *(f"/tmp/group/{p}" for p in patches), "--",
                           "bash", "-c", TEST, "test", *tests],
                          (len(logs) + 1) * (LOG_BYTES + 4096) + 10240)
    if not (kept := unpacked(out, [VERDICTS, *logs])).get(VERDICTS):
        said = out[:2000].decode(errors="replace").strip()
        return f"its sandbox exited {code}" + (f": {said}" if code > 0 else ", killed at its bound on memory or time")
    kept[VERDICTS] = kept[VERDICTS].replace(b"/tmp/group/", b"")
    for name, content in kept.items():
        (group / name).write_bytes(content)
    print(kept[VERDICTS].decode(errors="replace"), end="", flush=True)
    return ""


def piped(command: list[str], most: int) -> tuple[bytes, int]:
    """What the command prints, stderr included, and its exit status; it is killed once it has printed `most` bytes."""
    with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as process:
        assert process.stdout
        out = process.stdout.read(most)
        if len(out) == most:
            process.kill()
    return out, process.returncode


def unpacked(archive: bytes, names: list[str]) -> dict[str, bytes]:
    """The files of those names in an archive a sandbox wrote, each cut to LOG_BYTES; none where it is no whole archive."""
    try:
        with tarfile.open(fileobj=io.BytesIO(archive), mode="r:") as tar:
            files = {m.name: m for m in tar.getmembers() if m.isreg()}
            return {n: content.read(LOG_BYTES) for n in names if n in files and (content := tar.extractfile(files[n]))}
    except tarfile.TarError:
        return {}


def scope(seconds: int) -> list[str]:
    """The command line that runs the rest of it in a bounded systemd scope, for at most `seconds`."""
    bounds = dict(MemoryMax=MEMORY, MemorySwapMax=0, OOMPolicy="continue", TasksMax=TASKS, CPUWeight=20, RuntimeMaxSec=seconds,
                  Delegate="yes")
    return ["systemd-run", "--user", "--scope", "--quiet", "--collect", *(f"--property={k}={v}" for k, v in bounds.items()), "--",
            "bash", "-c", BOUNDED, f"{MEMORY} 0 {TASKS}"]


def sandbox(given: Path, repo: Path) -> list[str]:
    """The command line of a sandbox that holds `given` at /given, where the rest of it starts in its clone of `repo`.
    bwrap's root is an empty tmpfs, so what no line below names is not there."""
    cache, pythons = (Path(subprocess.run(["uv", what, "dir"], capture_output=True, text=True, check=True).stdout.strip())
                      for what in ("cache", "python"))
    # The user's own pin lies in uv's configuration, which may hold a credential, so what it comes to goes in instead.
    # --system: the repo's .venv is not in the clone.
    python = subprocess.run(["uv", "python", "find", "--system"], cwd=repo, capture_output=True, text=True).stdout.strip()
    uv, bwrap = (Path(shutil.which(tool) or tool).resolve() for tool in ("uv", "bwrap"))
    # Each PATH entry by where it leads: a profile's directory is a link into the store, and the home's hold no software.
    path = [p for p in dict.fromkeys(Path(d).resolve() for d in os.environ["PATH"].split(":")) if any(map(p.is_relative_to, SOFTWARE))]
    env = {name: os.environ[name] for name in KEPT if name in os.environ}
    env |= dict(PATH=":".join(["/tools", *map(str, path)]), HOME="/tmp/home", TMPDIR="/tmp",
                UV_OFFLINE="1", UV_CACHE_DIR=str(cache), UV_PYTHON_INSTALL_DIR=str(pythons),
                **({"UV_PYTHON": str(Path(python).resolve())} if python else {}))
    top = [d for d in map(Path, ("/bin", "/sbin", "/lib", "/lib32", "/lib64")) if d.exists()]
    # `env -i`, not bwrap's --clearenv, which leaves the host's environment to read in /proc/1/environ
    return ["env", "-i", *(f"{k}={v}" for k, v in env.items()),
            str(bwrap), "--unshare-all", "--new-session", "--die-with-parent", "--proc", "/proc", "--dev", "/dev", "--dir", "/tmp",
            *(arg for d in SOFTWARE for arg in ("--ro-bind-try", str(d), str(d))),
            *(arg for d in top for arg in (("--symlink", os.readlink(d), str(d)) if d.is_symlink() else ("--ro-bind", str(d), str(d)))),
            *(("--symlink", str(system.resolve()), str(system)) if (system := Path("/run/current-system")).exists() else ()),
            *(arg for name in ETC for arg in ("--ro-bind-try", f"/etc/{name}", f"/etc/{name}")),
            "--ro-bind", str(uv), "/tools/uv",
            "--ro-bind-try", str(pythons), str(pythons),
            *(("--overlay-src", str(cache), "--tmp-overlay", str(cache)) if cache.is_dir() else ()),
            "--ro-bind", str(given), "/given", "--chdir", "/given/repo"]


@dataclass
class Args:
    run: tyro.conf.Positional[Path]
    """The retro's run directory."""


if __name__ == "__main__":
    args = tyro.cli(Args, description=__doc__.format(budget=BUDGET // 60, log=LOG_BYTES >> 10, memory=MEMORY >> 30, tasks=TASKS))
    sys.exit(probe(args.run.resolve()))
