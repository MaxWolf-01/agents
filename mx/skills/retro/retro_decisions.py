"""What a retro's run decides, as functions from values to values: whether it is due, the period and
terms it keeps, which stages run, where, and what each may touch, what a stage's output lacks, what the run
commits and files and when it refuses to. `retro_run.py`, and `placed.py` for the stages on another host, read what they take and do what they say.

A refusal is a SystemExit carrying its reason. A run's files are handed over as a `Read`.
"""

from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import on_host
import prompting
import report_page
import retro_collect
import qualified
from retro_collect import parse_time, stamp

HERE = Path(__file__).resolve().parent
MODEL = "claude-opus-5-5"
EFFORT = "high"
BACKSTOP = timedelta(days=14)  # a gated run with any commit since the period's start is due this long after it
APART = timedelta(days=3)  # a gated run is held until this long after the last start
RUN_NAME = "%Y-%m-%dT%H%M%SZ"  # a run's directory and its name in the log: the end of its period, in UTC
STARTED = re.compile(r"\S+ (\S+) started: ")  # a log line saying a run started, its run's name captured
STAGE_TIMEOUT = 4 * 3600  # seconds; a stage reading a heavy week runs about an hour
BATCH_CHARS = 300_000  # digest text one read-fresh reader reads
FIRST_WEEKS = 8  # how far back a repo retro's first run reads, given no --since; --first-weeks overrides it
LIMIT = 50  # findings and candidates a report holds at most, as REPORT.md's rules say
PREPARED = 3  # entries a report prepares a diff for at most, as REPORT.md's rules say
DIFFS = "diffs"  # in the run directory: `<id>/<repo>/`, the files an entry's prepared diff changes, as they would stand
PATCHES = "patches"  # in the run directory: the patch the run built of each, `<id>.patch`
BUILT = f"{PATCHES}/built.json"  # by entry, why no patch could be built, or ""
DIFFS_PATH = f"{qualified.RETRO}/diffs"  # in the agent repo: the patches of the report's prepared diffs
REPORT_PATH = f"{qualified.RETRO}/report.md"  # in the agent repo, which synthesis writes
MODEL_RUNS = HERE.parent / "model-runs" / "model-runs"
TAKE_UPS = "take-ups.json"  # in the run directory: the tickets synthesis asks the run to file for the user's take-ups
PROBE = HERE / "probe.py"
REPLAY = HERE / "replay.py"
READ_MESSAGES = HERE / "read_messages.py"
GIVE_UP = 3600  # seconds without a free host, on a clock that stands still while this host sleeps
SEND_AT_MOST = 100  # MB: a quarter of an hour on a phone hotspot at 100 KB/s
# How a stage starts its readers and waits on them. `spawn` holds a reader to what the environment says; `job wait`
# reads any file these options name.
READERS = (("command", "spawn *"), ("command", "job wait *"), ("refuse", "job wait *--log*"), ("refuse", "job wait *--status*"))
# `status` is left out: it refreshes the index, a write into the repo. `diff` is left out: given a
# path outside the work tree it diffs files from disk, `--no-index` or not, so it reads any file;
# `log -p` and `show` read the same history from the repo's objects alone.
GIT_READS = ("log", "show", "blame", "rev-parse", "rev-list", "merge-base", "ls-files", "ls-tree",
             "cat-file", "shortlog")

Read = Callable[[str], str | None]
"""The text of a file in the run directory by its path there, None where there is none."""


@dataclass(frozen=True)
class Stage:
    name: str
    owes: tuple[str, ...]
    """Files in the run directory the stage writes; `{batch}` stands for each batch's name."""
    fresh: bool = False
    """Confined to the run directory, which holds no earlier report while it runs."""
    model: str = MODEL
    """The model the stage and its readers run on; a run's --model overrides it for every stage."""
    effort: str = EFFORT
    runs: tuple[Path, ...] = ()
    """Scripts the stage may run, each given the run directory and nothing else."""
    script: Path | None = None
    """What the stage is in place of a model run with a prompt: a script given the run directory, which asks models itself, of its own choice."""
    prepares: bool = False
    """Whether it writes the files of the report's prepared diffs, which the run builds into patches before it checks the stage."""
    check: Callable[[Read], list[str]] | None = None
    """What is wrong with what the stage wrote in the run directory, beyond a file left out; a stage
    whose output fails it is run again on --resume."""


@dataclass(frozen=True)
class Kind:
    name: str
    """As the report's title, its commit and the stages' prompts name it."""
    stages: tuple[Stage, ...]


READ_FRESH = Stage("read-fresh", ("notes/{batch}.md", "notes/git.md"), fresh=True)
LENS_PASS = Stage("lens-pass", tuple(f"lens-pass/{lens}.md" for lens in
                                     ("architecture", "bloat", "tests", "footguns", "escaped-defects")), runs=(PROBE,))
FOLLOW_UP = Stage("follow-up", ("follow-up.md", "again.md"))
READING = Stage("read-messages", (prompting.CHARTS, prompting.HANDED_ON), script=READ_MESSAGES, check=prompting.misquoted)
PROMPTING = Stage("prompting", (prompting.PATTERNS,), runs=(REPLAY,), check=lambda read: prompting.problems(read, prompting.PATTERNS))
SYNTHESIZE = Stage("synthesize", ("report.md", "changes.md", TAKE_UPS), prepares=True,
                   check=lambda read: over_limit(read) + prepared_problems(read) + take_up_problems(read) + prompting.problems(read, "report.md"))
WORKFLOW = Kind("workflow retro", (
    READ_FRESH,
    READING,
    FOLLOW_UP,
    Stage("go-deep", ("deep/leading-words.md", "deep/permissions.md")),
    LENS_PASS,
    PROMPTING,
    SYNTHESIZE,
))
REPO = Kind("repo retro", (READ_FRESH, READING, FOLLOW_UP, LENS_PASS, PROMPTING, SYNTHESIZE))


# ── whether and over what it runs ────────────────────────────────────────────


@dataclass(frozen=True)
class Terms:
    """What a run is of and keeps to its end; its `run.json` holds them for a resumed one."""
    repo: Path
    since: datetime
    until: datetime
    focus: str
    seed: list[Path]
    base: str | None
    """The report's object id at HEAD when the run began."""

    def kept(self, code: Mapping[str, Path], repos: Sequence[Path]) -> str:
        """`run.json`'s text; `code` is the repos whose code the lens pass reads, by their names in
        the run directory, which `probe.py` reads there, and `repos` every repo it reads the git of."""
        return json.dumps(dict(repo=str(self.repo), since=stamp(self.since), until=stamp(self.until), focus=self.focus,
                               seed=[str(p) for p in self.seed], base=self.base, repos=[str(r) for r in repos],
                               code={name: str(path) for name, path in code.items()})) + "\n"


def period_start(kind: Kind, report: Path, last: datetime | None, until: datetime, since: datetime | None,
                 first_weeks: int) -> datetime:
    """Where a new run's period starts. `last` is the end of the last run committed to `report`; exits
    where there is none, no --since, and no first period to fall back on, as a workflow retro has none."""
    if since is None and last is None and kind is WORKFLOW:
        raise SystemExit(f"no earlier run of this retro in {report}'s history: pass --since")
    return since or last or until - timedelta(weeks=first_weeks)


def resumed(run: Path, kept: str | None, repo: Path, report: Path, base: str | None, since: datetime | None,
            focus: str, seed: list[Path], elsewhere: bool = False) -> Terms:
    """The terms of the run in `run`, from `kept`, its `run.json`. Exits when the run was of another
    repo, or when `report` was committed to since the run began, `base` being its object id now: the
    run's stages read the report as it was, and its commit would undo the change. One whose stages are
    `elsewhere`, on another host, is brought back all the same, and its commit is refused then."""
    if kept is None:
        raise SystemExit(f"{run} holds no run.json: no retro run finished collecting into it; start a new run")
    if since or focus or seed:
        raise SystemExit(f"{run} keeps its own period, focus and seed in run.json; --resume takes none of them")
    state = json.loads(kept)
    if state.get("repo") != str(repo):
        raise SystemExit(f"{run} is a run of {state.get('repo', 'a repo its run.json does not name')}, not of {repo}; start a new run")
    if base != state["base"] and not elsewhere:
        raise SystemExit(f"{report} was committed to since {run.name} began; start a new run, which reads it as it is")
    return Terms(repo, parse_time(state["since"]), parse_time(state["until"]), state["focus"],
                 [Path(p) for p in state["seed"]], state["base"])


def kept_repos(kept: str) -> list[Path]:
    """The repos a run was collected for, from its `run.json`; none in one written before it held them."""
    return [Path(p) for p in json.loads(kept).get("repos", [])]


def dirname(until: datetime) -> str:
    return until.astimezone(UTC).strftime(RUN_NAME)


def gate(needed: int, merged: int, since: datetime, now: datetime, starts: list[datetime],
         commit: str) -> tuple[str, str]:
    """Whether a run given --after-merges runs: why it is due and "", or "" and why it skips.
    `merged` is the merges its trunks took since `since`, `starts` when its earlier runs started,
    and `commit` the newest commit since `since` on a branch of its repos, "" for none."""
    if merged >= needed:
        due = f"{merged} merges into its trunks since {stamp(since)}"
    elif commit and now - since >= BACKSTOP:
        due = f"the {BACKSTOP.days}-day backstop, with {commit}"
    else:
        backstop = (f"its {BACKSTOP.days}-day backstop falls due at {stamp(since + BACKSTOP)}" if commit
                    else "with no commit since then, no backstop either")
        return "", f"{merged} of {needed} merges into its trunks since {stamp(since)}, and {backstop}"
    if starts and now < (free := max(starts) + APART):
        return "", f"due ({due}), but held until {stamp(free)}, {APART.days} days after its last start"
    return due, ""


def started(log: str) -> list[datetime]:
    """When each run a log names started, by its run's name: the end of its period, which is
    the moment a new run began. A message can run over several lines, a git command's error
    among them, and only a line that starts as one of the log's own is read."""
    return [datetime.strptime(m[1], RUN_NAME).replace(tzinfo=UTC) for line in log.splitlines() if (m := STARTED.match(line))]


def start_line(kind: Kind, terms: Terms, resume: bool, due: str) -> str:
    return (f"{'resumed' if resume else 'started'}: {kind.name} of {terms.repo}, {stamp(terms.since)} to {stamp(terms.until)}"
            + (f", focus: {terms.focus}" if terms.focus else "") + (f"; due: {due}" if due else ""))


def failure(e: Exception) -> str:
    """An exception as a run log's line says it: a git command with what it printed, anything else by its type."""
    if isinstance(e, subprocess.CalledProcessError):
        return f"{' '.join(map(str, e.cmd))} exited {e.returncode}: {(e.stderr or '').strip()}"
    return f"{type(e).__name__}: {e}"


# ── what it reads ────────────────────────────────────────────────────────────


def code_of(kind: Kind, repos: list[Path]) -> list[Path]:
    """Of the repos a run reads the git of, its own first, those whose code the lens pass reads."""
    return repos[:1] if kind is WORKFLOW else repos


@dataclass(frozen=True)
class Reach:
    """What a stage after read-fresh may reach beside its run directory."""
    read: list[Path]
    git: list[Path]
    """Where it may run git's read commands."""
    hidden: list[Path]
    """Directories inside `read` it may not read."""


def reach(kind: Kind, repos: list[Path], agents: list[Path]) -> Reach:
    """The repos, their agent repos and the skills, whose files the stages' prompts name, each path
    resolved. A repo retro reads the sessions worked in its repos as their digests in the run
    directory, and the session pages of its agent repos, which are of every session of the project,
    are hidden: git, which would show a committed page by its commit or blob, is not run in them, and
    their tickets are read as files."""
    read = list(dict.fromkeys((*repos, *agents, HERE.parent)))
    if kind is WORKFLOW:
        return Reach(read, read, [])
    return Reach(read, [d for d in read if d not in agents], [a / retro_collect.session_page.SESSIONS.name for a in agents])


def batches(rows: Iterable[dict], size: Callable[[str], int]) -> list[dict]:
    """The digests a run's `sessions.jsonl` rows name, in batches of about BATCH_CHARS: the period's,
    a project's sessions together and in order of their start, named `batch-01`, …; then the older
    sample's, in order of their start, named `sample-01`, …"""
    rows = list(rows)
    period = sorted((r for r in rows if r["set"] == "sessions"), key=lambda r: (r["project"], r["start"]))
    sample = sorted((r for r in rows if r["set"] == "sample"), key=lambda r: r["start"])
    return [*pack("batch", [f"sessions/{r['id']}.md" for r in period], size),
            *pack("sample", [f"sample/{r['id']}.md" for r in sample], size)]


def pack(prefix: str, digests: list[str], size: Callable[[str], int]) -> list[dict]:
    """The digests, in their order, in batches of at most BATCH_CHARS, but for a digest larger
    than that, which is a batch of its own."""
    packed: list[dict] = []
    for path in digests:
        chars = size(path)
        if not packed or packed[-1]["chars"] + chars > BATCH_CHARS:
            packed.append(dict(name=f"{prefix}-{len(packed) + 1:02d}", digests=[], chars=0))
        packed[-1]["digests"].append(path)
        packed[-1]["chars"] += chars
    return packed


def earlier_reports(current: str, comments: str, runs: Mapping[datetime, str]) -> dict[str, str]:
    """`previous/`, by file name: the report as it stands now, where there is one, verdicts since the
    last run included, with the user's open `comments` on its page, and the reports of earlier `runs`,
    each named for the end of its period."""
    return {**({"current.md": current, "comments.md": comments} if current else {}),
            **{f"{dirname(until)}.md": report for until, report in runs.items()}}


# ── the stages ───────────────────────────────────────────────────────────────


def stages_to_run(kind: Kind, resume: bool, read: Read, model: str, effort: str) -> list[Stage]:
    """The kind's stages in order, a resumed run's without those that are done; `model` and
    `effort`, where given, replace each stage's own."""
    return [replace(s, model=model or s.model, effort=effort or s.effort) for s in kind.stages
            if not resume or missing(s, read) or (s.check and s.check(read))]


def missing(stage: Stage, read: Read) -> list[str]:
    """The files the stage owes that the run directory lacks, or holds empty."""
    batched = any("{batch}" in p for p in stage.owes)
    names = [b["name"] for b in json.loads(read("batches.json"))] if batched else []
    owed = [p.format(batch=b) for p in stage.owes for b in (names if "{batch}" in p else [""])]
    return [p for p in owed if not read(p)]


def went_wrong(stage: Stage, status: int, read: Read) -> str:
    """What went wrong with a stage whose model run exited `status`, or nothing."""
    if status != 0:
        return f"exited {status}"
    if left := missing(stage, read):
        return f"left out {', '.join(left)}"
    if stage.check and (wrong := stage.check(read)):
        return f"wrote what fails its check: {'; '.join(wrong)}"
    return ""


def why_started(stage: Stage, ran: bool, read: Read) -> str:
    """Why a stage's model run is started, as `model-runs run --because` takes it; `ran`, whether it ran before."""
    if not ran:
        return "first"
    return "cut-off" if missing(stage, read) else "checks"


def held(stage: Stage, run: Path, within: Reach) -> list[str]:
    """What a stage and each of its readers may do, as `model-runs run`'s flags. It reads the run
    directory and, after read-fresh, what is `within` its reach; it writes in the run directory alone, and runs git
    without the options that write a file or read one outside the repo. Every other call is refused, since nobody is there to approve it."""
    needs = [("reads", run), ("writes", run)]
    if not stage.fresh:
        needs += [("reads", d) for d in within.read]
        # --output writes a file; blame's --contents reads any file on disk, a hidden one included.
        needs += [("refuse", f"git -C {d} * {option}*") for d in within.git for option in ("--output", "--contents")]
        needs += [("hides", h) for h in within.hidden]
        needs += [("command", f"git -C {d} {sub}{rest}") for d in within.git for sub in GIT_READS for rest in ("", " *")]
    if stage.runs:
        needs += [("command", f"{script} {run}") for script in stage.runs] + [("command-timeout", STAGE_TIMEOUT)]
    return [f"--{need}={value}" for need, value in needs]


def launch(stage: Stage, run: Path, held: list[str], place: Path, because: str) -> list[str]:
    """The command line of a stage's model run, which starts from none of the host's settings and does what it is
    `held` to, and starts its readers in `place`, waits on them and reads their reports.
    A stage that is a script is that script, whose models have no tools."""
    if stage.script:
        return [str(stage.script), str(run)]
    return ["bash", str(MODEL_RUNS), "run", "--site", f"retro-{stage.name}", "--kind", "understand", "--because", because,
            "--timeout", str(STAGE_TIMEOUT), "--unwaited", "--model", stage.model, "--effort", stage.effort, "--inherit", "nothing", *held,
            f"--reads={place / 'readers'}", *(f"--{need}={value}" for need, value in READERS)]


def environment(held: list[str], place: Path, path: str) -> dict[str, str]:
    """What a stage's environment adds to the run's, whose PATH is `path`. Its readers are `held` as it is, and their
    runs, their jobs and the tmux server they run on are in `place`, where neither it nor a reader may write but in the
    reader's own run: a job runs a file from there, and holds the whole environment in another as it starts."""
    return dict(GIT_OPTIONAL_LOCKS="0", PATH=f"{HERE.parents[1] / 'bin'}:{path}", SPAWN_NEEDS=json.dumps(held),
                SPAWN_STATE_DIR=str(place / "readers"), JOB_STATE_DIR=str(place / "jobs"), JOB_TMUX_SOCKET=str(place / "tmux"),
                MX_SPAWNED="1")  # its waits block in place, where the user's shell moves a long call to `job`


def prompt_values(kind: Kind, terms: Terms, run: Path, agent: Path, repos: list[Path]) -> dict[str, str]:
    """What the stages' prompts name, by the name each stands under in them."""
    return dict(run=str(run), repo=str(terms.repo), skills=str(HERE.parent), since=stamp(terms.since), until=stamp(terms.until),
                probe=f"{PROBE} {run}", replay=f"{REPLAY} {run}",
                kind=kind.name, agent=str(agent), repos="\n".join(f"- {r}" for r in repos),
                code="\n".join(f"- {r}" for r in code_of(kind, repos)),
                sessions="every interactive session of the user's, from every profile on this host" if kind is WORKFLOW
                         else "the user's interactive sessions that worked in its repos, listed below",
                sample=f"about {retro_collect.SAMPLE_SIZE} older sessions that started "
                       f"{retro_collect.SAMPLE_WINDOW[0].days // 7} to {retro_collect.SAMPLE_WINDOW[1].days // 7} "
                       f"weeks before the period's end",
                focus=f'The user named a focus for this run: "{terms.focus}".' if terms.focus else "The user named no focus for this run.")


def stage_prompt(stage: Stage, template: str, readers: str, values: Mapping[str, str]) -> str:
    """A stage's prompt, from its template and the one on readers that every stage's holds."""
    values = {**values, "stage": stage.name, "model": stage.model, "effort": stage.effort}
    return render(template, values | {"readers": render(readers, values)})


def render(template: str, values: dict[str, str]) -> str:
    """A stage's prompt with each `{{name}}` replaced by its value; an unknown name is an error."""
    return re.sub(r"\{\{(\w+)\}\}", lambda m: values[m.group(1)], template)


# ── where the stages run ─────────────────────────────────────────────────────


def picked_up(left: Path | None, host: str, resume: Path | None, since: datetime | None, focus: str, seed: Sequence[Path]) -> bool:
    """Whether a run given --place goes on with `left`, the run whose stages an earlier one left on `host`, unasked.
    Exits where it was asked for anything else, which would leave those stages there."""
    if left and (since or focus or seed or (resume and resume != left)):
        raise SystemExit(f"the stages of {left} are still on {host}: a run with --place and no --resume, "
                         f"--since, --focus or --seed brings them back first")
    return bool(left and not resume)


def isolated_host(account: str, targets: str, status: int, listing: str) -> str:
    """The host for a worker on `account` that keeps it from the user's own files: the first such one of `listing`, what
    `hosts place` printed, best first, as it exited `status`; empty where none is free now. Exits where none ever will be."""
    if account not in {target["account"] for target in json.loads(targets)}:
        raise SystemExit(f"no worker host is on the account {account or 'an empty --place names'}")
    if status not in (0, 3):
        raise SystemExit(f"`hosts place {account}` names no host for the stages; it says why above")
    return next((host for host, kept in (line.split("\t") for line in listing.splitlines()) if kept == "isolated"), "")


def given_up(host: str, tree: str, last_try: bool) -> str:
    return (f"{host} has not answered for {on_host.GIVE_UP // 60} minutes, or its home is locked; "
            + (f"the run is given up, and ~/{tree} stays there" if last_try else "the next run with --place looks for its stages there"))


def stages_command(repo: Path, run: Path, model: str, effort: str) -> list[str]:
    """What the other host runs, its script named by its path in mx."""
    return ["skills/retro/retro_run.py", str(repo), "--resume", str(run), "--stages-only",
            *(["--model", model] if model else []), *(["--effort", effort] if effort else [])]


def outside(home: Path, paths: Iterable[Path]) -> str:
    """Why `paths` cannot all go to another host, or nothing: its stages get a copy of this `home`, at the home's own path."""
    return next((f"{p} is outside {home}, whose copy is all the stages get on another host" for p in paths if not p.is_relative_to(home)), "")


def transferred(stats: str) -> int:
    """The bytes of the files `rsync --stats` says it sends."""
    return int(re.search(r"^Total transferred file size: (\d+) bytes", stats, flags=re.M)[1])


def megabytes(size: int) -> str:
    return f"{size / 1e6:.1f} MB"


def sending(host: str, sizes: Mapping[str, int]) -> str:
    """The run log's line on what goes to `host`, `sizes` giving the bytes of each part, the largest first."""
    parts = ", ".join(f"{part} {megabytes(size)}" for part, size in sorted(sizes.items(), key=lambda one: -one[1]))
    return f"to send to {host}: {megabytes(sum(sizes.values()))} ({parts})"


def too_much(sizes: Mapping[str, int], at_most: int, run: Path) -> str:
    """Why `run`, with `sizes` to send, does not start, or nothing."""
    if (total := sum(sizes.values())) <= at_most * 1e6:
        return ""
    return (f"{megabytes(total)} to send is more than the {at_most} MB --send-at-most allows, so nothing was sent; "
            f"with the same --place, --resume {run} --send-at-most {int(total / 1e6) + 1} goes on")


@dataclass(frozen=True)
class Ended:
    """How a run's stages ended on another host."""
    printed: str
    status: str
    """As `on_host.wait` gives it."""

    @property
    def ran(self) -> bool:
        """Whether the host holds something of theirs."""
        return self.status not in (on_host.GONE, on_host.FULL)

    def logged(self, run: str) -> list[str]:
        """The lines `run` logged there, less the one saying it was resumed."""
        return [line for line in self.printed.splitlines() if line.split(" ")[1:2] == [run] and " resumed: " not in line]

    def failed(self, host: str, lacking: Sequence[Stage]) -> str:
        """Why the run cannot go on with the stages it is still `lacking`, or nothing: a full host is tried again."""
        if not lacking or self.status == on_host.FULL:
            return ""
        how = {on_host.GONE: "left nothing there", "": "were cut off"}.get(self.status, f"exited {self.status}")
        return f"the stages on {host} {how}: {self.printed.rpartition(chr(10))[2] or 'they printed nothing'}"


# ── what synthesis wrote ─────────────────────────────────────────────────────


def entries(read: Read) -> list[report_page.Entry]:
    """The findings and candidates of synthesis's report, without those under Dismissed."""
    return [e for e in report_page.load(read("report.md") or "")[4] if e.kind != "dismissed"]


def over_limit(read: Read) -> list[str]:
    held = len(entries(read))
    return [f"report.md holds {held} findings and candidates, more than the {LIMIT} a report may"] if held > LIMIT else []


def unbuildable(held: Sequence[str], repos: Iterable[str]) -> str:
    """Why an entry's directory under DIFFS, which holds `held`, is of no one repo of the run's, or nothing."""
    if len(held) == 1 and held[0] in repos:
        return ""
    return f"holds {', '.join(held) or 'no directory'}, where one directory has the name of one of the run's repos"


def prepared_problems(read: Read) -> list[str]:
    """Where the prepared diffs and the report disagree: one that became no patch, more than PREPARED, and a
    patch its entry does not name, or an entry names and this run did not prepare, as one kept from the last report."""
    built = json.loads(read(BUILT) or "{}")
    problems = [f"{DIFFS}/{eid} {why}" for eid, why in built.items() if why]
    if len(built) > PREPARED:
        problems.append(f"{DIFFS}/ prepares {len(built)} diffs, more than the {PREPARED} a report may")
    named = {(e.id, patch) for e in entries(read)
             for patch in re.findall(rf"{re.escape(DIFFS_PATH)}/([^`\s]+)\.patch", e.fields.get("Artefacts", ""))}
    problems += [f"{eid}'s Artefacts do not name `{DIFFS_PATH}/{eid}.patch`, or the report has no {eid}" for eid in built if (eid, eid) not in named]
    return problems + [f"{eid}'s Artefacts name `{DIFFS_PATH}/{patch}.patch`, which this run did not prepare for it"
                       for eid, patch in sorted(named) if patch != eid or eid not in built]


def patch_opening(eid: str, repo: Path, commit: str) -> str:
    """What stands above the diff in a prepared patch, which `git apply` passes over."""
    return f"The retro's {eid}, prepared against {repo} at {commit}: git -C {repo} apply <this file>\n\n"


# ── the commit ───────────────────────────────────────────────────────────────


def uncommittable(agent: Path, base: str | None, underway: str | None, head: str | None, status: str) -> str:
    """Why the report cannot be committed in `agent`, or nothing: the operation `underway` there, a
    report whose object id `head` is no longer the run's `base`, or changes of its own that `git
    status --porcelain` names among the report's files."""
    if underway:
        return f"{agent} is in the middle of {underway}"
    if head != base:
        return f"{agent}/{REPORT_PATH} was committed to while the run ran"
    if changed := [line[3:] for line in status.splitlines()]:
        return f"{', '.join(changed)} has changes of its own in {agent}"
    return ""


def commit_message(kind: Kind, terms: Terms, changes: str) -> str:
    return (f"retro: the {kind.name} of {terms.since.date()} to {terms.until.date()}\n\n{changes.strip()}\n\n"
            f"Retro-since: {stamp(terms.since)}\nRetro-until: {stamp(terms.until)}\n")


def uncommitted(e: Exception) -> str:
    """Why a commit that raised was not made."""
    if isinstance(e, subprocess.CalledProcessError):
        return f"git {e.cmd[3]} failed ({(e.stderr or e.stdout).strip()})"
    return f"its page failed ({failure(e)})"


# ── the user's take-ups ──────────────────────────────────────────────────────


@dataclass(frozen=True)
class TakeUp:
    """A ticket synthesis files for a comment of the user's that took an entry up, as `take-ups.json` holds it."""
    entry: str
    comment: str
    slug: str
    title: str
    priority: int
    size: str
    brief: str
    criteria: list[str]


def take_ups(text: str) -> list[TakeUp]:
    return [TakeUp(**one) for one in json.loads(text)]


def take_up_problems(read: Read) -> list[str]:
    """Where synthesis's take-ups and its report disagree: each take-up answers an open comment of
    the user's and names an entry whose State is taken up as its ticket; no entry is left to take up; and
    the run's changes name every open comment, as a ruling or as context."""
    try:
        asked = take_ups(read(TAKE_UPS) or "")
    except (ValueError, TypeError) as e:
        return [f"{TAKE_UPS} is no list of take-ups ({e})"]
    open_ids = re.findall(r"^- (C\d+),", read("previous/comments.md") or "", flags=re.M)
    # an older run answered such a comment and left its entry for a session to file
    current = read("previous/current.md")
    left = {e.id: m[1] for e in (report_page.load(current)[4] if current else [])
            if (m := re.search(r"\bto take up, (C\d+)", e.state))}
    states = {e.id: e.state for e in report_page.load(read("report.md") or "")[4] if e.id}
    problems = [f"{t.slug} answers {t.comment}, which is no open comment of the user's" for t in asked
                if t.comment not in open_ids and left.get(t.entry) != t.comment]
    problems += [f"{t.entry}'s State does not say `taken up as {t.slug}`" for t in asked
                 if f"taken up as {t.slug}" not in states.get(t.entry, "")]
    problems += [f"{eid}'s State is `{state}`, and the run files a take-up itself" for eid, state in states.items()
                 if re.search(r"\bto take up\b", state)]
    changes = read("changes.md") or ""
    problems += [f"changes.md does not say how it read {c}" for c in open_ids if not re.search(rf"\b{c}\b", changes)]
    return problems


@dataclass(frozen=True)
class Filing:
    """A ticket to file with `tracker new`."""
    args: list[str]
    brief: str
    criteria: str


def filing(t: TakeUp, comments: list[dict], ticket: str, until: datetime) -> Filing | str:
    """The ticket a take-up files, its brief opening on the entry, the report and the user's comment; or
    why it cannot be filed, "" where `ticket`, the text of the one its slug names, was filed for the
    same entry and comment and stays as it is. `comments` are those the report's page holds."""
    if not (comment := next((c for c in reversed(comments) if c["id"] == t.comment), None)):
        return f"{t.slug} takes up {t.comment}, which the page's comments do not hold"
    took = f"which the user took up in their comment {t.comment} on its page"
    if re.search(rf"^From the retro's {t.entry}, .*, {took}", ticket, flags=re.M):
        return ""  # filed by an earlier run that failed to commit, or an earlier attempt at this one
    quoted = "\n".join(f"> {line}".rstrip() for line in comment["text"].splitlines())
    opening = f"From the retro's {t.entry}, `{REPORT_PATH}` of {until.date()}, {took}, {comment['at'][:10]}:\n\n{quoted}"
    return Filing([t.slug, "--status", "open", "--priority", str(t.priority), "--size", t.size, "--title", t.title,
                   "--message", f"file {t.slug}: the user took up the retro's {t.entry} in {t.comment}"],
                  f"{opening}\n\n{t.brief.strip()}\n", "".join(f"- [ ] {c}\n" for c in t.criteria))


def filed(asked: Sequence[TakeUp]) -> str:
    return ", ".join(f"{t.slug} ({t.entry}, {t.comment})" for t in asked)


def delegation(asked: Sequence[TakeUp], kind: Kind, repo: Path, agent: Path) -> str:
    """What the hypervisor is told of the tickets a run filed."""
    return (f"The {kind.name} of {repo} filed tickets in {agent / 'tickets'}, each open since the user's comment on the "
            f"report's page took its entry up: {filed(asked)}. Delegate each to an orchestrator of {repo}, which dispatches it.")


def told_line(asked: Sequence[TakeUp], untold: str) -> str:
    """The run log's line on telling the hypervisor, `untold` being why it could not be told, or nothing."""
    return f"the hypervisor was not told of {filed(asked)}: {untold}" if untold else f"told the hypervisor of {filed(asked)}"
