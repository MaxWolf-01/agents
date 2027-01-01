"""What the checks of `dispatch` and of `dispatch-ps` share: the runner a host is given, the mx
install it is pointed at, the clock they set, and `World`, which a command is played against."""

import json
import re
import shutil
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

import dispatch
import dispatch_steps as steps
import landing
from history import InMemory

SKILL = Path(__file__).parent


def stage_runner(state: Path) -> None:
    """The shipped runner and what it reads beside itself, as `dispatch` stages them on a host."""
    for name in ("run-worker.sh", "worker-prompt.md"):
        shutil.copy(SKILL / name, state / name)
    shutil.copy(SKILL.parent / "model-runs" / "model-runs", state / "model-runs")
    dispatch.staged_files(state)


def mx(tmp_path: Path) -> Path:
    """The mx install `dispatch-ctl` names to a runner in DISPATCH_PLUGIN_DIR: a directory made here,
    shaped like a real one, whose leaf the lines that name the install print."""
    rules = tmp_path / "mx" / "installed" / "skills" / "session-page"
    rules.mkdir(parents=True, exist_ok=True)
    shutil.copy(SKILL.parent / "session-page" / "RULES.md", rules)
    (tmp_path / "mx" / "installed" / "skills" / "dispatch").mkdir(exist_ok=True)
    shutil.copy(SKILL / "worker-skills", tmp_path / "mx" / "installed" / "skills" / "dispatch")
    return tmp_path / "mx" / "installed"


class Clock:
    """dispatch's stand-in clock (`dispatch.FileClock`): the file DISPATCH_CLOCK names, holding the
    epoch second it is, which moves only when the check moves it."""

    def __init__(self, path: Path):
        self.path = path
        self.now = int(time.time())
        self.path.write_text(f"{self.now}\n")

    def waits(self, what: str) -> list[int]:
        """The second each wait for <what> on the clock has waited for, in the order they began."""
        waits = Path(f"{self.path}.waits")
        lines = waits.read_text().splitlines() if waits.exists() else []
        return [int(line.split("\t")[0]) for line in lines if line.split("\t")[1] == what]

    def advance(self, seconds: int) -> None:
        self.now += seconds
        # Whole or not at all, for a reader in the middle of it.
        self.path.with_suffix(".next").write_text(f"{self.now}\n")
        self.path.with_suffix(".next").replace(self.path)


ME, FAR = "agent@here", "agent@far"
LAMP, AGENT = Path("/w/lamp"), Path("/w/lamp/agent")


def a_ticket(slug: str, status: str = "claimed", parent: str | None = None, **given: object) -> dict:
    """A ticket as `tracker data` gives it."""
    return {"slug": slug, "title": slug.replace("-", " ").capitalize(), "status": status, "parent": parent, "repos": [], "gh": [],
            "diff": [], "assumptions": [], "resolved": [], "needs-user": False, **given}


def a_repo(trunk: str = "main") -> InMemory:
    """One commit, `base`, on <trunk>."""
    repo = InMemory(head=trunk)
    repo.tips[f"refs/heads/{trunk}"] = repo.commit("base", id="base")
    return repo


class Ended(Exception):
    """A step no command comes back from: it became another command, or is followed until it is stopped."""


@dataclass
class World:
    """The project lamp as data, on `main`: its tickets, repos, files and hosts, which `play` performs a
    command's steps on. What a command ran, said and printed is kept. A command nothing below knows
    succeeds and prints nothing; `answers` gives another answer to each one its pattern is found in, the
    last pattern first, a remote host's command reading `<host>$ <line>`."""

    tickets: list[dict] = field(default_factory=lambda: [a_ticket("warm-preset")])
    repos: dict[str, InMemory] = field(default_factory=lambda: {"code": a_repo(), "agent": a_repo()})
    tops: dict[str, Path] = field(default_factory=lambda: {"code": LAMP, "agent": AGENT})
    listed: str = ""  # what `tracker repos` prints
    files: dict[Path, str] = field(default_factory=dict)
    remotes: dict[tuple[str, str], str] = field(default_factory=dict)  # each URL, by repo and remote
    held: dict[tuple[str, str], dict[str, str]] = field(default_factory=dict)  # the branches each host has in each repo
    out_in_a_worktree: set[tuple[str, str]] = field(default_factory=set)  # repo and branch
    answers: dict[str, int | str | steps.Done | Callable[[], steps.Done]] = field(default_factory=dict)
    tracker: dict[str, str | None] = field(default_factory=dict)  # what a tracker command, by its start, answers; None refuses
    landings: list[landing.Landed] = field(default_factory=list)  # what GitHub is found to have landed
    env: dict[str, str] = field(default_factory=dict)
    runner: str = ""
    session: str = ""
    now: str = "2026-10-06T08:00:00+00:00"  # the clock, which a wait moves
    installed: bool = True  # `hosts` and `queue` on PATH
    terminal: tuple[int, int] | None = None
    typed: str = ""  # stdin
    ran: list[str] = field(default_factory=list)
    given: list[steps.Run] = field(default_factory=list)
    said: list[str] = field(default_factory=list)
    printed: list[str] = field(default_factory=list)
    waits: list[tuple[str, int]] = field(default_factory=list)
    waited: Callable[[], object] = lambda: None  # called at each wait
    on_stdout: list[str] = field(default_factory=list)  # the commands whose own output went there
    boards: int = 0
    followed: steps.Follow | None = None
    worked: object = None  # the `trial.Worked` a trial gives its workers
    tossed: list[steps.Tossed] = field(default_factory=list)
    aside: int = 0  # how deep in steps whose output goes to stderr

    def lists(self, name: str, repo: InMemory, top: str = "", trunk: str = "main", check: str = "", setup: str = "") -> InMemory:
        self.repos[name], self.tops[name] = repo, Path(top or f"/w/{name}")
        self.listed += f"{name}\t{self.tops[name]}\t{trunk}\t{check}\t{setup}\n"
        return repo

    def recorded(self, *runs: tuple[str, str, str]) -> None:
        self.files[LAMP / ".git" / "dispatch" / "runs"] = "".join("\t".join(run) + "\n" for run in runs)

    @property
    def runs(self) -> list[tuple[str, ...]]:
        return [tuple(line.split("\t")) for line in self.files.get(LAMP / ".git" / "dispatch" / "runs", "").splitlines()]

    def ticket(self, slug: str) -> dict:
        return next(one for one in self.tickets if one["slug"] == slug)

    def play(self, *argv: str) -> int:
        """The exit status of `dispatch <argv>`, what it said and printed since the last one kept."""
        self.ran, self.given, self.said, self.printed, self.waits, self.on_stdout = [], [], [], [], [], []
        caller = steps.Caller(ME, Path("/home/agent"), self.env, Path("/mx/skills/dispatch"), self.session, 7, self.runner)
        try:
            return self.perform(steps.dispatched(argv[0], list(argv[1:]), caller))
        except steps.Died as died:
            if died.said:
                self.said.append(died.said)
            return 1
        except Ended:
            return 0

    def perform(self, command: steps.Steps) -> object:
        answer = None
        while True:
            try:
                step = command.send(answer)
            except StopIteration as ended:
                return ended.value
            answer = getattr(self, f"on_{type(step).__name__.lower()}")(step)

    def on_run(self, step: steps.Run) -> steps.Done:
        words = step.command
        at = next((host for host in words if words[0] == "ssh" and "@" in host), None)
        line = f"{at}$ {words[-1]}" if at else " ".join(words).replace(f"scp {' '.join(steps.SSH_OPTIONS)}", "scp")
        self.ran.append(line)
        self.given.append(step)
        if step.out == "shown" and not self.aside:
            self.on_stdout.append(line)
        for pattern, answer in reversed(self.answers.items()):
            if re.search(pattern, line):
                answer = answer() if callable(answer) else answer
                return answer if isinstance(answer, steps.Done) else steps.Done(answer) if isinstance(answer, int) else steps.Done(0, answer)
        if words[0] == "queue":  # no machine keeps one
            return steps.Done(4)
        return self.git(Path(words[2]), *words[3:]) if words[:2] == ("git", "-C") else steps.Done(0)

    def git(self, top: Path, *words: str) -> steps.Done:
        """The git commands dispatch runs, on `repos`, `remotes` and `held`."""
        name = next((one for one, at in self.tops.items() if at == top), "code")
        repo, last = self.repos[name], words[-1]
        match words:
            case ("rev-parse", *_):
                return steps.Done(0, f"{self.tops['code']}/.git" if last == "--git-common-dir" else str(self.tops[name]))
            case ("branch", "--show-current"):
                return steps.Done(0, repo.refs().out or "")
            case ("remote", "get-url", remote):
                return steps.Done(0, self.remotes[name, remote]) if (name, remote) in self.remotes else steps.Done(2)
            case ("remote", "add" | "set-url" as how, remote, url):
                if ((name, remote) in self.remotes) != (how == "set-url"):
                    return steps.Done(3)
                self.remotes[name, remote] = url
            case ("worktree", *_):
                return steps.Done(0, "".join(f"branch refs/heads/{branch}\n" for at, branch in self.out_in_a_worktree if at == name))
            case ("ls-remote", "--heads", remote, ref):
                tip = self.held.get((self.host(remote), name), {}).get(ref.removeprefix("refs/heads/"))
                return steps.Done(0, f"{tip}\t{ref}\n" if tip else "")
            case ("fetch", "-q", remote, spec):
                branch, _, mark = spec.removeprefix("+").partition(":")
                if not (tip := self.held.get((self.host(remote), name), {}).get(branch)):
                    return steps.Done(128)
                repo.tips[mark] = tip
            case ("branch", "-q", "-f", branch, to):
                repo.tips[f"refs/heads/{branch}"] = to
            case ("branch", "-q", "-D", branch):
                del repo.tips[f"refs/heads/{branch}"]
            case ("update-ref", "-d", ref):
                del repo.tips[ref]
            case ("update-ref", ref, to):
                repo.tips[ref] = to
            case ("push", *_):
                pass
            case _:
                raise AssertionError(f"no answer for git {' '.join(words)}")
        return steps.Done(0)

    def host(self, remote: str) -> str:
        return next((host for host, _ in self.held if remote.startswith(re.sub("[@.]", "-", host))), "")

    def on_together(self, step: steps.Together) -> list[steps.Done]:
        return [self.on_run(one) for one in step.runs]

    def on_astheyend(self, step: steps.AsTheyEnd) -> list[tuple[int, steps.Done]]:
        """The last asked first, so that no answer's turn is its place."""
        return list(enumerate(self.on_together(step)))[::-1]

    def tracker_said(self, args: tuple[str, ...]) -> str | None:
        line = " ".join(args)
        for start, answer in reversed(self.tracker.items()):
            if line.startswith(start):
                return answer
        match args:
            case ("root",):
                return f"{AGENT}/tickets\n"
            case ("repos",):
                return self.listed
            case ("context", slug):
                return f"# {slug}, as it stands\n"
            case ("data", *slug):
                found = [one for one in self.tickets if one["slug"] in (slug or [one["slug"]])]
                return json.dumps({"root": f"{AGENT}/tickets", "tickets": found}) if found else None
            case ("set", slug, change, *_):
                key, _, value = change.partition("=")
                self.ticket(slug)[key] = value.strip("[]").split(", ") if key == "diff" else value
        return ""

    def on_tracker(self, step: steps.Tracker) -> str | None:
        if step.write:
            self.ran.append(f"tracker {' '.join(step.args)}")
        said = self.tracker_said(step.args)
        if said is None and not step.quiet:
            self.said.append(f"tracker refused {step.args[0]}")
        return said

    def on_say(self, step: steps.Say) -> None:
        self.said.append(step.line)

    def on_print(self, step: steps.Print) -> None:
        (self.said if self.aside else self.printed).append(step.line)

    def on_onstderr(self, step: steps.OnStderr) -> object:
        self.aside += 1
        try:
            return self.perform(step.steps)
        finally:
            self.aside -= 1

    def on_read(self, step: steps.Read) -> str | None:
        return self.files.get(step.path)

    def on_write(self, step: steps.Write) -> None:
        self.files[step.path] = step.text

    def on_edit(self, step: steps.Edit) -> None:
        self.files[step.path] = step.change(self.files.get(step.path, ""))

    def on_isfile(self, step: steps.IsFile) -> bool:
        return step.path in self.files or step.path in [AGENT / "tickets" / f"{one['slug']}.md" for one in self.tickets]

    def on_historyof(self, step: steps.HistoryOf) -> InMemory:
        return next(self.repos[name] for name, top in self.tops.items() if top == step.top)

    def on_pullrequests(self, step: steps.PullRequests) -> landing.Landed:
        return self.landings.pop(0)

    def on_staged(self, step: steps.Staged) -> tuple[str, list[Path]]:
        return "digest", [Path("/aside/dispatch-ctl"), *([Path("/aside/setup")] if step.setup else [])]

    def on_barerepo(self, step: steps.BareRepo) -> bool:
        return self.on_run(steps.Run(("bare", f"{step.host}:{step.at}", str(step.top)))).code == 0

    def on_drawboard(self, step: steps.DrawBoard) -> None:
        self.boards += 1

    def on_wait(self, step: steps.Wait) -> None:
        self.said.append(step.line)
        self.waits.append((step.what, step.seconds))
        self.passes(step.seconds)
        self.waited()

    def passes(self, seconds: int) -> None:
        self.now = (datetime.fromisoformat(self.now) + timedelta(seconds=seconds)).isoformat()

    def on_now(self, step: steps.Now) -> str:
        return self.now

    def on_become(self, step: steps.Become) -> None:
        self.ran.append(" ".join(step.command))
        self.given.append(steps.Run(step.command))
        raise Ended

    def on_follow(self, step: steps.Follow) -> None:
        self.followed = step
        raise Ended

    def on_enter(self, step: steps.Enter) -> None: ...

    def on_installed(self, step: steps.Installed) -> bool:
        return self.installed

    def on_tossed(self, step: steps.Tossed) -> object:
        self.tossed.append(step)
        return self.worked

    def on_terminal(self, step: steps.Terminal) -> tuple[int, int] | None:
        return self.terminal

    def on_stdin(self, step: steps.Stdin) -> str:
        return self.typed
