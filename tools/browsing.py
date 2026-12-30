"""`subprocess.run` for a Python script that drives Chromium through Playwright, in a process that already holds both.

Each test process starts one browsing process at its first call, which ends once its stdin closes with that process.
A script runs there whole, as `__main__`, one at a time: `sync_playwright()` hands it the Playwright that runs, and
`chromium.launch()` the browser an earlier script launched with the same options, whose contexts are all closed since.
Starting Python, Playwright's driver and Chromium for one script costs about 2.5 s of CPU, more than most of them use.

What starting the script by its path adds, its shebang and the dependencies its header declares, is held by the tests
that do so. The clipboard is the browser's, so a script finds what the one before it left there.
"""

import contextlib
import io
import json
import os
import select
import signal
import subprocess
import sys
import tempfile
import time
import traceback
import types
from collections.abc import Mapping, Sequence
from pathlib import Path

import forked

SERVED: dict[tuple[str, ...], subprocess.Popen] = {}
"""The browsing process of this one, by the command that contains it."""
PACKAGES = ("playwright", "tyro", "pyyaml", "markdown-it-py[linkify]")
LEFT: dict[int, str] = {}
"""pid -> command line of what the scripts left running and was then killed; one started in a container ends with that, and is not in it.
The leak check (conftest.py) empties it as a test starts and fails the test for what it holds after."""
MARK = "BROWSED_FOR"
"""In the environment of a script and of all it starts: which of the browsing process's scripts it is."""
PATIENCE = 120_000
"""Milliseconds a page waits where the script names no time of its own, in place of Playwright's 30 s, which a page has
taken beside other test runs."""


def run(argv: Sequence[str | Path], *, code: str | None = None, cwd: Path | None = None, env: Mapping[str, str] | None = None,
        timeout: float = 300, within: Sequence[str] = ()) -> subprocess.CompletedProcess[str]:
    """argv[0] is the script's path, or a name for `code` where that is given. `within` is a command the browsing process
    is started under, a container say: calls that give the same one share it."""
    args = [str(one) for one in argv]
    sys.audit("subprocess.Popen", args[0], args, None, None)  # it counts as the start it stands in for
    process = serving(tuple(within))
    with tempfile.TemporaryDirectory() as said:
        asked = {"args": args, "code": code, "cwd": str(cwd or Path.cwd()), "env": dict(os.environ if env is None else env), "said": said}
        try:
            process.stdin.write(json.dumps(asked).encode() + b"\n")
            process.stdin.flush()
            answered = select.select([process.stdout], [], [], timeout)[0]
            answer = process.stdout.readline() if answered else b""
        except BrokenPipeError:
            answered, answer = True, b""
        if not answer:  # the next call starts another
            end(SERVED.pop(tuple(within)))
        out, err = ((Path(said) / name).read_text(errors="replace") if (Path(said) / name).exists() else "" for name in ("out", "err"))
        if not answered:
            raise subprocess.TimeoutExpired(args, timeout, out, err)
        code, left = json.loads(answer or "[null, {}]")
        if not within:
            LEFT.update((int(pid), command) for pid, command in left.items())
        return subprocess.CompletedProcess(args, code if answer else -signal.SIGKILL, out, err)


def serving(within: tuple[str, ...]) -> subprocess.Popen:
    process = SERVED.get(within)
    if process is None or process.poll() is not None:
        command = ["uv", "run", "--quiet", "--no-project", *(f"--with={name}" for name in PACKAGES), "python", __file__]
        process = SERVED[within] = subprocess.Popen([*within, *command], stdin=subprocess.PIPE, stdout=subprocess.PIPE, start_new_session=True,
                                                    # Chromium's crash handlers leave its process tree, so the mark alone would call them a leak
                                                    env={name: value for name, value in os.environ.items() if name != "MX_LEAK_CHECK"})
    return process


def end(process: subprocess.Popen) -> None:
    with contextlib.suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGKILL)
    process.wait()


# ---- the browsing process -------------------------------------------------------------


def serve() -> None:
    asks, answers = os.fdopen(os.dup(0), "rb"), os.fdopen(os.dup(1), "wb", buffering=0)
    null = os.open(os.devnull, os.O_RDWR)
    os.dup2(null, 0)
    os.dup2(null, 1)
    # what container-hub imports, for a script that forks it from here
    import markdown_it  # noqa: F401
    import tyro  # noqa: F401
    import yaml  # noqa: F401
    from playwright import sync_api

    path, held = list(sys.path), set(sys.modules)
    with sync_api.sync_playwright() as playwright:
        browsers = shared(sync_api, playwright)
        signals = {one: signal.getsignal(one) for one in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT)}
        for count, line in enumerate(asks):
            mark = f"{os.getpid()}.{time.time_ns()}.{count}"
            code = ran(mark, **json.loads(line))
            for browser in browsers.values():
                if browser.is_connected():
                    browser.close()  # its contexts
            for one, handler in signals.items():
                signal.signal(one, handler)
            left = end_started() | end_marked(mark)
            for name, module in list(sys.modules.items()):
                file = getattr(module, "__file__", None)
                if name not in held and file and not file.startswith((sys.prefix, sys.base_prefix)):
                    del sys.modules[name]  # the script's own modules, which it may have changed
            sys.path[:] = path
            answers.write(json.dumps([code, left]).encode() + b"\n")


def shared(sync_api: types.ModuleType, playwright: object) -> dict[str, object]:
    """Has every script's `sync_playwright()` and `chromium.launch()` answer with what is running."""
    browsers: dict[str, object] = {}
    launch, close, new_context, new_page = (sync_api.BrowserType.launch, sync_api.Browser.close, sync_api.Browser.new_context,
                                            sync_api.Browser.new_page)

    def patient(opens):
        def opened(browser, **options):
            opens_in = opens(browser, **options)
            opens_in.set_default_timeout(PATIENCE)
            return opens_in
        return opened

    def launched(kind, **options):
        # --mx-run names whose browser it is, as `browsers --help` defines it, and changes nothing in it
        options["args"] = sorted(arg for arg in options.get("args") or [] if not arg.startswith("--mx-run="))
        key = json.dumps([kind.name, options], sort_keys=True, default=str)
        if key not in browsers or not browsers[key].is_connected():
            browsers[key] = launch(kind, **{**options, "args": [*options["args"], f"--mx-run={os.environ.get('MX_RUN') or os.getcwd()}"]})
        return browsers[key]

    def closed(browser, **options):
        if browser not in browsers.values():
            return close(browser, **options)
        for context in browser.contexts:
            context.close()

    sync_api.BrowserType.launch, sync_api.Browser.close = launched, closed
    sync_api.Browser.new_context, sync_api.Browser.new_page = patient(new_context), patient(new_page)
    sync_api.sync_playwright = lambda: contextlib.nullcontext(playwright)
    return browsers


def ran(mark: str, args: list[str], code: str | None, cwd: str, env: dict[str, str], said: str) -> int:
    os.environ.clear()
    os.environ.update(env, **{MARK: mark})
    tempfile.tempdir = None  # read from TMPDIR once
    os.chdir(cwd)
    script = args[0] if code is not None else os.path.realpath(args[0])
    sys.path[:0] = [os.path.dirname(script), *filter(None, env.get("PYTHONPATH", "").split(os.pathsep))]
    for fd, name in ((1, "out"), (2, "err")):
        to = os.open(os.path.join(said, name), os.O_WRONLY | os.O_CREAT, 0o600)
        os.dup2(to, fd)
        os.close(to)
    sys.stdout = io.TextIOWrapper(os.fdopen(1, "wb", buffering=0, closefd=False), encoding="utf-8", write_through=True)
    sys.stderr = io.TextIOWrapper(os.fdopen(2, "wb", buffering=0, closefd=False), encoding="utf-8", errors="backslashreplace", write_through=True)
    before = sys.modules["__main__"]
    try:
        status = forked.status_of(forked.compiled(script) if code is None else compile(code, args[0], "exec"), args)
    except SyntaxError:
        traceback.print_exc()
        status = 1
    sys.modules["__main__"] = before
    return status


def end_started() -> dict[int, str]:
    """What the script forked and left running, whose environment as /proc has it is this process's, with no mark."""
    left = {}
    for one in forked.STARTED:
        if one.poll() is None:
            left.update(running(one.pid))
            os.kill(one.pid, signal.SIGKILL)
            with contextlib.suppress(ProcessLookupError):  # it had not come to its own session yet
                os.killpg(one.pid, signal.SIGKILL)
            one.wait()
    forked.STARTED.clear()
    return left


def end_marked(mark: str) -> dict[int, str]:
    """Until none is found, since one may start another as it is looked for."""
    entry, own = f"\0{MARK}={mark}\0".encode(), str(os.getpid())
    left = {}
    while True:
        found = []
        for process in Path("/proc").glob("[0-9]*"):
            with contextlib.suppress(OSError):
                if process.name != own and entry in b"\0" + (process / "environ").read_bytes():
                    left.update(running(int(process.name)))
                    os.kill(int(process.name), signal.SIGKILL)
                    found.append(process)
        if not found:
            return left
        with contextlib.suppress(ChildProcessError):
            while os.waitpid(-1, os.WNOHANG)[0]:
                pass


def running(pid: int) -> dict[int, str]:
    """pid -> its command line, unless it is on its way out."""
    return {} if dying(pid) else {pid: Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace").strip()}


PF_EXITING = 0x4
SIGKILL_BIT = 1 << (signal.SIGKILL - 1)


def dying(pid: int) -> bool:
    """Whether pid is on its way out: exiting already (proc(5): stat's flags), or with a SIGKILL pending, which takes
    it down the next time it is scheduled."""
    try:
        flags = int(Path(f"/proc/{pid}/stat").read_bytes().rsplit(b")", 1)[1].split()[6])
        pending = [int(line.split()[1], 16) for line in Path(f"/proc/{pid}/status").read_text().splitlines()
                   if line.startswith(("SigPnd:", "ShdPnd:"))]
    except (FileNotFoundError, ProcessLookupError):
        return True
    return bool(flags & PF_EXITING) or any(mask & SIGKILL_BIT for mask in pending)


if __name__ == "__main__":
    serve()
