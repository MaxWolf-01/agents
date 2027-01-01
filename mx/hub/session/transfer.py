"""What changes where a session lives: a resume, a fork of another host's, a release to another host, a take-over, a move to
another profile."""

import http.client
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Callable

from ..mx_programs import load_command
from ..disk_watch import Memo
from ..hub_state import Kept, LOOSE, UNITS, write_json
from .facts import REGISTRY, RUNNING, Sources, account_of, git_env
from ..pages import PAGES, Pages, expanded
from .ownership import FORK_RECORD, Owner, RELEASE, USER, copy_mark, id_refusal, utc
from ..other_hubs import Peers
from .panes import Panes
from .start import BUSY, CHOICES, Starts


FETCH_WAIT = 30  # seconds a fork waits on origin, which a train's network or a captive portal can hold forever

CLOSE_WAIT = 10.0
"""Seconds a release waits, after closing a session's panes, for its process to exit."""
PULL_TRIES = 3
MOVE_WAIT = 300.0
"""Seconds a move may take, its release, its pulls and its take-over together: less than a relay of the request waits
(LONG_WAIT), so the tab hears what moved rather than that the relay gave up."""


class Moves:
    """What changes where a session lives, or opens it again where it does."""

    def __init__(self, kept: Kept, sources: Sources, pages: Pages, owner: Owner, peers: Peers, panes: Panes, starts: Starts, *,
                 front_end, clock, pull: str):
        self.kept, self.sources, self.pages, self.owner, self.peers, self.panes, self.starts = kept, sources, pages, owner, peers, panes, starts
        self.front_end, self.clock = front_end, clock
        self.pull = pull
        """The command that pulls the peers' session copies once (--pull), run before this host takes over a session."""

    def targets(self) -> dict:
        """Where this host offers a session a move (GET /api/move-targets): the profiles a start is offered under, the base
        harnesses a hand-off may go on in, and the
        tmux-job slots its workers hold of all it has, as `host-slots count` says, null where this host counts none."""
        return {"profiles": self.starts.profiles()[0], "harnesses": self.starts.harnesses(), "slots": slots()}

    def resume(self, body: dict) -> tuple[int, dict]:
        """Resume an ended session under its own id, in a new tmux window, in the directory, under the account and on the
        model, effort and permission mode its newest transcript records. Only its session owner resumes it: a session
        another host released to this one is taken over first, from that host's copy. One that is open in a window already
        is gone to there (`gone_to`), and nothing started. The answer says what it restored, and which it left to the base harness's default, recorded nowhere."""
        session = str(body["unit"])
        if why := id_refusal(session):
            return 400, {"error": "the loose pages are of no session" if session == LOOSE else why}
        if why := self.owner.elsewhere_refusal(session):
            return 409, {"error": why}
        if (host := self.owner.fork_sources().get(session)) and not self.owner.released_here(session):
            return 409, {"error": f"this host keeps the session's transcript only as the copy a fork of it started from; it is {host}'s to resume"}
        if not self.starts.starting.acquire(blocking=False):
            return 409, {"error": BUSY}
        try:
            return self.resumed(session, str(body.get("ask") or ""))
        finally:
            self.starts.starting.release()

    def resumed(self, session: str, ask: str = "") -> tuple[int, dict]:
        """`resume`'s work, called under `starting`."""
        taken = self.take_over(session)
        if gone := self.panes.gone_to(session):
            return gone
        if why := self.owner.owner_refusal(session):
            return 409, {"error": why}
        self.front_end.base_harness.stays(session)
        written = self.front_end.newest(self.sources.own_transcripts(session))
        adapter = self.front_end.of(written)
        cwd, _ = adapter.started_in(written)
        made = ""
        if cwd and not os.path.isdir(cwd) and self.owner.released_here(session):  # the host it ran on had the directory; this one may not
            workdir, made = self.fork_directory(cwd, adapter.branch_of(written))
            if not workdir:
                return 409, {"error": made}
        if not cwd or not os.path.isdir(cwd):
            return 409, {"error": f"the directory the session ran in, {cwd or 'which its transcript does not name'}, is gone"}
        if (pane := self.starts.still_starting(session)):
            return 409, {"error": f"the hub started the session in tmux pane {pane}, where {adapter.NAME} has not registered it; "
                                  "see to it there, or close that pane"}
        ran = adapter.ran_with(written)
        code, answer = self.starts.launch(session, Path(cwd), adapter, adapter.resumed(session, Path(account_of(adapter.home_of(written))), ran), "", ask)
        if "pane" in answer and (self.kept.load(session) or {}).get("dismissed"):
            self.kept.mark("recall", {"unit": session})
            answer = {**answer, "at": self.clock.time()}
        if made and "error" in answer:
            answer["error"] += f"; {made}"
        return code, {**answer, "restored": ran, "defaulted": [k for k in CHOICES if k not in ran],
                      **({"taken": taken} if taken else {}), **({"said": made} if made else {})}

    def fork(self, body: dict) -> tuple[int, dict]:
        """Fork a session of a host that does not answer onto this host, from the host's copy of it: its transcript copied
        among this host's own, and its base harness started on it under a new id, in the session's directory, made a
        worktree of its branch where this host has none. One whose copy is not of an ended session forks only once the
        caller names the pull it was told of (`pulled`)."""
        host, session = str(body["host"]), str(body["session"])
        if why := id_refusal(session):
            return 400, {"error": why}
        if host not in self.peers.sockets:
            return 400, {"error": f"this hub relays no host {host}, so it keeps no copy of its sessions to fork"}
        if not self.starts.starting.acquire(blocking=False):
            return 409, {"error": BUSY}
        try:
            if self.peers.peer_answers(host):
                return 409, {"error": f"{host} answers, so the session is its own to resume; a fork is for a host that does not"}
            found = self.owner.copied(host, session, Memo())
            if not found:
                return 409, {"error": f"this host holds no copy of the session's transcript from {host}"}
            if said := self.owner.release_beside(found["transcript"]):
                return 409, {"error": f"{host} released the session to {said['to']} at {utc(said['at'])}, so it resumes there under its "
                                      "own id" + (", from this host's copy" if said["to"] == self.sources.host else "")}
            if found["state"] != "ended" and body.get("pulled") != found["at"]:
                return 409, {"error": f"the copy is of a session that was {found['state']} when it was pulled, so it may be behind",
                             "confirm": copy_mark(found)}
            if not (account := self.sources.own_account(found["account"])):
                return 409, {"error": f"the session ran under ~/{found['account']}, which is no account of this host's"}
            sources = self.owner.fork_sources()
            if session not in sources and not self.owner.own_release(session) and self.sources.own_transcripts(session):
                return 409, {"error": "this host's own transcripts hold the session, so it is this host's to resume, not to fork"}
            adapter = self.front_end.of(found["transcript"])
            cwd, _ = adapter.started_in(found["transcript"])
            workdir, said = self.fork_directory(cwd, adapter.branch_of(found["transcript"]))
            if not workdir:
                return 409, {"error": said}
            write_json(self.kept.state / "fork-sources.json", {**sources, session: host})
            local = adapter.bring(found["transcript"], account)
            new = str(uuid.uuid4())
            record = {"host": host, "session": session, "point": local.stat().st_size, "pulled": found["at"], "at": self.clock.time(),
                      "on": self.sources.host, "page": str(found["copy"].root / found["account"] / PAGES / session)}
            pages = account / PAGES / new
            made = account / PAGES / f".{new}.tmp"  # the directory appears with its record in it, for a pull to take whole
            write_json(made / FORK_RECORD, record)
            os.replace(made, pages)
            ran = adapter.ran_with(found["transcript"])
            code, answer = self.starts.launch(new, workdir, adapter, adapter.forked(new, session, Path(account_of(account)), ran), "", str(body.get("ask") or ""))
            if not answer.get("pane"):
                shutil.rmtree(pages, ignore_errors=True)
            if said and "error" in answer:
                answer["error"] += f"; {said}"
            return code, {**answer, "forks": session, "directory": str(workdir), "said": said, "restored": ran,
                          "defaulted": [k for k in CHOICES if k not in ran]}
        finally:
            self.starts.starting.release()

    def checkout_note(self, path: Path, branch: str) -> str:
        """What the fork is to know of a directory this host has already, where it is a checkout: whether it is on the
        branch the session was last on, and how that stands against what origin has of it. It is left as it is: it may
        hold this host's own work."""
        if not branch or branch == "HEAD" or not (top := self.sources.git(path, "rev-parse", "--show-toplevel").strip()):
            return ""
        if (here := self.sources.git(path, "rev-parse", "--abbrev-ref", "HEAD").strip()) != branch:
            return f"this host's {path} is on {here}, where the session was last on {branch}"
        stale = fetch(Path(top), branch)
        counts = self.sources.git(path, "rev-list", "--left-right", "--count", f"HEAD...refs/remotes/origin/{branch}").split()
        if len(counts) != 2 or counts == ["0", "0"]:
            return stale.removeprefix("; ")
        ahead, behind = map(int, counts)
        return (f"this host's {path} has {ahead} commit{'s' * (ahead != 1)} origin/{branch} does not, and lacks {behind} it has"
                f"{stale}")

    def fork_directory(self, cwd: str, branch: str) -> tuple[Path | None, str]:
        """The directory a fork runs in, and what was done to have it: the session's own where this host has it, else a
        worktree made there of the branch the session was on, as the repo's remote last had it. None and why where there
        is none to have."""
        if not cwd:
            return None, "the session's transcript names no directory it ran in"
        path = Path(cwd)
        if path.is_dir():
            return path, self.checkout_note(path, branch)
        if not branch or branch == "HEAD":
            return None, f"{cwd} is not on this host, and the session's transcript names no branch to make a worktree of there"
        near = next((d for d in path.parents if d.is_dir()), None)
        top = self.sources.git(near, "rev-parse", "--show-toplevel").strip() if near else ""
        if not top:
            return None, f"{cwd} is not on this host, and no repo of this host's holds where it was"
        repo = Path(top)
        stale = fetch(repo, branch)
        pushed = bool(self.sources.git(repo, "rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{branch}^{{commit}}"))
        local = bool(self.sources.git(repo, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}^{{commit}}"))
        behind = local and pushed and subprocess.run(["git", "-C", top, "merge-base", "--is-ancestor", f"refs/heads/{branch}",
                                                      f"refs/remotes/origin/{branch}"], capture_output=True, check=False, env=git_env()).returncode == 0
        if local and pushed and not behind:
            return None, (f"{cwd} is not on this host, and {top}'s {branch} has commits origin/{branch} does not, so the fork "
                          f"would not start from what the session pushed{stale}")
        if local:
            add = ["worktree", "add", str(path), branch]
        elif pushed:
            add = ["worktree", "add", "--track", "-b", branch, str(path), f"origin/{branch}"]
        else:
            return None, f"{cwd} is not on this host, and neither {top} nor its origin has the session's branch {branch}{stale}"
        made = subprocess.run(["git", "-C", top, *add], capture_output=True, text=True, check=False, env=git_env())
        if made.returncode != 0:
            return None, f"git could not make a worktree of {branch} at {cwd}: {made.stderr.strip()[-300:]}"
        if behind:
            ff = subprocess.run(["git", "-C", str(path), "merge", "--ff-only", "--quiet", f"origin/{branch}"], capture_output=True, text=True, check=False,
                                env=git_env())
            if ff.returncode != 0:
                return None, f"made a worktree of {branch} at {cwd}, but could not bring it up to origin/{branch}: {ff.stderr.strip()[-200:]}"
        return path, f"made a worktree of {branch} at {cwd}{stale}"

    def release(self, body: dict, units_as: Callable[[bool], list[dict]]) -> tuple[int, dict]:
        """Release sessions of this host's to another host (`to`): the unit's (`unit`), or, without one, every session of
        `units_as` that is idle or ended. An idle one's panes are closed and its process waited out first; one at work
        or blocked in its terminal is refused, and so is one whose process runs where the hub cannot close it. Its jobs run
        on here, and its unread mail and their ends follow it (decisions/0008). Answers {"released": [{"unit", "title", "at"}], "refused": [{"unit", "title", "error"}]};
        for one unit, 409 {"error"} where it is refused."""
        to = str(body["to"])
        if not re.fullmatch(r"[A-Za-z0-9.-]+", to) or to == self.sources.host:
            return 400, {"error": f"{to!r} is no other host to release a session to"}
        takes = body.get("accounts")
        if takes is not None and not (isinstance(takes, list) and all(isinstance(a, str) for a in takes)):
            return 400, {"error": "accounts is no list of account directories"}
        one = body.get("unit")
        if one is not None and (why := id_refusal(str(one))):
            return 400, {"error": why}
        if one is not None and (gone := self.panes.gone_to(str(one), closes=True)):
            return 409, {"error": gone[1].get("open") or gone[1]["error"], **gone[1]}
        if not self.starts.starting.acquire(blocking=False):
            return 409, {"error": BUSY}
        try:
            units = units_as(one is None)
            titles = {u["session"]: u["title"] for u in units if u["session"]}
            if one is not None:
                sessions = [str(one)]
            else:
                sessions = [u["session"] for u in units if u["session"] and not u.get("released") and not u.get("forked")]
            released, refused = [], []
            for session in sessions:
                why, at = self.release_one(session, to, takes)
                said = {"unit": session, "title": titles.get(session) or f"session {session[:8]}"}
                if why:
                    refused.append({**said, "error": why})
                else:
                    released.append({**said, "at": at})
                    print(f"released {session} to {to}", file=sys.stderr, flush=True)
        finally:
            self.starts.starting.release()
        if one is not None and refused:
            return 409, {"error": refused[0]["error"], "released": [], "refused": refused}
        if released:
            self.kept.disk.watch.ask(*(r["unit"] for r in released), REGISTRY)
        return 200, {"released": released, "refused": refused, "at": self.clock.time()}

    def leave_refusal(self, session: str) -> str | None:
        """Why a session of this host's may not leave where it is, to another host or another profile, before its process
        is looked at: where it is not this host's own transcript, unreleased, that holds it now."""
        if said := self.owner.own_release(session):
            return f"it was released to {said['to']} at {utc(said['at'])} already"
        if self.owner.release_beside(self.sources.transcript(session, Memo())):
            return "it was released back to this host, which takes it over at its resume; resume it here first"
        if why := self.owner.forked_refusal(session):
            return why
        if session in self.owner.fork_sources():
            return "this host keeps its transcript only as the copy a fork of it started from"
        if not (written := self.sources.own_transcripts(session)):
            return "this host keeps no transcript of it"
        if not (adapter := self.front_end.of(written[0])).MOVES:
            return f"an {adapter.NAME} session cannot be moved yet"
        return None

    def release_one(self, session: str, to: str, takes: list[str] | None) -> tuple[str, float]:
        """Release one session to `to`, which has the accounts `takes` (their directories' names, every one where None):
        why not, else "" and when. A host without the session's account could never take it over."""
        if why := self.leave_refusal(session):
            return why, 0.0
        written = self.sources.own_transcripts(session)
        if takes is not None and (name := self.front_end.of(written[0]).home_of(self.front_end.newest(written)).name) not in takes:
            return f"it runs under ~/{name}, an account {to} does not have", 0.0
        if pane := self.starts.still_starting(session):
            return f"the hub started it in tmux pane {pane}, where it has not registered", 0.0
        if away := self.panes.went_on_at(session):
            return f"its session went on on {away['machine']['host']}", 0.0
        if (window := self.panes.window_of(session)) and window[0] != session:
            return f"its session is open in a later context, {window[0][:8]}", 0.0
        live = self.sources.registry()
        if why := self.jobs_refusal(session, live):
            return why, 0.0
        if entry := live.get(session):
            if why := self.closed(session, entry):
                return why, 0.0
        mx = self.front_end.base_harness
        if record := mx.by_context(session):  # before the release, so that no two hosts have its mailbox wherever this breaks off
            mx.let_go_to(record["id"], f"{USER}@{to}")
        at = self.clock.time()
        record = {"to": to, "at": at, "from": self.sources.host, "unit": self.kept.load(session)}
        releases = [path.with_name(session + RELEASE) for path in written]
        try:
            for path in releases:
                write_json(path, record)
        except OSError:
            for path in releases:
                path.unlink(missing_ok=True)
            mx.stays(session)
            raise
        self.front_end.crossing.start_links()
        return "", at

    def jobs_refusal(self, session: str, live: dict[str, dict]) -> str | None:
        """Why a session mx keeps no record of may not leave this host while a job of its own runs, naming each: by the
        record alone does a job's end follow. None where none runs."""
        if self.front_end.base_harness.by_context(session):
            return None
        own = self.sources.session_jobs(self.sources.running_jobs(wait=True), live).get(session, [])
        if unread := self.sources.jobs_unread():
            return f"whether a job of its own still runs could not be read: {unread}"
        if not own:
            return None
        named = ", ".join(f"{j['job']} (runs until it is stopped)" if j["until_stopped"] else j["job"] for j in own)
        return f"{'jobs' if len(own) > 1 else 'a job'} of its own still {'run' if len(own) > 1 else 'runs'} on this host, and mx has no record of the session by which its end would follow: {named}"

    def closed(self, session: str, entry: dict) -> str:
        """Close an idle session's every pane and wait for its processes to exit: "" once none runs, else why not."""
        statuses = {p["status"] for p in entry["processes"]}
        if "waiting" in statuses:
            return f"it is blocked in its terminal ({entry.get('waiting_for') or 'waiting'}); answer it there first"
        if statuses & set(RUNNING):
            return "it is at work, or a shell or an agent it left in the background still runs"
        code, answer = self.panes.close_panes({"unit": session})
        if code != 200:
            return f"its process runs, and could not be closed: {answer['error']}"
        deadline = time.monotonic() + CLOSE_WAIT
        while self.sources.registry().get(session):
            if time.monotonic() > deadline:
                return f"its panes were closed ({', '.join(answer['closed'])}), but a process of it still ran after {CLOSE_WAIT:g} s"
            time.sleep(0.2)
        return ""

    def move_profile(self, body: dict) -> tuple[int, dict]:
        """Move the unit's session to another profile of this host (`to`, its directory) and resume it there: an idle
        one's panes closed and its process waited out first, an ended one as it is; refused as a release refuses it, but for
        a running job, which stays on this host with it. The target gets a copy of the session's newest transcript, the
        directory beside it and its page directory, the transcript made the newest so that every resume picks it; nothing
        under the profile it leaves is touched. Answers as /api/resume does, with "moved" (the target's account) once the
        copy is made, whether or not the resume ran."""
        session = str(body["unit"])
        if why := id_refusal(session):
            return 400, {"error": "the loose pages are of no session" if session == LOOSE else why}
        to = expanded(str(body.get("to") or ""))
        if not to.is_absolute() or not self.sources.is_account(to):
            return 400, {"error": f"{to} is no profile of this host's"}
        if not self.starts.starting.acquire(blocking=False):
            return 409, {"error": BUSY}
        try:
            if why := self.leave_refusal(session):
                return 409, {"error": why}
            if gone := self.panes.gone_to(session, closes=True):
                return gone
            source = self.front_end.newest(self.sources.own_transcripts(session))
            adapter, account = self.front_end.of(source), account_of(to)
            left = adapter.home_of(source)
            if account_of(left) == account:
                return 409, {"error": f"the session runs under {to} already"}
            if pane := self.starts.still_starting(session):
                return 409, {"error": f"the hub started the session in tmux pane {pane}, where it has not registered"}
            if (entry := self.sources.registry().get(session)) and (why := self.closed(session, entry)):
                return 409, {"error": why}
            others = [d for d in (left / PAGES / session, *self.pages.page_dirs(session)) if account_of(d.parents[1]) != account]
            if pages := next((d for d in others if d.is_dir()), None):
                shutil.copytree(pages, Path(account) / PAGES / session, dirs_exist_ok=True)
            local = adapter.bring(source, Path(account))  # after the pages: with it there, the session runs under the target already
            os.utime(local)  # copy2 kept the source's time; the copy is what the session continues from
            self.sources.transcripts[session] = local
            print(f"moved {session} from {left} to {account}", file=sys.stderr, flush=True)
            self.kept.disk.watch.ask(session, REGISTRY)
            code, answer = self.resumed(session, str(body.get("ask") or ""))
            return code, {**answer, "moved": account, "at": answer.get("at") or self.clock.time()}
        finally:
            self.starts.starting.release()

    def receive(self, body: dict) -> tuple[int, dict]:
        """Have a peer (`host`) release its sessions to this host, the unit's (`unit`) or every idle or ended one, then pull
        that host's copy once more and take over each session released. Answers {"released", "refused", "taken", "pulled"},
        the first two as the peer's release answered them, `taken` the sessions this host took over, `pulled` why the pull
        did not bring the releases, where it did not: those move here at the first pull that does, or at their resume."""
        host = str(body["host"])
        if host not in self.peers.sockets:
            return 400, {"error": f"this hub relays no host {host}, so it pulls no copy of its sessions to take one over from"}
        deadline = time.monotonic() + MOVE_WAIT
        left = lambda: max(1.0, deadline - time.monotonic())
        ask = {"to": self.sources.host, "accounts": [a.name for a in self.sources.accounts()], **({"unit": str(body["unit"])} if body.get("unit") is not None else {})}
        try:
            for again in (False, True):
                status, _, raw = self.peers.peer_request(host, "POST", "/api/release", {"Content-Type": "application/json",
                                              "X-Hub-Token": self.peers.peer_token(host, again)}, json.dumps(ask).encode(), left())
                if status != 403:  # a token the peer made anew since it was asked
                    break
            said = json.loads(raw)
        except (OSError, http.client.HTTPException, ValueError, KeyError) as e:
            return 502, {"error": f"{host} does not answer: {e}", "unreachable": True}
        if status != 200:
            return status, said
        released = said["released"]
        pulled = self.pull_releases(host, released, deadline) if released else ""
        taken = []
        if not self.starts.starting.acquire(timeout=left()):
            return 200, {**said, "taken": [], "pulled": "a start under way held this hub; each released session moves here at its resume"}
        try:
            for r in released:
                if self.take_over(r["unit"]) == host:
                    taken.append(r["unit"])
        finally:
            self.starts.starting.release()
        if host in self.peers.sockets:
            self.peers.ask_after_write(host, [u for r in released if (u := r.get("unit"))])
        if taken:
            self.kept.disk.watch.ask(*taken, UNITS)
        return 200, {**said, "taken": taken, "pulled": pulled, "at": self.clock.time()}

    def pull_releases(self, host: str, released: list[dict], deadline: float) -> str:
        """Run the pull until this host's copy of `host` holds every release it made (`released`, each with its "at"), up to
        PULL_TRIES times and until the deadline (time.monotonic()): "" once it does, else why not. A pull already under way
        may have begun before the release."""
        def missing() -> list[str]:
            out = []
            for r in released:
                found = self.owner.copied(host, r["unit"], Memo())
                said = found and self.owner.release_beside(found["transcript"])
                if not said or said["to"] != self.sources.host or said["at"] != r["at"]:
                    out.append(r["unit"])
            return out
        if not self.pull:
            return "this hub has no --pull, so the releases move here once the copies' own timer has pulled them"
        why = ""
        for _ in range(PULL_TRIES):
            if (wait := deadline - time.monotonic()) < 1:
                return why or "no time was left for a pull"
            try:
                run = subprocess.run(shlex.split(self.pull), capture_output=True, text=True, timeout=wait, check=False)
                why = f"the pull exited {run.returncode}: {run.stderr.strip()[-300:]}" if run.returncode else ""
            except (OSError, subprocess.TimeoutExpired) as e:
                why = f"the pull failed: {e}"
            if not (left := missing()):
                return ""
        return why or f"the pull did not bring the release of {', '.join(s[:8] for s in left)}"

    def take_over(self, session: str) -> str | None:
        """Take over a session another host released to this one, where a copy holds that release and this host's own
        transcripts do not hold the session but as one it released itself since, or as the copy a fork of it started from: its transcript and its agents' copied into
        this host's own `projects/`, its page directory into its own `session-pages/`, and its unit as the releasing host
        kept it. The host it was taken from, or None where nothing was taken. Called under `starting`."""
        mine = self.owner.release_beside(self.sources.transcript(session, Memo()))
        sources = self.owner.fork_sources()
        if self.sources.own_transcripts(session) and not mine and session not in sources:
            return None
        best = self.owner.released_here(session)
        if not best or (mine and best[1]["at"] <= mine["at"]):
            return None
        found, said = best
        if not (account := self.sources.own_account(found["account"])):
            print(f"not taking over {session}: it ran under ~/{found['account']}, which is no account of this host's", file=sys.stderr, flush=True)
            return None
        if (pages := found["copy"].root / found["account"] / PAGES / session).is_dir():
            shutil.copytree(pages, account / PAGES / session, dirs_exist_ok=True)
        try:
            self.front_end.base_harness.arrived(session, found["copy"].root / self.front_end.base_harness.IN_A_HOME)
            self.front_end.crossing.start_links()
        except OSError as e:  # the session goes on as a new one of mx's
            print(f"the record of {session}: {e}", file=sys.stderr, flush=True)
        local = self.front_end.of(found["transcript"]).bring(found["transcript"], account)  # after the pages and the record: with it here, neither is taken again
        if said["unit"] and said["unit"].get("key") == session:
            with self.kept.lock:
                self.kept.save(said["unit"])
            self.kept.opened.update(Path(m["path"]) for m in said["unit"].get("members", []) if m.get("path") and m.get("agent"))
        for path in self.sources.own_transcripts(session):  # the session is this host's again
            path.with_name(session + RELEASE).unlink(missing_ok=True)
        if sources.pop(session, None):
            write_json(self.kept.state / "fork-sources.json", sources)
        self.sources.transcripts[session] = local
        host = found["copy"].root.parent.name
        print(f"took over {session} from {host}", file=sys.stderr, flush=True)
        return host


def fetch(repo: Path, branch: str) -> str:
    """Fetch the branch from the repo's origin: "" where it was, else a note that the branch is as last fetched."""
    try:
        run = subprocess.run(["git", "-C", str(repo), "fetch", "--quiet", "origin", branch], capture_output=True, text=True,
                             timeout=FETCH_WAIT, check=False, env=git_env())
        why = run.stderr.strip()[-200:] if run.returncode else ""
    except subprocess.TimeoutExpired:
        why = f"no answer within {FETCH_WAIT} s"
    return f"; origin could not be fetched ({why}), so it is as last fetched" if why else ""


def slots() -> dict | None:
    if keeps_room():
        return None  # its workers ask for room and take no slots, so all would seem free
    try:
        said = subprocess.run(["host-slots", "count"], capture_output=True, text=True, timeout=5, check=True).stdout.split()
        return {"held": int(said[0]), "slots": int(said[1])}
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):  # no host-slots here, or one that says nothing
        return None


def keeps_room() -> bool:
    """Whether this machine keeps the list of heavy runs, by `room`'s own code."""
    return load_command("room").kept()
