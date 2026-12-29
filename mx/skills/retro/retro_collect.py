"""Gather what a retro reads, for the period since a given start, into a run directory outside
every git work tree: `retro_run.py`'s collect stage. What it writes there:

- `sessions/<id>.md`: a digest of every interactive session with an entry in the period, from
  every home given (`base_harness.recording_homes`), holding the period's days alone; in a repo retro, of those
  alone that worked in the repos its tracker plans (`Worked`). A digest keeps the user's messages
  verbatim, pasted text clipped; every tool call's input, error and denial in full, and which calls
  the auto mode classifier allowed; the model's text; and the session page's turn records. It
  keeps no tool output. Beside them it marks interrupts, rewinds, messages queued while the agent
  worked, hook send-backs, context compactions and how long each turn took.
- `sample/<id>.md`: digests of about 20 older sessions, from two to eight weeks before the end
  of the period, drawn at random, weighted to sessions with more of the user's messages; in a repo
  retro, from those that worked in its repos.
- `sessions.jsonl`: one row per digest above: id, profile, project, start, end, the user's messages,
  and which of the two it is in.
- `git/<repo>.md` for each repo: its commits in the period with their messages, its reverts,
  and, where the repo holds an agent repo, the tickets filed, every status change, the tickets
  deleted, and the worker reports committed in the period; and `versions.md`.
- `todo/<repo>/<file>`: each repo's TODO files, where the user jots quick thoughts, ideas and
  priorities, mostly gitignored, as they stand at collect time: every file at the repo's root
  named `TODO` or `todos`, in any case and with or without an extension.
- `proposed.md` and `in-flight.md`, given an agent repo: its commit at collect time and the slugs
  of the tickets proposed, and of those in flight (open, claimed or review), at that commit, each
  as it stood in `proposed/<slug>.md` and `in-flight/<slug>.md`.
- `permissions/<profile>/`, what a workflow retro reads beside them, for each home whose base harness
  says what its sessions may do unasked: `rules.json`, the permission rules and auto mode settings of
  the profile's own settings files; and `auto-mode.json`, the effective auto mode config, or
  `auto-mode.failed` saying why there is none.
- `touched.md`: the files the period's commits touched in the repos whose code the lens pass
  reads.
- `prompting/`, how the user prompted in the last month: each session's conversation, their messages and, between them, the
  agent's first and last text, in `batches.json`'s batches; `messages.jsonl`, each message of theirs with what stood around
  it; `answers.json`, their answers to the session page's questions; and `readings.jsonl`, what the last run's models said of
  the messages, so that none is read twice.

Digests are cached per session in the cache directory and digested again only once the
transcript or its session page changed.
"""

from __future__ import annotations

import itertools
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import NamedTuple

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "session-page"))
import session_page  # noqa: E402  what counts as the user's own message, as the session page reads it
from base_harness import Session, permissions, read_transcript, recorded_sessions, title as kept_title  # noqa: E402
from transcripts import flat  # noqa: E402
import prompting  # noqa: E402
import ticket_files  # noqa: E402  the repo list, as the tracker reads it
import tracker  # noqa: E402  a ticket file and the repo list, as the tracker reads them
from history import Repo, first_parents  # noqa: E402

SAMPLE_SIZE = 20
SAMPLE_WINDOW = (timedelta(weeks=2), timedelta(weeks=8))  # how far before the period's end
PASTE_CLIP = 600  # pasted text in a message of the user's
REPLY_CLIP = 1200  # the agent's text in a conversation of the prompting stage's
# A denial in a transcript that predates `toolDenialKind`: the harness's own wordings, not a shell's "Permission denied".
DENIAL = re.compile(r"^(Permission to use \S+ has been denied|The user doesn't want to proceed)")
CLASSIFIER_ALLOWED = "[classifier allowed]"  # a digest's mark on a call auto mode's classifier let run
# An absolute path, or one from the home, as a word of a command or of a file's text.
NAMED_PATH = re.compile(r"(?<![\w.~/$-])~?/[^\s\"'`;|&<>(){}\[\],]*")
# A tool input's field that holds a path and nothing else, or a list of them, by its name: `file_path`, `paths`, `cwd`.
PATH_FIELD = re.compile(r"(paths?|files?|cwd|dir|directory)$", re.I)
PASTED = re.compile(r"(<pasted_content\b[^>]*>)(.*?)(</pasted_content>)", re.S)
TODO_FILE = re.compile(r"todos?(\.\w+)?", re.I)  # a file name of the user's TODO files at a repo's root
IN_FLIGHT = tuple(s for s in tracker.STATUSES if s not in ("proposed", "done"))  # ruled on, not done yet


# ── what runs ────────────────────────────────────────────────────────────────


def collect_sessions(since: datetime, until: datetime, run: Path, cache: Path, homes: list[Path],
                     repos: list[Path], sample_seed: int | None = None, agent: Path | None = None,
                     worked: Worked | None = None, unprompted: Sequence[Path] = ()) -> None:
    """The digests, the git records, the versions and the tickets, written into `run`: of every
    session, or of the sessions alone that worked where `worked` says. What it writes of how the user prompts leaves
    out the sessions of the `unprompted` directories, each a project's, one above it, or one of `homes`."""
    digests = interactive_digests(homes, cache, repos, min(since, until - SAMPLE_WINDOW[1]))
    period, older = chosen(digests, since, until, worked)
    write_digests(run, since, period, weighted_sample(older, SAMPLE_SIZE, random.Random(sample_seed)))
    write_prompting(run, until, read_for_prompting(chosen(digests, until - prompting.READ, until, worked)[0], homes, unprompted))
    collect_git(since, run, repos, until)
    collect_todos(run, repos)
    (run / "versions.md").write_text(versions(since, until, period, repos))
    if agent:
        collect_tickets(run, agent)


def chosen(digests: list[Digest], since: datetime, until: datetime, worked: Worked | None) -> tuple[list[Digest], list[Digest]]:
    """The digests of the period, and those the older sample is drawn from; where `worked` is given,
    of the sessions alone that worked there, in the period or, for an older one, at any time."""
    def kept(d: Digest, first: datetime, last: datetime) -> bool:
        return worked is None or worked.by(d, first, last)

    period = [d for d in digests if d.end >= since and d.start <= until and kept(d, since, until)]
    ids = {d.sid for d in period}
    return period, [d for d in digests if d.sid not in ids and until - SAMPLE_WINDOW[1] <= d.start <= until - SAMPLE_WINDOW[0]
                    and kept(d, d.start, d.end)]


def write_digests(run: Path, since: datetime, period: list[Digest], sample: list[Digest]) -> None:
    """`sessions/<id>.md`, each digest of the period from the day `since` falls on, `sample/<id>.md`,
    and `sessions.jsonl`, a row per digest."""
    rows = []
    for where, chosen in (("sessions", period), ("sample", sample)):
        (run / where).mkdir(parents=True, exist_ok=True)
        for stale in (run / where).glob("*.md"):  # a run again into the same directory replaces its digests
            stale.unlink()
        for d in sorted(chosen, key=lambda d: d.start):
            (run / where / f"{d.sid}.md").write_text(d.since(since) if where == "sessions" else d.text)
            rows.append(dict(id=d.sid, set=where, profile=d.profile, project=d.cwd, start=stamp(d.start),
                             end=stamp(d.end), messages=d.messages))
    (run / "sessions.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))


def read_for_prompting(digests: list[Digest], homes: Sequence[Path], left_out: Sequence[Path]) -> list[Digest]:
    """The digests but those of a project in a directory of `left_out`, or of a home that is one."""
    out = {real_path(str(p)) for p in left_out}
    profiles = {home.name for home in homes if real_path(str(home)) in out}
    return [d for d in digests if d.profile not in profiles and not within(d.cwd, out)]


def write_prompting(run: Path, until: datetime, digests: list[Digest]) -> None:
    """`prompting/`, of the month's sessions, and what the last run that read their messages kept of their readings."""
    since = until - prompting.READ
    shutil.rmtree(run / "prompting", ignore_errors=True)  # a run again into the same directory replaces them
    (run / "prompting").mkdir()
    for d in digests:
        if text := prompting.conversation(d.sid, d.cwd, d.talk, since):
            (run / "prompting" / f"{d.sid}.md").write_text(text)
    said = [m for d in digests for m in prompting.messages(d.sid, d.talk, since)]
    (run / prompting.MESSAGES).write_text("".join(json.dumps(m, ensure_ascii=False) + "\n" for m in said))
    answers = [{**a, "session": d.sid} for d in digests for a in d.answers if parse_time(a["at"]) >= since]
    (run / prompting.ANSWERS).write_text(json.dumps(answers, ensure_ascii=False) + "\n")
    earlier = sorted(kept for kept in run.parent.glob(f"*/{prompting.READINGS}") if kept.parent.parent != run)
    if earlier:
        shutil.copy(earlier[-1], run / prompting.READINGS)


def collect_touched(since: datetime, until: datetime, run: Path, repos: list[Path]) -> None:
    """`touched.md`, of each repo's commits of the period and the files it tracks now."""
    read = {repo.resolve(): (git(repo, "log", "--branches", f"--since-as-filter={since.isoformat()}", f"--until={until.isoformat()}",
                                 "--format=", "--name-only", "-z").split("\0"),
                             git(repo, "ls-files", "-z").split("\0")) for repo in repos}
    run.mkdir(parents=True, exist_ok=True)
    (run / "touched.md").write_text(touched(since, until, read))


def touched(since: datetime, until: datetime, repos: Mapping[Path, tuple[list[str], list[str]]]) -> str:
    """Per repo, from the paths its commits touched, once per commit, and the files it tracks: those
    touched that it still tracks, by how many of the commits touched each, most first."""
    out = ["# Files the period's commits touched", "",
           f"From {stamp(since)} to {stamp(until)}, on any local branch; each file a repo still tracks, with how many "
           f"of the period's commits touched it."]
    for repo, (paths, tracked) in repos.items():
        counts = Counter(filter(None, paths))
        out += ["", f"## {repo}", "",
                *(f"- {counts[path]} {path}" for path in sorted(counts.keys() & set(tracked), key=lambda p: (-counts[p], p)))]
    return "\n".join(out) + "\n"


def latest_commit(repos: list[Path], since: datetime) -> str:
    return newest({repo.resolve(): commits(repo, since) for repo in repos})


def newest(repos: Mapping[Path, list[dict]]) -> str:
    """The newest of the repos' commits, each repo's given newest first, or "" when there is none."""
    found = [(parse_time(rows[0]["date"]), rows[0]["sha"], repo) for repo, rows in repos.items() if rows]
    if not found:
        return ""
    at, sha, repo = max(found, key=lambda f: f[0])
    return f"a commit at {stamp(at)} in {repo} ({sha[:7]})"


def collect_git(since: datetime, run: Path, repos: list[Path], until: datetime | None = None) -> None:
    """`git/<repo>.md` for each repo: its commits since `since`, and its agent repo's tickets."""
    (run / "git").mkdir(parents=True, exist_ok=True)
    for repo, name in zip(repos, repo_names(repos)):
        (run / "git" / f"{name}.md").write_text(git_record(repo, since, until))


def collect_todos(run: Path, repos: list[Path]) -> None:
    """`todo/<repo>/<file>`: a copy of each TODO file at each repo's root."""
    shutil.rmtree(run / "todo", ignore_errors=True)  # a run again into the same directory takes them as they are now
    for repo, name in zip(repos, repo_names(repos)):
        for todo in sorted(p for p in repo.iterdir() if TODO_FILE.fullmatch(p.name) and p.is_file()):
            (run / "todo" / name).mkdir(parents=True, exist_ok=True)
            shutil.copy(todo, run / "todo" / name / todo.name)


def repo_names(repos: list[Path]) -> list[str]:
    """Each repo's name in the run directory: its directory's, without a leading dot.
    Where an earlier repo was given that name, the first free number from 2 on is added."""
    out: list[str] = []
    for repo in repos:
        name = given = repo.resolve().name.lstrip(".")
        n = 1
        while given in out:
            n += 1
            given = f"{name}-{n}"
        out.append(given)
    return out


def merges(repos: list[Path], since: datetime, trunks: dict[Path, str]) -> int:
    """How many merges the repos' trunks took since `since`. A repo's trunk is the branch `trunks`
    names for it, else the one its origin/HEAD names, else main or master."""
    return sum(merges_into_trunk(ticket_files.git_at(repo), trunks.get(repo.resolve()) or ticket_files.git_at(repo).origin_head(), since) for repo in repos)


def merges_into_trunk(repo: Repo, trunk: str | None, since: datetime) -> int:
    """The merge commits on the trunk's first-parent line committed since `since`, its local branch's
    and origin's, so a commit of a branch the merge brought in counts for none. The trunk is main or
    master where `trunk` names none; exits naming a repo that has no such branch."""
    refs = next(filter(None, (tracker.integration_refs(repo, b) for b in ([trunk] if trunk else ["main", "master"]))), None)
    if not refs:
        sys.exit(f"{repo.top} has no trunk to count merges on: name its `integration` in the repo list, "
                 f"or let origin/HEAD name it (`git remote set-head origin --auto`)")
    line = {sha for ref in refs for sha in first_parents(repo, ref)}
    made = repo.commits(*line)
    return sum(len(made[sha].parents) > 1 and made[sha].committed >= int(since.timestamp()) for sha in line)


def refuse_inside_git(*directories: Path) -> None:
    """Exit, writing nothing, when a directory is or would be inside a git work tree."""
    for directory in directories:
        existing = next(p for p in (directory.resolve(), *directory.resolve().parents) if p.exists())
        inside = subprocess.run(["git", "-C", str(existing), "rev-parse", "--is-inside-work-tree"],
                                capture_output=True, text=True)
        if inside.stdout.strip() == "true":
            sys.exit(f"{directory} is inside a git work tree; a retro's run and cache stay outside every repo")


def refuse_unless_git(repos: list[Path]) -> None:
    """Exit, writing nothing, when a repo given is no git repo."""
    for repo in repos:
        if subprocess.run(["git", "-C", str(repo), "rev-parse"], capture_output=True).returncode != 0:
            sys.exit(f"{repo} is no git repo")


# ── permissions ──────────────────────────────────────────────────────────────


def collect_permissions(run: Path, homes: list[Path]) -> None:
    """`permissions/<profile>/` for each of `homes`, in place of what an earlier collect wrote there."""
    for home in homes:
        out = run / "permissions" / home.name.lstrip(".")
        shutil.rmtree(out, ignore_errors=True)
        for name, text in permissions(home, cwd=run).items():
            out.mkdir(parents=True, exist_ok=True)
            (out / name).write_text(text)


# ── the tickets ──────────────────────────────────────────────────────────────


def collect_tickets(run: Path, agent: Path) -> None:
    """The agent repo's tickets as they stand at its commit now, as `ticket_lists` has them."""
    sha = git(agent, "rev-parse", "HEAD").strip()
    found = subprocess.run(["git", "-C", str(agent), "grep", "-l", "-z", "-E", f"^status: *({'|'.join(('proposed', *IN_FLIGHT))}) *$",
                            sha, "--", "tickets/*.md"], capture_output=True, text=True)
    if found.returncode > 1:  # 1 is git grep finding nothing
        raise subprocess.CalledProcessError(found.returncode, found.args, found.stdout, found.stderr)
    texts = {Path(path).stem: git(agent, "show", f"{sha}:{path}")
             for path in sorted(line.split(":", 1)[1] for line in found.stdout.split("\0") if line)}
    for name in ("proposed", "in-flight"):
        (run / name).mkdir(parents=True, exist_ok=True)
    for path, text in ticket_lists(agent, sha, texts).items():
        (run / path).write_text(text)


def ticket_lists(agent: Path, sha: str, texts: Mapping[str, str]) -> dict[str, str]:
    """What a run directory holds of the agent repo's tickets, given their texts at `sha` by slug:
    those proposed, by slug in `proposed.md` and each in `proposed/<slug>.md`, and those in flight, in
    `in-flight.md` and `in-flight/<slug>.md`."""
    tickets = [tracker.read(Path(f"{slug}.md"), text) for slug, text in texts.items()]
    out = {}
    for name, title, statuses in (("proposed", "Proposed tickets", ("proposed",)), ("in-flight", "Tickets in flight", IN_FLIGHT)):
        listed = [t for t in tickets if t.status in statuses]
        out |= {f"{name}/{t.slug}.md": texts[t.slug] for t in listed}
        out[f"{name}.md"] = "\n".join([
            f"# {title} ({len(listed)})", "",
            f"The agent repo `{agent}` at {sha}, when the run collected. Each ticket, as it stood then, is "
            f"`{name}/<slug>.md`.", "",
            *(f"- {t.slug}" + ("" if name == "proposed" else f": {t.status}") for t in listed)]) + "\n"
    return out


class Plan(NamedTuple):
    """The repos of an agent repo's repo list, by their paths, split by whether its retro reads them."""
    read: list[Path]
    left_out: list[Path]
    """One whose table says `retro = false`, and one with an agent repo of its own, which its own tracker's retro reads."""
    trunks: dict[Path, str]
    """The trunk each table names, by its repo's path."""


def planned(agent: Path) -> Plan:
    """The agent repo's repo list, as its retro reads it; exits when the list cannot be read."""
    root = agent / tracker.TICKETS.name
    try:
        tables = ticket_files.repo_list(root).values()
    except tracker.Refused as refused:
        sys.exit(str(refused))
    listed = {ticket_files.listed_path(root, table): table for table in tables}
    return plan(listed, {path for path in listed if (path / "agent" / ".git").exists()})


def plan(listed: Mapping[Path, dict], own_tracker: set[Path]) -> Plan:
    """The listed repos' tables, by path, split by what the retro reads; `own_tracker` holds those
    with an agent repo of their own."""
    read = [path for path, table in listed.items() if table.get("retro", True) and path not in own_tracker]
    return Plan(read, [path for path in listed if path not in read],
                {path: table["integration"] for path, table in listed.items() if table.get("integration")})


# ── which sessions ───────────────────────────────────────────────────────────


def interactive_digests(homes: list[Path], cache: Path, repos: list[Path], since: datetime) -> list[Digest]:
    """The digest of every interactive session whose transcript was written to since `since`, but one that ran in a
    temporary directory, where a test or a repro starts sessions nobody types in."""
    recorded = [s for home in homes for s in recorded_sessions(home) if s.transcript.stat().st_mtime >= since.timestamp()]
    return [d for d in digest_all(recorded, cache, repos) if d.interactive and d.text and not within(d.cwd, TEMPORARY)]


def real_path(path: str) -> Path:
    return Path(os.path.realpath(os.path.expanduser(path)))


TEMPORARY = {real_path(p) for p in ("/tmp", "/var/tmp", tempfile.gettempdir())}


def within(path: str, directories: Collection[Path]) -> bool:
    """Whether `path` is one of `directories`, each a real path, or inside one."""
    return bool(path) and any(real_path(path).is_relative_to(d) for d in directories)


@dataclass(frozen=True)
class Worked:
    """Where a session has to have worked to count for a tracker's repos: inside one of them, the
    project's own repo, whose root is the project root, among them; inside a worktree git lists for
    one; or inside a directory beside one named `<repo>-<anything>` that no longer exists, which is
    what a worktree made beside the repo leaves once it is removed. A path inside a repo the
    tracker's retro leaves out counts for none, also where that repo sits inside one it reads."""
    roots: tuple[Path, ...]
    repos: tuple[Path, ...]
    left_out: tuple[Path, ...] = ()
    real: Callable[[str], Path] = real_path
    """A path as it resolves now, so one through a symlink counts where the link points."""
    stands: Callable[[Path], bool] = Path.exists

    @staticmethod
    def of(repos: list[Path], left_out: list[Path] = ()) -> Worked:
        return Worked(tuple(w for r in repos for w in worktrees(r)), tuple(r.resolve() for r in repos),
                      tuple(r.resolve() for r in left_out))

    def by(self, d: Digest, first: datetime, last: datetime) -> bool:
        """Whether the session, on a day from `first` to `last`, ran there or made a tool call naming
        a path there."""
        days = [t.astimezone(UTC).date().isoformat() for t in (first, last)]
        return any(self.holds(p) for day, paths in d.paths.items() if days[0] <= day <= days[1] for p in paths)

    def holds(self, path: str) -> bool:
        p = self.real(path)
        if inside := [r for r in (*self.roots, *self.left_out) if p.is_relative_to(r)]:
            return max(inside, key=lambda r: len(r.parts)) in self.roots  # the innermost repo decides
        for repo in self.repos:
            if p.is_relative_to(repo.parent) and p != repo.parent:
                beside = repo.parent / p.relative_to(repo.parent).parts[0]
                if beside.name.startswith(f"{repo.name}-") and not self.stands(beside):
                    return True
        return False


def worktrees(repo: Path) -> list[Path]:
    """The repo's main checkout and every worktree of it, resolved."""
    listed = git(repo, "worktree", "list", "--porcelain").splitlines()
    return [Path(line.split(" ", 1)[1]).resolve() for line in listed if line.startswith("worktree ")]


def weighted_sample(digests: list[Digest], k: int, rng: random.Random) -> list[Digest]:
    """`k` digests drawn without replacement, each with odds proportional to the user's messages in
    it (Efraimidis and Spirakis' keys)."""
    keyed = [(rng.random() ** (1 / d.messages), d) for d in digests if d.messages > 0]
    return [d for _, d in sorted(keyed, key=lambda kd: kd[0], reverse=True)[:k]]


# ── the digest, and its cache ────────────────────────────────────────────────


@dataclass
class Digest:
    sid: str
    profile: str
    cwd: str
    start: datetime
    end: datetime
    interactive: bool
    messages: int
    text: str
    versions: dict[str, dict[str, list[str]]] = field(default_factory=dict)  # Claude Code version: day: [first, last seen]
    models: dict[str, dict[str, list[str]]] = field(default_factory=dict)  # model: day: [first, last seen]
    days: dict[str, int] = field(default_factory=dict)  # each day's heading: where in `text` it starts
    paths: dict[str, list[str]] = field(default_factory=dict)  # day: the working directories and the paths its tool calls named
    page_at: int = 0  # where in `text` the days end and the session page's records begin
    talk: list[list[str]] = field(default_factory=list)  # the conversation alone (`prompting.Talk`), of the agent's texts between two messages the first and the last
    answers: list[dict] = field(default_factory=list)  # what the user answered to the session page's questions with options (`answered`)

    def since(self, start: datetime) -> str:
        """The digest from the day `start` falls on: its header, a line naming the days before,
        then the rest. A session that went on for weeks is otherwise read again every week."""
        first = start.astimezone(UTC).date()
        before = sorted(d for d in self.days if d < first.isoformat())
        if not before:
            return self.text
        after = [o for d, o in self.days.items() if d >= first.isoformat()]
        head = self.text[:min(self.days.values())]
        gap = f"\n(left out: {before[0]} to {first - timedelta(days=1)}, the days before the period)\n"
        return head + gap + self.text[min(after, default=self.page_at):]

    def to_json(self) -> dict:
        return {**self.__dict__, "start": stamp(self.start), "end": stamp(self.end)}

    @staticmethod
    def from_json(d: dict) -> Digest:
        return Digest(**{**d, "start": parse_time(d["start"]), "end": parse_time(d["end"])})


def digest_all(recorded: list[Session], cache: Path, repos: list[Path]) -> list[Digest]:
    """Each session's digest, from the cache where its key still matches, else digested now
    and cached."""
    cache.mkdir(parents=True, exist_ok=True)
    out, todo = [], []
    for s in recorded:
        records = page_records(s, repos)
        key = cache_key(s.transcript, records)
        cached = cache / f"{s.home.name}-{s.id}.json"
        if cached.exists() and (hit := json.loads(cached.read_text()))["key"] == key:
            out.append(Digest.from_json(hit["digest"]))
        else:
            todo.append((s, records, key, cached))
    pool = ProcessPoolExecutor(min(8, os.cpu_count() or 1)) if len(todo) > 4 else _Inline()
    try:
        for (_, _, key, cached), d in zip(todo, pool.map(digest, [s for s, *_ in todo], [r for _, r, *_ in todo])):
            if d is not None:
                cache_digest(cached, key, d)
                out.append(d)
    finally:
        pool.shutdown(cancel_futures=True)  # on a stop, the queued digests are cancelled and those under way finished
    return out


def cache_digest(cached: Path, key: list, d: Digest) -> None:
    """Write a cached digest whole or not at all: a run stopped mid-write leaves the old file or none."""
    partial = cached.with_suffix(".partial")
    partial.write_text(json.dumps({"key": key, "digest": d.to_json()}))
    partial.replace(cached)


class _Inline:
    def shutdown(self, cancel_futures: bool = False) -> None:
        pass

    @staticmethod
    def map(f, *items):
        return map(f, *items)


CACHE_FORMAT = 15  # raised when what a cached digest holds changes, so every cached digest is redone


def cache_key(transcript: Path, records: list[Path]) -> list:
    """What a digest is digested from, by size and modification time, and the digest's format."""
    return [CACHE_FORMAT, *([str(p), p.stat().st_size, p.stat().st_mtime_ns] for p in (transcript, *records))]


def page_records(session: Session, repos: list[Path]) -> list[Path]:
    """The session page's records of a session: `session.md` and its turn records, where the
    home the session is recorded in keeps them, else as committed in the agent repo
    of the project its working directory is in, else in that of any repo given."""
    sid = session.id
    cwd = first_cwd(session.transcript)
    candidates = [session_page.pages_directory(session.home, sid)]
    if cwd and Path(cwd).is_dir() and (agent := session_page.agent_repo_at(Path(cwd))) is not None:
        candidates.append(agent / session_page.SESSIONS.name / sid)
    candidates += [r / "agent" / session_page.SESSIONS.name / sid for r in repos]
    for d in candidates:
        if d.is_dir():
            return [p for p in [d / "session.md", *sorted((d / "turns").glob("*.md"))] if p.is_file()]
    return []


def first_cwd(transcript: Path) -> str:
    with transcript.open() as f:
        for line in f:
            if m := re.search(r'"cwd":"((?:[^"\\]|\\.)*)"', line):
                return json.loads(f'"{m.group(1)}"')
    return ""


def digest(session: Session, records: list[Path]) -> Digest | None:
    entries = read_transcript(session.transcript)
    return digest_of(session.id, session.home.name, kept_title(session.transcript, entries), entries,
                     {f"{r.parent.name + '/' if r.parent.name == 'turns' else ''}{r.name}": r.read_text() for r in records},
                     answered(entries, [r for r in records if r.parent.name == "turns"]))


def answered(entries: list[dict], records: list[Path]) -> list[dict]:
    """What the user answered to each question with options that a turn's record asks: when, the question, their words and which of
    `prompting.KINDS` they are. Their words are the first line of theirs that names the question after it was asked, a
    "wait what" too, else what a later record says they answered."""
    turns = []
    for record in records:
        try:
            turns.append(session_page.read_turn(record))
        except session_page.RecordError:  # one an earlier mx wrote, whose questions no chart counts
            continue
    if not turns:
        return []
    wrote = session_page.written_at(entries, records[0].parent.parent, turns)
    at = {t.number: min(filter(None, (wrote.get(t.number), t.written)), default=None) for t in turns}
    typed = [(when, tag, words) for when, text in session_page.said(entries) for tag, words in session_page.ANSWER_LINE.findall(text)]
    out = []
    for turn in turns:
        for q in turn.questions:
            if not getattr(q, "options", ()) or (asked := at[turn.number]) is None:
                continue
            line = next(((when, words) for when, tag, words in typed if tag == q.tag and when > asked), None)
            record = next(((at[t.number], t.answered[q.tag]) for t in turns
                           if q.tag in t.answered and not prompting.UNANSWERED.match(t.answered[q.tag])), None)
            when, words = line or record or (None, "")
            if when:
                out.append({"at": stamp(when), "question": q.headline, "text": words, "typed": line is not None,
                            "took": prompting.took(line[1] if line else "", record[1] if record else "", [o.letter for o in q.options])})
    return out


def digest_of(sid: str, profile: str, title: str, entries: list[dict], records: Mapping[str, str], answers: list[dict] | None = None) -> Digest | None:
    """A session as the retro reads it, from its transcript's entries in the common shape: the user's
    messages, the model's text, every tool call's input, errors, denials and hook send-backs, each
    under its time, then the session page's `records`, by file name. None for a transcript with no
    timed entry."""
    times = [parse_time(e["timestamp"]) for e in entries if e.get("timestamp")]
    if not times:
        return None
    lines: list[str] = []
    headings: dict[str, int] = {}  # each day's heading: its index in `lines`
    day = None
    calls: dict[str, str] = {}
    called: dict[str, int] = {}  # each call's line in `lines`
    parents: Counter = Counter()
    versions: dict[str, dict[str, list[str]]] = {}
    models: dict[str, dict[str, list[str]]] = {}
    messages = 0
    paths: dict[str, set[str]] = {}
    local = session_page.local_commands(entries)
    talk: list[list[str]] = []

    def says(at: datetime | None, who: str, text: str) -> None:
        if at is None:
            return
        if who == "A" and [one[1] for one in talk[-2:]] == ["A", "A"]:
            talk.pop()
        talk.append([stamp(at), who, clip(text, REPLY_CLIP) if who == "A" else text])

    def put(at: datetime | None, text: str) -> None:
        nonlocal day
        if at is not None and at.date() != day:
            day = at.date()
            headings.setdefault(day.isoformat(), len(lines))  # a transcript's times may step back over midnight, and the day open twice
            lines.append(f"\n## {day.isoformat()}\n")
        lines.append(f"[{at:%H:%M}] {text}" if at else text)

    for e in entries:
        at = parse_time(e["timestamp"]) if e.get("timestamp") else None
        if at and isinstance(e.get("cwd"), str) and e["cwd"]:
            paths.setdefault(at.date().isoformat(), set()).add(e["cwd"])
        if at and e.get("version"):
            seen(versions, e["version"], at)
        kind = e.get("type")
        if kind == "assistant":
            message = e.get("message", {})
            if at and message.get("model") and message["model"] != "<synthetic>":
                seen(models, message["model"], at)
            for block in message.get("content") or []:
                if block.get("type") == "text" and block.get("text", "").strip():
                    put(at, f"A: {block['text'].strip()}")
                    says(at, "A", block["text"].strip())
                elif block.get("type") == "tool_use":
                    calls[block.get("id", "")] = block.get("name", "?")
                    if at:
                        paths.setdefault(at.date().isoformat(), set()).update(named_paths(block.get("input")))
                    put(at, f"→ {block.get('name', '?')} {json.dumps(block.get('input'), ensure_ascii=False)}")
                    called[block.get("id", "")] = len(lines) - 1
        elif kind == "system":
            sub = e.get("subtype")
            if sub == "stop_hook_summary" and (e.get("preventedContinuation") or e.get("hookErrors")):
                put(at, f"! STOP HOOK {'blocked' if e.get('preventedContinuation') else 'errored'}: "
                        f"{e.get('stopReason') or ''} {json.dumps(e.get('hookErrors') or [], ensure_ascii=False)}")
            elif sub == "api_error":
                put(at, f"! API ERROR {json.dumps(e.get('error') or e.get('content') or '', ensure_ascii=False)}")
            elif sub == "turn_duration" and e.get("durationMs"):
                s = e["durationMs"] // 1000
                put(None, f"(turn took {s // 60}m{s % 60:02d}s)")
            elif sub == "compact_boundary":
                put(at, "(context compacted)")
        elif kind == "attachment":
            a = e.get("attachment", {})
            if a.get("type") == "hook_additional_context":
                put(at, f"! HOOK → agent: {flatten(a.get('content'))}")
            elif a.get("type") == "queued_command" and a.get("commandMode", "prompt") == "prompt" and "peers" not in e and (t := said(a.get("prompt"))):
                messages += 1
                put(at, f"USER (queued while the agent worked): {t}")
                says(at, "USER (queued while the agent worked)", t)
        elif kind == "user" and session_page.prompted(e):
            content = e.get("message", {}).get("content")
            for block in content if isinstance(content, list) else []:
                if isinstance(block, dict) and block.get("type") == "tool_result" and e.get("classifier_allowed") \
                        and (i := called.get(block.get("tool_use_id", ""))) is not None:
                    name = calls[block["tool_use_id"]]
                    lines[i] = lines[i].replace(f"→ {name} ", f"→ {name} {CLASSIFIER_ALLOWED} ", 1)
                if isinstance(block, dict) and block.get("type") == "tool_result" and block.get("is_error"):
                    name = calls.get(block.get("tool_use_id", ""), "?")
                    error = flatten(block.get("content"))
                    if e.get("toolDenialKind") or DENIAL.search(error):
                        put(at, f"! DENIED {name} ({e.get('toolDenialKind') or 'denial'}): {error}")
                    else:
                        put(at, f"! ERROR {name}: {error}")
            if e.get("isCompactSummary") or "peers" in e or e.get("origin", {}).get("kind", "human") != "human" or e.get("uuid") in local:
                continue
            text = flat(content)
            if text.lstrip().startswith("[Request interrupted"):
                put(at, "USER INTERRUPTED")
                says(at, "USER INTERRUPTED", "")
                continue
            if not (t := said(content)):
                continue
            messages += 1
            tag = "USER"
            if parent := e.get("parentUuid"):
                parents[parent] += 1
                if parents[parent] > 1:
                    tag = "USER REWOUND and re-sent (the agent's turn after the first send was abandoned)"
            put(at, f"{tag}: {t}")
            says(at, tag, t)

    interactive = any(e.get("entrypoint") == "cli" for e in entries)
    cwd = next((e["cwd"] for e in entries if isinstance(e.get("cwd"), str) and e["cwd"]), "")
    start, end = min(times), max(times)
    head = [f"# session {sid}", f"title: {title or '-'}",
            f"project: {cwd or '-'}", f"profile: {profile}",
            f"from {stamp(start)} to {stamp(end)}, {messages} messages of the user's",
            f"models: {', '.join(models) or '-'}", f"claude code: {', '.join(versions) or '-'}"]
    page = [f"\n## Session page: {name}\n\n{record.strip()}" for name, record in records.items()]
    text = "\n".join(head + lines + page) + "\n" if interactive else ""  # only interactive sessions are read
    starts = list(itertools.accumulate((len(line) + 1 for line in lines), initial=len("\n".join(head)) + 1))
    return Digest(sid=sid, profile=profile, cwd=cwd, start=start, end=end, interactive=interactive,
                  messages=messages, text=text,
                  versions=versions, models=models, days={d: starts[i] for d, i in headings.items()} if interactive else {},
                  page_at=starts[-1] - 1 if interactive else 0,
                  paths={day: sorted(named) for day, named in paths.items()} if interactive else {},
                  talk=talk if interactive else [], answers=answers or [])


def named_paths(value: object, field: str = "") -> Iterable[str]:
    """The paths in a tool call's input: a PATH_FIELD's whole, spaces included, and those
    NAMED_PATH finds in every other string."""
    if isinstance(value, str):
        whole = PATH_FIELD.search(field) and value.startswith(("/", "~/"))
        yield from [value] if whole else NAMED_PATH.findall(value)
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from named_paths(item, key)
    elif isinstance(value, list):
        for item in value:
            yield from named_paths(item, field)


def said(content: object) -> str:
    """A prompt of the user's as the session page reads it, each pasted block clipped first; empty for
    what the base harness writes as the user."""
    pasted = PASTED.sub(lambda m: m.group(1) + clip(m.group(2), PASTE_CLIP) + m.group(3), flat(content))
    if not (text := session_page.message_text(pasted)):
        return ""
    images = sum(1 for b in content if isinstance(b, dict) and b.get("type") == "image") if isinstance(content, list) else 0
    return text + " [image]" * images


def clip(s: str, n: int) -> str:
    s = s.strip()
    if len(s) <= n:
        return s
    head = n * 2 // 3
    return f"{s[:head]} […{len(s) - n} chars clipped…] {s[len(s) - (n - head):]}"


def flatten(content: object) -> str:
    """Any content's text, a tool result's included, which `transcripts.flat` leaves out."""
    if isinstance(content, list):
        return "\n".join(flatten(c) for c in content)
    if isinstance(content, dict):
        return content.get("text", "") if content.get("type", "text") == "text" else f"[{content.get('type')}]"
    return str(content or "")


def seen(record: dict[str, dict[str, list[str]]], key: str, at: datetime) -> None:
    """Note `key` as seen at `at`: the first and last time it was, per UTC day."""
    days, day, now = record.setdefault(key, {}), at.astimezone(UTC).date().isoformat(), stamp(at)
    first, last = days.get(day, [now, now])
    days[day] = [min(first, now), max(last, now)]


def parse_time(s: str) -> datetime:
    t = datetime.fromisoformat(s.replace("Z", "+00:00"))
    return t if t.tzinfo else t.replace(tzinfo=UTC)


def stamp(t: datetime) -> str:
    return t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


# ── git ──────────────────────────────────────────────────────────────────────

SEP, END = "\x1f", "\x1e"


def git(repo: Path, *args: str, given: str | None = None) -> str:
    """What git prints. A byte that is no UTF-8, which a diff or a file of any age may hold, reads as a replacement character."""
    return subprocess.run(["git", "-C", str(repo), *args], input=given, capture_output=True, text=True, errors="replace", check=True).stdout


def commits(repo: Path, since: datetime, *paths: str, until: datetime | None = None) -> list[dict]:
    """The commits on any local branch committed after `since` (and by `until`), newest first.
    `--since` alone stops at the first commit dated before it, which skips a commit of the period
    beneath one with an older date."""
    out = git(repo, "log", "--branches", f"--since-as-filter={since.isoformat()}",*([f"--until={until.isoformat()}"] if until else []),
              f"--format=%H{SEP}%cI{SEP}%an{SEP}%s{SEP}%b{END}",
              "--", *paths)
    rows = []
    for chunk in out.split(END):
        if chunk.strip():
            sha, date, author, subject, body = chunk.strip("\n").split(SEP)
            rows.append(dict(sha=sha, date=date, author=author, subject=subject, body=body.strip()))
    return rows


def git_record(repo: Path, since: datetime, until: datetime | None = None) -> str:
    """A repo's commits since `since`, and its agent repo's tickets, as `git/<repo>.md` holds them."""
    record = commit_record(repo.resolve(), since, commits(repo, since, until=until))
    return record + ("\n" + ticket_record(repo / "agent", since, until) + "\n" if (repo / "agent" / ".git").exists() else "")


def commit_record(repo: Path, since: datetime, rows: list[dict]) -> str:
    """A repo's commits in markdown, and its reverts."""
    out = [f"# {repo} since {stamp(since)}", "", f"## Commits ({len(rows)})", ""]
    for c in rows:
        out.append(f"- {c['sha'][:10]} {c['date']} {c['author']}: {c['subject']}")
        out += [f"  {line}" for line in c["body"].splitlines()]
    reverts = [c for c in rows if c["subject"].startswith("Revert") or "This reverts commit" in c["body"]]
    out += ["", f"## Reverts ({len(reverts)})", ""] + [f"- {c['sha'][:10]} {c['date']}: {c['subject']}" for c in reverts]
    return "\n".join(out) + "\n"


def ticket_record(agent: Path, since: datetime, until: datetime | None) -> str:
    """An agent repo's tickets in the period, and each worker report as committed."""
    changed = [(c, git(agent, "-c", "core.quotePath=false", "show", "--format=", "--no-renames", c["sha"], "--", "tickets"))
               for c in reversed(commits(agent, since, "tickets", until=until))]
    reports = [(c, path, git(agent, "show", f"{c['sha']}:{path}")) for c in reversed(commits(agent, since, "show/*/report.md", until=until))
               for path in git(agent, "show", "--format=", "--name-only", "-z", "--diff-filter=AM", c["sha"], "--", "show/*/report.md").split("\0") if path]
    return tickets_and_reports(agent, changed, reports)


def tickets_and_reports(agent: Path, changed: list[tuple[dict, str]], reports: list[tuple[dict, str, str]]) -> str:
    """The tickets the commits `changed`, each with its diff, oldest first: filed, every status change,
    deleted (dropped or retired, as the commit says); and each worker report, by its commit, path and text."""
    filed, changes, deleted = [], [], []
    for c, diff in changed:
        for path, before, after, status in file_diffs(diff):
            slug = Path(path).stem
            if status == "added":
                filed.append(f"- {slug} ({c['date']}, {c['subject']}): {after or '?'}")
            elif status == "deleted":
                deleted.append(f"- {slug} ({c['date']}, {c['subject']}): was {before or '?'}")
            elif before != after and (before or after):
                changes.append(f"- {slug} ({c['date']}, {c['subject']}): {before} → {after}")
    return "\n".join(["## Tickets", "", f"In `{agent}`.", "", f"### Filed ({len(filed)})", "", *filed, "",
                      f"### Status changes ({len(changes)})", "", *changes, "",
                      f"### Deleted ({len(deleted)})", "", *deleted, "",
                      f"## Worker reports ({len(reports)})", "",
                      *(f"### {path} ({c['date']}, {c['subject']})\n\n{text.strip()}" for c, path, text in reports)])


def file_diffs(diff: str) -> Iterable[tuple[str, str, str, str]]:
    """Per file in a diff: its path, the `status:` it had and has, and whether it was added,
    deleted or changed."""
    for part in re.split(r"^diff --git ", diff, flags=re.M)[1:]:
        path = re.search(r"^\+\+\+ (?:b/(.*)|/dev/null)$", part, re.M)
        old = re.search(r"^--- (?:a/(.*)|/dev/null)$", part, re.M)
        name = (path and path.group(1)) or (old and old.group(1)) or ""
        status = "added" if "\nnew file mode" in part else "deleted" if "\ndeleted file mode" in part else "changed"
        before = re.search(r"^-status: *(\S+)", part, re.M)
        after = re.search(r"^\+status: *(\S+)", part, re.M)
        yield name, before.group(1) if before else "", after.group(1) if after else "", status


# ── versions ─────────────────────────────────────────────────────────────────

PLUGIN = "mx/.claude-plugin/plugin.json"


def versions(since: datetime, until: datetime, period: list[Digest], repos: list[Path]) -> str:
    """`versions.md`, of the releases the period's commits to a repo's plugin manifest made."""
    releases = [(json.loads(git(repo, "show", f"{c['sha']}:{PLUGIN}")).get("version", "?"), c)
                for repo in repos if (repo / PLUGIN).exists() for c in reversed(commits(repo, since, PLUGIN, until=until))]
    return versions_record(since, until, period, releases)


def versions_record(since: datetime, until: datetime, period: list[Digest], releases: list[tuple[str, dict]]) -> str:
    """The mx releases committed in the period, each with its commit, and the Claude Code versions and models that ran in
    it, each with the first and last day it ran on. A day counts when an entry of that day falls in
    the period."""
    out = [f"# Versions since {stamp(since)}", "", "## mx releases", "",
           *(f"- {version} {c['sha'][:10]} ({c['date']}): {c['subject']}" for version, c in releases)]
    for title, attr in (("Claude Code", "versions"), ("Models", "models")):
        ran: dict[str, set[str]] = {}
        sessions: Counter = Counter()
        for d in period:
            for key, days in getattr(d, attr).items():
                inside = {day for day, (first, last) in days.items() if last >= stamp(since) and first <= stamp(until)}
                if inside:
                    ran.setdefault(key, set()).update(inside)
                    sessions[key] += 1
        out += ["", f"## {title}", ""]
        out += [f"- {k}: first seen {min(days)}, last seen {max(days)}, in {sessions[k]} sessions"
                for k, days in sorted(ran.items(), key=lambda kv: min(kv[1]))]
    return "\n".join(out) + "\n"
