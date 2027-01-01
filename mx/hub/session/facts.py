"""What this host says of its sessions: the registry, the transcripts, the jobs, the status lines and plan limits, the
trackers and the commits to them."""

import json
import os
import re
import shlex
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from pathlib import Path

from ..mx_programs import BIN, SKILLS
from ..disk_watch import ASK_WAIT, Disk, Memo, refusal, still_runs


@dataclass
class Tracker:
    """One repo's tracker, as `tracker data` reads it."""

    root: Path
    """`agent/tickets` in the repo's main checkout, whichever worktree asked."""
    tickets: dict[str, dict]
    waits: list[dict]
    """The tickets that wait on the user, a proposed one or one with an open question, whole, each with the slugs of the unfinished ones it holds up ("holds") and
    of the unread ones it hangs on, its ancestors and what blocks it ("hangs_on")."""
    unread: dict[str, str]
    """Why each ticket that does not read does not, by its slug, a `<file>:<line>: <reason>` per line. `tickets` holds them too, their status "unread"."""

    @property
    def agent(self) -> Path:
        return self.root.parent

    @property
    def repo(self) -> str:
        return repo_name(self.agent)

    def ancestors(self, slug: str):
        """The ticket's parent, its parent's, and so on up to its tree's root; a cycle ends the walk."""
        seen = {slug}
        while (slug := self.tickets.get(slug, {}).get("parent")) in self.tickets and slug not in seen:
            seen.add(slug)
            yield slug

    def tree(self, slug: str) -> str:
        return [slug, *self.ancestors(slug)][-1]


def repo_name(agent: Path) -> str:
    """The name of the code repo an agent directory sits in, `.dotfiles` read as `dotfiles`."""
    return agent.parent.name.lstrip(".") or agent.parent.name


TICKET_PATH = re.compile(r"(?:tickets/([^/]+)\.md|(?:show|prototypes)/([^/]+)/.*|diffviews/([^/]+)\.html)$")

# git runs commands a repo's own config names, and the hub runs git in repos it does not trust. A clone brings no .git/config,
# but it can hold a directory shaped as a bare repo, config and all, which git reads as one unless told not to: git_env.
# A repo unpacked from an archive does bring its .git/config. For the hub's own reads these switch off what they would run of it.
GIT_UNTRUSTED = ("-c", "core.fsmonitor=", "-c", "core.hooksPath=/dev/null", "-c", "core.pager=cat", "-c", "log.showSignature=false")

RUNNING = ("busy", "background")
"""A state of a session something of which still runs: a turn or an agent it started in the background (`busy`), or, its
turn over, what it left running in the background (`background`), which closing its panes would cut off. A /clear keeps
both running, in the session it starts. The others are `idle`, `starting`, before it takes a prompt, and `waiting` on
something in its terminal, which `waiting_for` names."""

JOBS = ("jobs",)
"""The reader of the jobs that run."""
REGISTRY = ("registry",)
"""The reader of the session registry."""


class Sources:
    """What this host says of its sessions, read from its disk and from the commands that know."""

    JOBS_WAIT = 10.0
    """Seconds `job running` has to answer, which takes it a fraction of one: past that the jobs count as unread."""

    def __init__(self, disk: Disk, *, front_end, clock, agent_hours: str, sort_purposes: str, host: str):
        self.disk, self.front_end, self.clock = disk, front_end, clock
        self.roots: dict[Path, Path] = {}
        """An agent directory's root of its tracker, which does not move."""
        self.bin = BIN
        """Where the commands the hub runs are, `job` and `diffview`."""
        self.tracker = SKILLS / "tracker" / "tracker_data.py"
        self.home = Path.home().resolve()
        self.job_state = Path(os.environ.get("JOB_STATE_DIR") or self.home / ".local" / "state" / "jobs")
        self.statuslines = self.front_end.base_harness.statuses()
        self.adapter_at = lru_cache(maxsize=None)(lambda account: self.front_end.at(Path(account)))  # asked at every read of every running session
        """The adapter of the base harness whose sessions an account holds."""
        self.transcripts: dict[str, Path] = {}
        """Every session's transcript, by its id, the newest where it has several, as the last look found them."""
        self.every_transcript: dict[str, list[Path]] = {}
        """Every session's transcripts, one per account and directory it ran in, as that look found them."""
        self.looked_at: list[dict] = []
        """What each account held at that look, as its adapter gave it, which it does again until a transcript comes or goes."""
        self.statusline_read: dict[Path, tuple] = {}
        """Each file statusline_inputs read, by its stamp then."""
        self.hours_command = agent_hours
        """The command that counts the agent hours (--agent-hours)."""
        self.spender_file = Path(os.environ.get("QUOTA_SPENDER_DIR") or self.home / ".local/state/quota-spender") / "state.json"
        """What the quota spender (`quota-spender`) is doing, on the host it runs on; `quota-spender --help` has its fields."""
        self.sort_command = sort_purposes
        """The command that starts a sorting of the agents' hours by purpose (--sort-purposes)."""
        self.purposes_file = self.home / ".local/state/sort-purposes/state.json"
        """What the agents' hours were for, as the last sample sorted says (--sort-purposes)."""
        self.profiles_file = Path("~/.config/container-hub/profiles.json").expanduser()
        """The profiles the start form offers (--help). Read at each opening of the form."""
        self.host = host
        """This host's name, as the hub tab names it on each unit's row (--host)."""

    def signature(self, root: Path) -> tuple:
        self.disk.looked(root, "*.md")
        try:
            found = tuple(sorted((e.name, e.stat().st_mtime_ns, e.stat().st_size) for e in os.scandir(root) if e.name.endswith(".md")))
        except OSError:
            return ()
        for name, *_ in found:
            self.disk.looked(os.path.join(root, name))
        return found

    def tracker_at(self, agent: Path | None, wait: bool = False) -> Tracker | None:
        """The tracker an agent directory belongs to, as `tracker data` last read it (Behind), read again once a ticket
        file has changed; one that refuses to read keeps the read before. None where there is none, or none was read yet."""
        if agent is None:
            return None
        self.disk.looked(agent.parent)
        if not agent.parent.is_dir():
            return None
        root = self.roots.get(agent)
        stamp = (self.signature(agent / "tickets"), self.signature(root) if root and root != agent / "tickets" else None)
        return self.disk.behind.get(("tracker", agent), stamp, lambda: self.read_tracker(agent), wait=wait)

    def tracker_data(self, agent: Path) -> dict:
        run = subprocess.run([self.tracker, "data"], cwd=agent.parent, capture_output=True, text=True, check=False, timeout=ASK_WAIT, env=git_env())
        if run.returncode != 0:
            raise RuntimeError(f"tracker data in {agent.parent} failed: {run.stderr.strip()[:300]}")
        return json.loads(run.stdout)

    def read_tracker(self, agent: Path) -> Tracker:
        data = self.tracker_data(agent)
        root = Path(data["root"]).resolve()
        tickets = {t["slug"]: {"status": t["status"], "parent": t.get("parent"), "title": t.get("title") or t["slug"],
                               "diff": t.get("diff") or []} for t in data["tickets"]}
        # a ticket missing from `tickets` is one that is gone, which would retire the units on its tree
        tickets |= {t["slug"]: {"status": "unread", "parent": t["parent"], "title": t["slug"], "diff": []} for t in data["unread"]}
        unread = {t["slug"]: "\n".join(f"{t['path']}:{r['line']}: {r['what']}" for r in t["refusals"]) for t in data["unread"]}
        self.roots[agent] = root
        unfinished = [t for t in data["tickets"] if t["status"] != "done"]
        waits = [{**t, "questions": asked, "holds": [o["slug"] for o in unfinished if t["slug"] in o["blocked-by"]],
                  "hangs_on": [slug for slug in dict.fromkeys([*t["ancestors"], *t["blocked-by"]]) if slug in unread]} for t in unfinished
                 if (asked := [q for q in t["questions"] if q["ruled"] is None]) or t["status"] == "proposed"]
        return Tracker(root, tickets, waits, unread)

    def tracker_of(self, agent: Path, memo: Memo) -> Tracker | None:
        """tracker_at, once per `memo`."""
        return memo.once((agent, "tracker"), lambda: self.tracker_at(agent))

    def git(self, cwd: Path, *args: str, timeout: float | None = None, strict: bool = False) -> str:
        """git's output, "" where it fails; `strict`, a failure raised instead, for an answer "" would read as empty."""
        run = subprocess.run(["git", "-C", str(cwd), *GIT_UNTRUSTED, *args], capture_output=True, text=True, check=False, timeout=timeout,
                             env=git_env())
        if strict and run.returncode != 0:
            raise RuntimeError(f"git {args[0]} in {cwd} failed: {run.stderr.strip()[:300]}")
        return run.stdout if run.returncode == 0 else ""

    def session_log(self, agent: Path, memo: Memo, wait: bool = False) -> tuple[str, dict[str, list[str]]]:
        """The refs of an agent repo, as `git for-each-ref` lists them, and the tickets each session's commits there
        touched, the most recent first, from the `Session:` trailers on every branch, as git last
        gave them (Behind), asked again once a file git keeps the refs in has changed. One repo's worktrees share it."""
        repo = memo.once((agent, "repo"), lambda: self.git_dir(agent) or agent)

        def read() -> tuple[str, dict[str, list[str]]]:
            if repo != agent and self.git_dir(agent) is None:  # each unit that asks for the log then does so through its own worktree
                raise FileNotFoundError(f"{agent}, the worktree the log of {repo} was read through, is gone")
            return self.disk.behind.get(("log", repo), self.refs_stamp(agent), lambda: self.read_log(agent, repo), ("", {}), wait)
        return memo.once((repo, "log"), read)

    def read_log(self, agent: Path, repo: Path) -> tuple[str, dict[str, list[str]]]:
        refs = self.git(agent, "for-each-ref", "--format=%(objectname)", timeout=ASK_WAIT, strict=True)
        if not refs:
            return "", {}
        if (held := self.disk.behind.peek(("log", repo))) and held[1][0] == refs:  # packed by a gc, or in a repo no stamp tells of
            return held[1]
        by: dict[str, list[tuple[int, str]]] = {}
        out = self.git(agent, "-c", "core.quotePath=false", "log", "--all", "--format=%x1e%ct%x1f%(trailers:key=Session,valueonly,separator=%x20)", "--name-only",
                  timeout=ASK_WAIT, strict=True)
        for record in out.split("\x1e")[1:]:
            head, _, names = record.partition("\n")
            when, _, sids = head.partition("\x1f")
            slugs = [next(g for g in m.groups() if g) for n in names.split("\n") if (m := TICKET_PATH.match(n.strip()))]
            for sid in sids.split():
                by.setdefault(sid, []).extend((int(when), s) for s in slugs)
        return refs, {sid: list(dict.fromkeys(s for _, s in sorted(pairs, key=lambda p: -p[0]))) for sid, pairs in by.items()}

    def refs_stamp(self, agent: Path) -> tuple | None:
        """The stamp of every file git keeps an agent repo's refs in: a ref written replaces its file, or packed-refs, or
        the reftable's list. None where the agent directory is no repo of its own, which git is asked about every time."""
        common = self.git_dir(agent)
        if common is None:
            return None
        found = [self.disk.stamp(common / "packed-refs"), self.disk.stamp(common / "reftable" / "tables.list")]
        self.disk.looked(common / "refs", "*")
        for top, _, names in os.walk(common / "refs"):
            self.disk.looked(top, "*")
            found += [(top, name, self.disk.stamp(os.path.join(top, name))) for name in names]
        return tuple(found)

    def git_dir(self, agent: Path) -> Path | None:
        """The common git dir of the repo an agent directory is: its `.git`, or for a worktree, the one the directory its
        `.git` file names points to in `commondir`."""
        dot = agent / ".git"
        self.disk.looked(dot)
        if dot.is_dir():
            return dot
        try:
            named = Path(dot.read_text().removeprefix("gitdir:").strip())
        except OSError:
            return None
        named = named if named.is_absolute() else agent / named
        self.disk.looked(named / "commondir")
        try:
            return (named / (named / "commondir").read_text().strip()).resolve()
        except OSError:
            return named

    def repo_of(self, agent: Path) -> str:
        """The repo of an agent directory whose tracker was not read, as its Tracker names it, by the root it had when last read, else
        by git: a worktree's is its main checkout's."""
        if root := self.roots.get(agent):
            return repo_name(root.parent)
        if own := self.git_dir(agent):
            return repo_name(own.parent)
        return repo_name(code.parent / agent.name if (code := self.git_dir(agent.parent)) else agent.resolve())

    def session_tickets(self, agent: Path, session: str, memo: Memo, wait: bool = False) -> list[str]:
        """The tickets a session's commits in an agent repo touched, the most recent first, those of its latest context before
        those of the ones before it (session_log): a reader of the log of its own, so that a commit has the unit of the session
        that made it read again alone."""
        contexts = [session, *reversed(self.contexts_before(session))]
        return memo.once((agent, "log", session), lambda: list(dict.fromkeys(
            slug for context in contexts for slug in self.session_log(agent, memo, wait)[1].get(context, []))))

    def shown_state(self, entry: dict, memo: Memo) -> str:
        """A running session's state as its unit shows it: a session whose turn ended on a shell or an agent
        left running in the background is idle, waiting on that run as on a worker; it takes input and is no longer at
        work."""
        status = entry["status"]
        return "idle" if status in ("background", "starting") or status == "busy" and self.turn_ended(entry, memo) else status

    def turn_ended(self, entry: dict, memo: Memo) -> float | None:
        """When a running session's last turn ended, where its transcript says so and no turn has started since. A registry
        may mark a session `busy` while a turn is under way or an agent it started runs in the background."""
        return self.transcript_read(entry["session"], memo).ended

    def registry(self) -> dict[str, dict]:
        """Every session whose process runs, by its id, as its base harness's registry lists it. A session resumed in a second
        process while the first still runs is read from the last of them, and lists every one under `processes`."""
        live = self.front_end.live_sessions()
        found, spelled = {}, {home: account_of(home) for home in {s.home for s in live}}
        for s in live:
            entry = {"session": s.id, "account": spelled[s.home], "pid": s.pid, "began": s.began or None, "status": s.state,
                     "name": s.name, "cwd": str(s.cwd or ""), "tmux": ".".join(filter(None, (s.window, s.pane))),
                     "pane": s.pane or None, "interactive": s.interactive, "waiting_for": s.waiting_for or None,
                     "since": s.since, "changed": s.changed}
            found[s.id] = {**entry, "processes": [*found.get(s.id, {}).get("processes", []), entry]}
        return found

    def killed_sessions(self, memo: Memo) -> dict[str, dict]:
        """The sessions of this host that closed unexpectedly, that a front end shows, by their ids."""
        return memo.once("killed", lambda: {record["id"]: record for record in self.front_end.killed.killed_sessions() if record["harness"] in self.front_end.SHOWN})

    def death(self, session: str, memo: Memo) -> dict | None:
        """What the unit of a session that closed unexpectedly shows of its end: a reader of its own, so that a death has that session's unit read again alone."""
        record = memo.once(("killed", session), lambda: self.killed_sessions(memo).get(session))
        return record and {"at": record["at"], "cause": record["cause"]}

    def recorder(self) -> dict:
        """The service that writes down the sessions that close unexpectedly: "missed", whether they go unrecorded though this host has a unit for
        it, and "pid", its process while it runs."""
        pid = self.front_end.killed.watched_by()
        return {"missed": pid is None and self.front_end.killed.installed(), "pid": pid}

    def mark_read(self, body: dict) -> tuple[int, dict]:
        session = str(body["unit"])
        if session in {record["id"] for record in self.front_end.killed.killed_sessions()}:
            self.front_end.killed.drop_killed(session)
        self.disk.watch.ask(session)
        return 200, {"ok": True, "at": self.clock.time()}

    def transcript(self, session: str, memo: Memo) -> Path | None:
        """A session's transcript, where there still is one."""
        if session in self.transcripts and self.disk.stamp(self.transcripts[session]) is None:  # cleaned away, or moved to another account
            del self.transcripts[session]
        if session not in self.transcripts:
            self.look_for_transcript(session, memo)
        return self.transcripts.get(session)

    def transcripts_of(self, session: str, memo: Memo) -> list[Path]:
        """Every transcript of a session."""
        return self.look_for_transcript(session, memo)[0]

    def look_for_transcript(self, session: str, memo: Memo) -> tuple[list[Path], Path | None]:
        """Every transcript of a session, and the newest: a reader of the look of its own, so that a transcript that comes or
        goes has its session's unit read again alone. One look serves every session, however many have no
        transcript, as one cleaned away has none."""
        def found() -> tuple[list[Path], Path | None]:
            memo.once("transcripts", self.look_for_transcripts)
            return self.every_transcript.get(session, []), self.transcripts.get(session)
        return memo.once(("transcripts", session), found)

    def look_for_transcripts(self) -> list[dict]:
        """`looked_at`, looked for again."""
        held = [self.front_end.at(home).transcripts(home) for home in self.accounts()]
        if len(held) == len(self.looked_at) and all(now is before for now, before in zip(held, self.looked_at)):
            return self.looked_at
        self.looked_at, self.every_transcript = held, by_session(held)
        self.transcripts.update({session: paths[0] if len(paths) == 1 else self.front_end.newest(paths) for session, paths in self.every_transcript.items()})
        return self.looked_at

    def transcript_read(self, session: str, memo: Memo):
        """What a session's transcript says (`front_end.SessionState`)."""
        path = self.transcript(session, memo)
        found = path and self.front_end.of(path).reading(path)
        if not found:
            self.transcripts.pop(session, None)
            return self.front_end.SessionState()
        return found

    def statusline_inputs(self, memo: Memo) -> list[dict]:
        """What each session's statusline last showed, one `<session id>.json` each, whatever base harness the session runs
        on; `keep_status` in mx's `adapters/operation_status.py` has the shape. A render has its own file read again alone."""
        paths = memo.once("statuslines", lambda: sorted(self.disk.globbed(self.statuslines, "*.json")))
        for gone in self.statusline_read.keys() - set(paths):
            del self.statusline_read[gone]
        found = [memo.once((path, "statusline"), lambda path=path: self.statusline_input(path)) for path in paths]
        return [data for data in found if isinstance(data, dict)]

    def statusline_input(self, path: Path):
        """What one statusline file holds, None where it does not read."""
        at = self.disk.stamp(path)
        if not ((hit := self.statusline_read.get(path)) and hit[0] == at):
            try:
                hit = self.statusline_read[path] = at, json.loads(path.read_text())
            except (OSError, ValueError):
                return None
        return hit[1]

    def running_jobs(self, wait: bool = False) -> list[dict]:
        """Every job that still runs, the oldest first, as `job running --json` lists them (`job --help`), each with "at",
        its start in seconds since the epoch; where that fails, as it last did (`jobs_unread`). Asked again once the files
        of a job it may list change or a runner it named has ended; with `wait`, waited on where that is so."""
        files = tuple((d.name, at) for d in self.disk.globbed(self.job_state, "*/") if (at := self.listable(d)))
        held = self.disk.behind.peek(JOBS)
        ended = frozenset(j["pid"] for j in (held[1] if held else ()) if self.front_end.base_harness.began(j["pid"]) is None)
        return self.disk.behind.get(JOBS, (files, ended), self.asked_jobs, [], wait)

    def listable(self, d: Path) -> tuple | None:
        """The stamp of a job `job running` may list; None for one that has ended, and for a `job call` that has not
        returned: every shell command of every agent is one, and most end so, which asks nothing."""
        if self.disk.stamp(d / "status") or not (meta := self.disk.stamp(d / "meta")):
            return None
        if not self.disk.stamp(d / "claim"):
            try:
                if "\ncall=1\n" in (d / "meta").read_text(errors="replace").partition("\ncmd=")[0]:
                    return None
            except OSError:  # removed since it was listed
                return None
        return meta

    def jobs_unread(self) -> str | None:
        """Why `job running` did not list the jobs when it was last asked, which leaves `running_jobs` as it last did; None
        where it did."""
        return self.disk.behind.failure(JOBS)

    def asked_jobs(self) -> list[dict]:
        return sorted(({**j, "at": epoch_of(j["started"]) or 0} for j in self.listed_jobs()), key=lambda j: j["at"])

    def listed_jobs(self) -> list[dict]:
        """What `job running --json` lists."""
        try:
            run = subprocess.run([str(self.bin / "job"), "running", "--json"], env={**os.environ, "JOB_STATE_DIR": str(self.job_state)},
                                 capture_output=True, text=True, errors="replace", check=False, timeout=self.JOBS_WAIT)
        except subprocess.TimeoutExpired:
            raise TimeoutError(f"`job running` gave no answer within {self.JOBS_WAIT:g} s") from None
        if run.returncode != 0:
            raise ChildProcessError(run.stderr.strip() or f"`job running` exited {run.returncode}")
        return json.loads(run.stdout)

    def session_jobs(self, jobs: list[dict], live: dict[str, dict]) -> dict[str, list[dict]]:
        """The running jobs of each session, running or ended (mx's `adapters/session_jobs.py`)."""
        return self.front_end.session_jobs(jobs, [self.front_end.Held(s, int(p["pid"]), p["began"]) for s, e in live.items() for p in e["processes"]])

    def declared_plans(self) -> dict[str, dict]:
        """By account, each declared profile's "name" and whether its plan is "shared" with others."""
        self.disk.looked(self.profiles_file)
        try:
            return {account_of(p["dir"]): {"name": name, "shared": p.get("shared", False)}
                    for name, p in json.loads(self.profiles_file.read_text())["profiles"].items()}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):  # none declared, or none to be read, which profiles() says
            return {}

    def spender_state(self) -> dict | None:
        """The quota spender's state, None where it has none or is not running."""
        if self.disk.stamp(self.spender_file) is None:
            return None
        try:
            state = json.loads(self.spender_file.read_text())
        except (OSError, ValueError):
            return None
        return state if isinstance(state, dict) and state.get("mode") not in (None, "off") else None

    def purposes_state(self) -> dict | None:
        """That state, and whether a press can start a sorting here ("can_sort"); None where neither is there. A sorting whose
        process is gone, killed before it could say so, is not running."""
        try:
            state = json.loads(self.purposes_file.read_text()) if self.disk.stamp(self.purposes_file) else {}
        except (OSError, ValueError):
            state = {}
        if not state and not self.sort_command:
            return None
        running = state.get("running")
        return {"result": state.get("result"), "failed": state.get("failed"), "running": running if running and still_runs(running) else None, "can_sort": bool(self.sort_command)}

    def sort_purposes(self, run=subprocess.run) -> tuple[int, dict]:
        if not self.sort_command:
            return 409, {"error": f"{self.host} sorts no hours by purpose: its hub has no --sort-purposes"}
        if (state := self.purposes_state()) and state["running"]:
            return 409, {"error": "a sorting is under way"}
        why = refusal(self.sort_command, run)
        return (200, {"ok": True}) if why is None else (502, {"error": f"the sorting did not start: {why}"})

    def agent_hours(self, before: dict | None) -> dict | None:
        """What --agent-hours says, None without one and where no agent worked in the last 7 days. Asked again
        as each hour begins, by the clock: every line any session writes moves the count, and a week's figure needs no
        fresher one. What it said `before` stands until it first has."""
        hour = int(self.clock.time() // 3600)
        self.disk.looked_until(3600 * (hour + 1))
        return self.disk.behind.get(("agent-hours",), hour, self.read_agent_hours, before)

    def read_agent_hours(self) -> dict | None:
        if not self.hours_command:
            return None
        run = subprocess.run(shlex.split(self.hours_command), capture_output=True, text=True, check=False, timeout=ASK_WAIT)
        if run.returncode != 0:
            raise RuntimeError(f"{self.hours_command} failed: {run.stderr.strip()[-300:]}")
        said = json.loads(run.stdout)
        return said if said["last_7_days"]["agent_hours"] else None

    def accounts(self) -> list[Path]:
        """Every account's directory on this host, whichever base harness runs under it, as it is spelled under HOME, which
        may be a link."""
        return self.front_end.homes()

    def paying_account(self, status: dict) -> Path:
        """The account whose plan a kept status tells of: the one its session runs on the token of, where this host has its
        directory, else the one whose directory the session runs in."""
        named = lambda home: (adapter := self.adapter_at(home)).name == status["harness"] and adapter.account_of(home) == status["account"]
        return next((home for home in self.accounts() if status["account"] and named(home)), Path(status["home"]))

    def own_account(self, name: str) -> Path | None:
        """This host's account whose directory has that name, as another host's account is matched to it."""
        return next((a for a in self.accounts() if a.name == name), None)

    def account_names(self, view: dict, *others: Path) -> dict[str, str]:
        """What each account the view names is called where a person reads it, by its directory, and each of `others`."""
        seen = {*(account_of(a) for a in others), *(a["account"] for a in view["usage"]), *(u["account"] for u in view["units"] if u["account"])}
        return {a: self.adapter_at(a).label(Path(a)) for a in sorted(seen)}

    def is_account(self, path: Path | str) -> bool:
        """Whether a directory is one of this host's accounts, however it is spelled."""
        return account_of(path) in (account_of(a) for a in self.accounts())

    def recorded(self, session: str | None, records: Path | None = None) -> dict:
        """What this host's records, or the given ones, say of the session a context is of: the code it is called by, what
        the session that started it is called, "" for what they do not have, and the contexts it went on from."""
        base_harness = self.front_end.base_harness
        record = session and base_harness.by_context(session, records)
        return {"called": record["code"] if record else "", "started_by": base_harness.started_by(record, records) if record else "",
                "contexts": went_on_from(record, session) if record else []}

    def contexts_of(self, named: str) -> list[str]:
        """Every context of the session that `named` is a context, the id or the code of, the newest last."""
        record = self.front_end.base_harness.by_context(named)
        return [c["id"] for c in record["contexts"]] if record else []

    def contexts_before(self, session: str) -> list[str]:
        """The contexts the session of a context went on from to that one, the oldest first."""
        record = self.front_end.base_harness.by_context(session)
        return went_on_from(record, session) if record else []

    def dispatched(self, pid: int) -> bool:
        """A dispatched worker's process: it stays on the mx its run started with, and its environment says it is one."""
        return self.front_end.base_harness.dispatched(pid)

    def own_transcripts(self, session: str) -> list[Path]:
        """This host's own transcripts of a session, one per account and directory that ran it."""
        return self.front_end.written(session)


def went_on_from(record: dict, context: str) -> list[str]:
    """The contexts a session had before `context`, each once, the oldest first; none where the record lacks that one."""
    ids = [c["id"] for c in record["contexts"]]
    last = len(ids) - 1 - ids[::-1].index(context) if context in ids else 0
    return [c for c in dict.fromkeys(ids[:last]) if c != context]


def git_env() -> dict[str, str]:
    """The environment for git, and for what runs git for the hub: no bare repo is read that was not named as one."""
    n = int(os.environ.get("GIT_CONFIG_COUNT") or 0)
    return {**os.environ, "GIT_CONFIG_COUNT": str(n + 1), f"GIT_CONFIG_KEY_{n}": "safe.bareRepository", f"GIT_CONFIG_VALUE_{n}": "explicit"}


def account_of(home: Path | str) -> str:
    """An account as the hub names it: its directory, spelled one way whether by itself or by a link to it."""
    return str(Path(home).expanduser().resolve())


def by_session(held: list[dict]) -> dict[str, list[Path]]:
    """The transcripts of several accounts by their session's id: a session moved to another profile keeps its transcript
    under the profile it left."""
    found: dict[str, list[Path]] = {}
    for by in held:
        for session, paths in by.items():
            found.setdefault(session, []).extend(paths)
    return found


def epoch_of(iso: object) -> float | None:
    """Seconds since the epoch of an ISO 8601 time as a job's meta writes one; None for anything else."""
    try:
        return datetime.fromisoformat(str(iso).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def said_command(job: dict) -> str:
    return job["as"] or job["command"]


def context_use(inputs: list[dict]) -> dict[str, dict]:
    """Each session's context use, by its id: `used_percentage` and `total_input_tokens`, with the `model` (its display
    name) and `effort` it runs on, each None where the input names none."""
    return {d["session"]: {"used_percentage": d["context"]["used"], "total_input_tokens": d["context"]["tokens"],
                           "model": d["model"] or None, "effort": d["effort"] or None} for d in inputs}


def usage(inputs: list[dict], paying: Callable[[dict], Path]) -> list[dict]:
    """How much of each account's plan is used, from the statusline input whose limits are the newest: [{"account",
    "at", "limits"}], "at" when those limits came, None where that is not known, and "limits" as the input has them.
    `paying` says whose plan an input's limits are of. An account is left out where no input has its limits. A base harness without accounts counts as one account, its
    home."""
    newest, accounts = {}, {}
    for d in inputs:
        if not d["limits"]:
            continue
        plan = d["harness"], d["home"], d["account"]
        if plan not in accounts:
            accounts[plan] = account_of(paying(d))
        account, rank = accounts[plan], (d["limits_at"] or 0, d["at"])
        if account not in newest or rank > newest[account][0]:
            newest[account] = rank, {"account": account, "at": d["limits_at"], "limits": d["limits"]}
    return [row for _, (_, row) in sorted(newest.items())]
