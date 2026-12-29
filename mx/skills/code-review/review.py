#!/usr/bin/env python3
# Not `uv run --script`, which puts the script's own environment first on the PATH every reviewer inherits.
"""One code review's mechanics: two unattended reviewers, each on the prompt
composed from the templates in prompts/, each leaving a report the caller
reads. `read` reads the diff, its correctness, the spec, the standards and
what should not exist in turn; `tests` runs the tests the diff reaches. `/mx:code-review` is the
judgment around it: which fixed point, where the spec is, what effort, and
what to do with the findings.

Usage: review [<fixed-point>] [--reviewers read,tests] [--spec <slug|path>]
              [--effort <level>] [--model <model> | --wrote <family>]
              [--minutes <n>] [--because <why>]
  <fixed-point>  the commit, branch or tag the diff is measured from.
                 Omitted: the end of the newest range behind HEAD that a
                 read reviewer finished, by the run log (`model-runs
                 --help`), which is printed; exit 1 where there is none. What
                 the reviewers get is the three-dot diff with both ends
                 pinned to SHAs, so it holds still while they read and
                 stays what the range says: <merge-base>..<HEAD>, short.
                 Uncommitted work is in no part of it.
  --reviewers  which reviewers to run, all of them at once. Default: read,
           plus tests when the diff touches test files.
  --spec   what the work was asked for: a ticket's slug, whose context
           `tracker context` assembles into the report directory, or any
           file (an issue body fetched to one, a prompt), and whatever
           discussion the reviewers should not reopen. With it, read judges
           the diff against it too, and tests reads its Testing seams.
  --effort every reviewer's effort: low, medium, high, xhigh or max.
           Omitted: read runs at the one `pick-model review` answers, and
           tests at medium.
  --model  every reviewer's model. Omitted: read runs on the one
           `pick-model review` answers, and tests on `opus`. Only read runs
           on agy, held to the same reads and its report directory by
           `model-runs run --writes`; with --model naming a model of agy's,
           read judges the tests by reading them.
  --wrote  the family that wrote the diff, as `pick-model --wrote` takes it.
  --minutes every reviewer's time budget, which its prompt states and it
           paces its work to, 10 by default; a budget, not a timeout.
  --because why it is started, as `model-runs run --because` takes it: first
           unless given.
Reports land in ${XDG_STATE_HOME:-~/.local/state}/mx/reviews/<repo>/<range>/,
one <reviewer>.md per reviewer, the prompt each read under prompts/ beside
them and its output in <reviewer>.log, and the reports' paths are this
script's own output: the reports of the reviewers that finished. Exit 1 names
each reviewer that died or left no report, with the last line its reviewer
printed, which is where a usage limit or a crash says itself, and the command
that re-runs them. In an unattended session (MX_SPAWNED) a reviewer waits out
an outage or a usage limit first, as `model-runs run --unwaited` does. One review of a range runs at a time: a second is refused
while the first, or anything it started, is alive.

A reviewer starts from none of the caller's setup: no settings files, MCP
servers, skills or memory, so what it works from is its prompt, the same on
every machine.

A reviewer has nobody to approve a call: it reads anything, runs the
git commands the `git_reads` list at the top of this script names, and writes
inside its report directory. The Tests reviewer works in <range>/checkout, a
worktree of the pinned tip this script adds before it starts and removes when
it ends; the next review removes one a killed review left. A test it writes
there to show a bug is its own. The one directory it may write in holds that
checkout and its report, and it may run the test commands the `runners` list
at the top of this script names, in a tree that holds what the commit holds
and, by link, the installed dependencies of the worktree this runs in
(`link-installs`, beside this script, says which). Running a suite runs the
tree's own test files and build recipes, which makes the Tests reviewer one
to point at a tip you would run tests from anyway.
"""

import fcntl
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILLS = HERE.parent
sys.path.insert(0, str(SKILLS.parent / "adapters"))
from base_harness import for_model  # noqa: E402
from model_runs import objects  # noqa: E402

# Reading history is every reviewer's, by the subcommand and never by the tool:
# a wildcard on a program that can run code allows everything it can run.
# Both forms of anything anyone types bare, since a trailing glob wants an
# argument. Searching a tree is the Grep tool's, not `git grep`'s, whose -O
# hands a pager of your choosing to a shell.
git_reads = ("git status", "git status *", "git log", "git log *",
             "git diff", "git diff *", "git show", "git show *",
             "git blame *", "git rev-parse *", "git rev-list *",
             "git merge-base *", "git ls-files", "git ls-files *",
             "git ls-tree *", "git cat-file *", "git describe",
             "git describe *", "git shortlog", "git shortlog *",
             "git branch --list *", "git branch -a",
             "git worktree list", "git worktree list *", "git check-ignore *")
# `glossary-lint` is the mechanical half of the glossary format and reads only,
# so the reviewer handed that format runs it.
linters = ("glossary-lint", "glossary-lint *")
# The project's test command, by the test target and not by the tool. A
# command this project needs that is missing here is a denial the reviewer
# reports, never a workaround it finds. The list steers rather than bounds:
# `uv run` and a test file each run whatever code they are given.
runners = ("make test", "make check",
           "nix develop -c make test", "nix develop -c make check",
           "uv run *", "uvx *", "pytest", "pytest *",
           "npm test", "npm test *", "node --test *",
           "cargo test", "cargo test *", "go test", "go test *",
           "bash tests/*", "./tests/*")
# What searches a tree on agy, which gives a reviewer no search tool;
# model-runs refuses the -O that keeps it out of git_reads.
agy_reads = ("git grep *",)

# Each reviewer, and the letter its finding ids open with, which a citation of
# a finding qualifies with its range: `review <range> R13`.
REVIEWERS = {"read": "R", "tests": "T"}

# What a test file is called in the languages this workflow meets, what a
# process document is, what a glossary or an ADR is, and what a page is.
KINDS = {
    "test": r"(^|/)(tests?|spec)/|(^|/)(test_[^/]+|conftest)\.py$|_test\.(py|go|ts|js|rs)$|\.(test|spec)\.[jt]sx?$|_spec\.rb$|Test\.java$",
    "process": r"(^|/)(SKILL|AGENTS|CLAUDE)\.md$|(^|/)skills/|(^|/)\.?claude/(commands|agents|output-styles)/|prompt[^/]*\.md$",
    "format": r"(^|/)GLOSSARY(-MAP)?\.md$|(^|/)decisions/",
    "page": r"\.(html|css|vue|svelte)$|(?<!\.test)(?<!\.spec)\.[jt]sx$",
}
# The files at a repo's root that document how its code is written.
REPO_STANDARDS = ("CLAUDE.md", "AGENTS.md", "CONTRIBUTING.md", "CODING_STANDARDS.md", "PRINCIPLES.md")


class Refused(Exception):
    """Why this review does not run, or what a caller has to do about one that did."""


def main(argv: list[str]) -> None:
    if argv[:1] in (["-h"], ["--help"]):
        print(__doc__.strip())
        return
    review, context = pinned(parse(argv))
    (review.dir / "prompts").mkdir(parents=True, exist_ok=True)
    # One review of a range at a time. This script holds the range's lock on a
    # descriptor every process it starts inherits, down to the test runs of the
    # Tests reviewer. The kernel releases the lock when the last of them exits,
    # after a kill -9, a crash or a reboot as much as after a clean end. So a run
    # that can take it knows nothing of an earlier run is alive in the range.
    with (review.dir / ".lock").open("w") as lock:
        if not locked(lock):
            raise Refused(f"a review of {review.range} is running: its processes hold {lock.name} (fuser -v {lock.name} names them)")
        os.set_inheritable(lock.fileno(), True)
        clear_left_checkouts(review)
        if review.ticket:
            Path(review.spec).write_text(context, errors="surrogateescape")
        write_prompts(review)
        # After the prompts, so a template this run cannot render costs nothing:
        # the checkout outlives only a run that started.
        if "tests" in review.runs:
            give_checkout(review)
        say(opening(review))
        statuses = run_reviewers(review)
        missing = []
        for name in review.runs:
            report, log = review.report(name), review.log(name)
            reported = report.is_file() and report.stat().st_size > 0
            if failed := failure(review, name, statuses[name], reported, log.read_text(errors="replace")):
                missing.append(name)
                say(failed)
            else:
                print(report)
        if missing:
            raise Refused(f"re-run what is missing, before HEAD moves: {rerun(review, missing)}")


# What the caller asked for


@dataclass(frozen=True)
class Args:
    """The command line, a flag that was not given being empty."""
    fixed: str = ""
    reviewers: str = ""
    spec: str = ""
    effort: str = ""
    model: str = ""
    wrote: str = ""
    minutes: str = "10"
    because: str = "first"


# Each flag: what its value looks like, and what a refusal says it takes.
FLAGS = {
    "--reviewers": (r".+", "a comma-separated list: read, tests"),
    "--spec": (r".+", "a ticket's slug or a path"),
    "--effort": (r"low|medium|high|xhigh|max", "low, medium, high, xhigh or max, not {}"),
    "--model": (r".+", "a model alias or id"),
    "--wrote": (r".+", "the family that wrote the diff"),
    "--minutes": (r"[1-9][0-9]*", "a whole number of minutes"),
    "--because": (r"first|findings|comments|checks|unblocked|handoff|cut-off", "first, findings, comments, checks, unblocked, handoff or cut-off, not {}"),
}


def parse(argv: list[str]) -> Args:
    fixed, rest = (argv[0], argv[1:]) if argv and re.match(r"[^-]", argv[0]) else ("", argv)
    given = {}
    for flag, value in zip(rest[::2], [*rest[1::2], ""]):
        if flag not in FLAGS:
            raise Refused(f"unknown argument: {flag}")
        form, takes = FLAGS[flag]
        if not re.fullmatch(form, value, re.DOTALL):
            raise Refused(f"{flag} takes {takes.format(value or 'nothing')}")
        given[flag.removeprefix("--")] = value
    return Args(fixed, **given)


# What the range is and what is in it


def last_reviewed(log: Iterable[str], behind_head: Callable[[str], bool]) -> str:
    """The end of the newest range behind HEAD that a read reviewer finished, by the run log's lines."""
    finished = [line for line in objects(log) if line.get("site") == "review" and line.get("axis") == "read"
                and (line.get("exit"), line.get("end"), line.get("denied")) == (0, "success", None)
                and re.search(r"\.\.[0-9a-f]{7,}$", line.get("range") or "")]
    ends = (line["range"].split("..")[-1] for line in sorted(finished, key=lambda line: line["at"], reverse=True))
    end = next(filter(behind_head, ends), None)
    if end is None:
        raise Refused("no fixed point given, and the run log holds no finished review of a commit behind HEAD: name one")
    return end


def kinds_in(touched: Iterable[str]) -> frozenset[str]:
    """The KINDS among the paths a diff touches."""
    return frozenset(kind for path in touched for kind, form in KINDS.items() if re.search(form, path))


# Which reviewers run, on which models


def on_agy(model: str) -> bool:
    return for_model(model) == "agy"


def choose(asked: str, model: str, kinds: frozenset[str]) -> tuple[list[str], str]:
    """The reviewers that run, and what the caller is told of one that does not."""
    no_tests = (f"the Tests reviewer does not run on {model}: it runs test commands over code it changed, "
                "and agy has no rule that holds those to its checkout")
    names = asked.replace(",", " ").split()
    for name in names:
        if name not in REVIEWERS:
            raise Refused(f"no reviewer named {name}: there are read and tests")
        if name == "tests" and on_agy(model):
            raise Refused(f"{no_tests}; run it on a Claude model, or --reviewers read")
    if asked:
        return names, ""
    if "test" not in kinds:
        return ["read"], ""
    if on_agy(model):
        return ["read"], f"{no_tests}; read judges the tests instead"
    return ["read", "tests"], ""


@dataclass(frozen=True)
class Run:
    """What a reviewer runs on."""
    model: str
    effort: str


def tests_run(args: Args) -> Run:
    return Run(args.model or "opus", args.effort or "medium")


def pick_asks(args: Args) -> list[str]:
    """What pick-model is asked for the read reviewer."""
    return ["review", "--runs", "gated", "--json", *(["--wrote", args.wrote] if args.wrote else []),
            *(["--model", args.model] if args.model else [])]


def read_run(args: Args, status: int, answer: str) -> tuple[Run, str]:
    """What the read reviewer runs on, by how pick-model exited and the JSON it printed, and why."""
    picked = json.loads(answer or "{}")
    if status == 3:
        raise Refused(f"no model has quota for the read reviewer until {picked['wait']['until']}; --model with --effort runs one anyway")
    if status != 0:
        raise Refused(f"pick-model named no model for the read reviewer: {picked.get('why', '')}")
    return Run(picked["model"], args.effort or picked["effort"]), picked["why"]


# What each reviewer is given


@dataclass(frozen=True)
class Review:
    """One review, its range pinned and its reviewers chosen."""
    args: Args
    root: Path
    base: str
    head: str
    range: str
    dir: Path
    kinds: frozenset[str]
    runs: Mapping[str, Run]
    """By reviewer, in the order they are named."""
    ticket: str = ""
    """The slug --spec gave, where it named no file."""
    spec: str = ""
    """The file that holds what the work was asked for."""
    built: str = ""
    """The slug of the ticket whose branch the reviewed tree has out, which the Tests reviewer's checkout does not."""
    unattended: bool = False
    """Whether an unattended session asked for it."""

    # The Tests reviewer is the one that runs what it reads, so it gets a
    # checkout of the pinned tip to itself, inside its report directory: it
    # runs the tests there and writes the ones that show a bug, and the tree
    # the caller works in and the one the read reviewer reads stay as they are.
    @property
    def checkout(self) -> Path:
        return self.dir / "checkout"

    def report(self, name: str) -> Path:
        return self.dir / f"{name}.md"

    def log(self, name: str) -> Path:
        return self.dir / f"{name}.log"

    def prompt(self, name: str) -> Path:
        return self.dir / "prompts" / f"{name}.md"


def reviews_dir(state: str, git_dir: str) -> Path:
    """Where the reviews of a repo land, by the state directory and the git dir its worktrees share."""
    return Path(state, "mx", "reviews", git_dir.removesuffix("/.git").replace("/", "-"))


def sources(review: Review, name: str, repo_standards: list[Path]) -> list[Path]:
    """The standards a reviewer judges by: the baselines this workflow carries, and the repo's own.
    The test-smell baseline and /mx:testing, whose rules it does not repeat, go to whoever judges the tests."""
    tests = [HERE / "TEST-SMELLS.md", SKILLS / "testing" / "SKILL.md"]
    if name == "tests":
        return tests
    humans, agents, domain = (SKILLS / skill for skill in ("writing-for-humans", "writing-for-agents", "domain-modelling"))
    return [HERE / "SMELLS.md", humans / "SKILL.md", humans / "CATALOGUE.md",
            *([agents / "SKILL.md"] if "process" in review.kinds else []),
            *([domain / "GLOSSARY-FORMAT.md", domain / "ADR-FORMAT.md"] if "format" in review.kinds else []),
            *([SKILLS / "show" / "SKILL.md", SKILLS / "show" / "house-style" / "SKILL.md"] if "page" in review.kinds else []),
            *repo_standards,
            *(tests if "test" in review.kinds and "tests" not in review.runs else [])]


def render(review: Review, name: str, templates: Mapping[str, str], standards: list[Path], commits: str) -> str:
    """The prompt a reviewer reads, whole: the preamble, the reviewer's own template, and the passes it works in turn.
    A part that judges against the spec is left out where there is none. What a value holds is never read as a
    placeholder: a commit message is text under review."""
    parts = {"read": ["preamble", "read", "correctness", *(["spec"] if review.spec else []), "standards", "grug"],
             "tests": ["preamble", "tests", *(["seams"] if review.spec else [])]}[name]
    values = {"REPORT": review.report(name), "DIFF_COMMAND": f"git diff {review.base} {review.head}", "SPEC": review.spec,
              "STANDARDS": "\n".join(f"- {path}" for path in standards), "CHECKOUT": review.checkout,
              "RUNNERS": ", ".join(f"`{one}`" for one in runners), "MINUTES": review.args.minutes,
              "ID": REVIEWERS[name], "COMMITS": commits}
    for part in parts:
        if part not in templates:
            raise Refused(f"prompts/{part}.md, part of the {name} prompt, is not there")
        unknown = sorted(set(re.findall(r"{{([A-Z_]*)}}", templates[part])) - set(values))
        if unknown:
            raise Refused(f"prompts/{part}.md asks for {' '.join(f'{{{{{one}}}}}' for one in unknown)}, which this script does not substitute")
    return "".join(re.sub(r"{{([A-Z_]*)}}", lambda asked: str(values[asked[1]]), templates[part]) + "\n\n" for part in parts)


def launch(review: Review, name: str) -> tuple[Path, list[str]]:
    """The directory a reviewer starts in and the command that runs it."""
    run = review.runs[name]
    after = []
    if name == "tests":
        after += runners
    if name == "read" and "format" in review.kinds:
        after += linters
    if name == "read" and on_agy(run.model):
        after += agy_reads

    def allowed(commands: Iterable[str]) -> list[str]:
        return [word for command in commands for word in ("--command", command)]

    # The Tests reviewer starts in its own checkout, so the test command it
    # finds runs there without a path of its own. A reviewer's calls come
    # seconds apart and it is done in minutes, hence --short-cache.
    return review.checkout if name == "tests" else review.root, [
        "bash", str(SKILLS / "model-runs" / "model-runs"), "run", "--site", "review", "--kind", "check", "--because", review.args.because,
        "--ticket", review.ticket or review.built,
        "--axis", name, "--range", review.range, "--model", run.model, "--effort", run.effort,
        "--short-cache", *(["--unwaited"] if review.unattended else []), "--inherit", "nothing", *allowed([*git_reads, "date"]),
        "--writes", str(review.dir), *allowed(after)]


def shown(review: Review, name: str) -> str:
    """The launch as a line for a shell, redirections and working directory included, so the transcript holds the
    command that produced a report, or the one that produced nothing, down to its empty argument."""
    cwd, command = launch(review, name)
    return f"+ (cd {shlex.quote(str(cwd))} && {shlex.join(command)} < {shlex.quote(str(review.prompt(name)))} > {shlex.quote(str(review.log(name)))})"


def opening(review: Review) -> str:
    runs = "".join(f"{name} on {run.model} at {run.effort} effort, " for name, run in review.runs.items())
    return f"{review.range}, {runs}reports in {review.dir}"


# What came back


def last_line(log: str) -> str:
    """The last line that says something, which is where a usage limit or a crash says itself."""
    return next((line[:300] for line in reversed(log.split("\n")) if line.strip()), "")


def failure(review: Review, name: str, status: int, reported: bool, log: str) -> str:
    """What the round says of a reviewer that failed; empty for one that finished and reported.
    A reviewer that died has usually written its report's opening already, since its prompt has it create the file
    first, so the file being there says nothing of whether it finished: its exit status does."""
    if status == 0 and reported:
        return ""
    last = last_line(log)
    said, output = f' ("{last}")' if last else "", f"its output is {review.log(name)}"
    if status == 0:
        return f"the {name} reviewer left no report at {review.report(name)}{said}; {output}"
    partial = f"what it wrote before that is at {review.report(name)}" if reported else "it left no report"
    return f"the {name} reviewer died: it exited {status}{said}; {partial}; {output}"


def rerun(review: Review, missing: list[str]) -> str:
    """The command that runs the missing reviewers again. It names the merge-base rather than the caller's fixed point,
    and is for before HEAD moves: a re-run after a commit lands its report under another range."""
    args = review.args
    flags = [("--reviewers", ",".join(missing)), ("--spec", review.ticket or review.spec), ("--model", args.model),
             ("--wrote", args.wrote), ("--effort", args.effort), ("--minutes", args.minutes), ("--because", "cut-off")]
    return f"review {review.base} " + " ".join(f"{flag} {value}" for flag, value in flags if value)


def dropped(checkout: Path, refusal: str, gone: bool) -> str:
    """How removing a Tests reviewer's checkout went: what git said where it would not, and whether the directory is
    gone all the same."""
    if not refusal:
        return f"the Tests reviewer's checkout at {checkout} is removed"
    if gone:
        return f"git would not remove the Tests reviewer's checkout ({refusal}); the directory is gone, and git still lists it until git worktree prune"
    return f"the Tests reviewer's checkout is still at {checkout} ({refusal})"


def checkouts(worktrees: str, reviews: Path) -> list[Path]:
    """Every Tests checkout among the worktrees git lists (`--porcelain`), its directory there or already gone."""
    paths = [Path(line.removeprefix("worktree ")) for line in worktrees.split("\n") if line.startswith("worktree ")]
    return [path for path in paths if path.is_relative_to(reviews) and path.name == "checkout"]


# The shell: git, the models, the files and the lock


def say(line: str) -> None:
    print(f"review: {line}", file=sys.stderr, flush=True)


def call(command: list, **how) -> subprocess.CompletedProcess:
    """Runs a command to its end. It inherits the range's lock once this script holds it, as whatever it starts does."""
    return subprocess.run(command, close_fds=False, encoding="utf-8", errors="surrogateescape", **how)


def git(*question: str, stderr: int | None = None) -> str | None:
    """git's answer, or None where it exits with another status than 0."""
    done = call(["git", *question], stdout=subprocess.PIPE, stderr=stderr)
    return done.stdout.rstrip("\n") if done.returncode == 0 else None


def git_or_refuse(*question: str, refusal: str) -> str:
    answer = git(*question)
    if answer is None:
        raise Refused(refusal)
    return answer


def run_log() -> list[str]:
    log = Path(os.environ.get("MODEL_RUNS_LOG") or Path.home() / "logs" / "agent" / "runs.jsonl")
    return log.read_text(errors="replace").splitlines() if log.is_file() else []


def behind_head(commit: str) -> bool:
    return git("merge-base", "--is-ancestor", commit, "HEAD", stderr=subprocess.DEVNULL) is not None


def drop(checkout: Path) -> None:
    done = call(["git", "worktree", "remove", "--force", checkout], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if done.returncode:
        shutil.rmtree(checkout, ignore_errors=True)
    say(dropped(checkout, done.stdout.strip() if done.returncode else "", not checkout.exists()))


def clear_left_checkouts(review: Review) -> None:
    """Removes what killed reviews left. A checkout of this run's own range is a killed run's, since this run holds that
    lock. One of another range is removed only while this run holds that range's lock too, so a review of it cannot start
    meanwhile. A range with no lock file is from a review older than the lock, which this run cannot tell alive from dead."""
    for left in checkouts(git("worktree", "list", "--porcelain"), review.dir.parent):
        if left == review.checkout:
            say(f"{left} was left by a review of {review.range} that is no longer running")
            drop(left)
        elif not (lock := left.parent / ".lock").exists():
            say(f"{left} is from a review older than range locks; when no review uses it: git worktree remove --force {left}")
        else:
            with lock.open() as held:
                if locked(held):
                    say(f"{left} was left by a review that is no longer running")
                    drop(left)
    # A directory git no longer lists would stop this run's own checkout being added.
    if review.checkout.exists():
        shutil.rmtree(review.checkout)


def locked(file) -> bool:
    """Takes a range's lock, or says that another review holds it."""
    try:
        fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    return True


def pinned(args: Args) -> tuple[Review, str]:
    """The review the caller asked for, before anything of it is written, and its ticket's context."""
    # Before the chdir below, so a relative path means what the caller typed. What is
    # no file is read as a ticket's slug, once the repo it belongs to is known.
    spec = str(Path(args.spec).resolve()) if os.path.isfile(args.spec) else ""
    ticket = "" if spec else args.spec
    root = git("rev-parse", "--show-toplevel", stderr=subprocess.DEVNULL)
    if root is None:
        raise Refused("not in a git worktree")
    os.chdir(root)
    # Read here, before any reviewer starts: a slug that names no ticket is the
    # caller's typo, and the reviewers are the expensive part.
    context = ""
    if ticket:
        # Every read of a ticket file goes through the one command that parses one.
        done = call([SKILLS / "tracker" / "tracker.py", "context", ticket], stdout=subprocess.PIPE)
        if done.returncode:
            raise Refused(f"--spec takes a file or a ticket's slug; {ticket} is neither a file nor a ticket of this tracker")
        context = done.stdout.rstrip("\n") + "\n"
    fixed = args.fixed or last_reviewed(run_log(), behind_head)
    if not args.fixed:
        say(f"since {git('rev-parse', '--short=7', fixed)}, the end of the last review")
    git_or_refuse("rev-parse", "--verify", "-q", fixed, refusal=f"{fixed} does not resolve in {root}")
    base = git_or_refuse("merge-base", fixed, "HEAD", refusal=f"{fixed} and HEAD have no merge-base")
    # Both ends pinned here, once: the reviewers read minutes later, and a session
    # that commits meanwhile would otherwise move HEAD under them, leaving a report
    # filed under a range it did not read.
    head = git("rev-parse", "HEAD")
    span = "..".join(git("rev-parse", "--short=7", end) for end in (base, head))
    touched = git("diff", "--name-only", base, head)
    if not touched:
        raise Refused(f"git diff {base} {head} is empty; nothing to review")
    # Untracked files as much as modified ones, since work that is all new files
    # would otherwise pass in silence.
    if git("status", "--porcelain"):
        say(f"uncommitted changes in {root} are not part of {span}")

    kinds = kinds_in(touched.split("\n"))
    names, note = choose(args.reviewers, args.model, kinds)
    if note:
        say(note)
    runs = {name: tests_run(args) if name == "tests" else Run(args.model, args.effort) for name in names}
    if "read" in runs and not (args.model and args.effort):
        done = call([SKILLS / "pick-model" / "pick_model.py", *pick_asks(args)], stdout=subprocess.PIPE)
        runs["read"], why = read_run(args, done.returncode, done.stdout)
        say(f"read runs on {runs['read'].model}, {why}")

    common = git_or_refuse("rev-parse", "--path-format=absolute", "--git-common-dir", refusal=f"cannot find the git dir of {root}")
    state = os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state")
    branch = git("symbolic-ref", "-q", "--short", "HEAD") or ""
    into = reviews_dir(state, common) / span
    return Review(args, Path(root), base, head, span, into, kinds, runs, ticket,
                  str(into / "ticket.md") if ticket else spec, branch.removeprefix("ticket/") if branch.startswith("ticket/") else "",
                  bool(os.environ.get("MX_SPAWNED"))), context


def templates() -> dict[str, str]:
    return {path.stem: path.read_text().rstrip("\n") for path in (HERE / "prompts").glob("*.md")}


def write_prompts(review: Review) -> None:
    """Every prompt before any reviewer, so a broken template fails the run rather than one reviewer of it."""
    parts = templates()
    repo_standards = [path for one in REPO_STANDARDS if (path := review.root / one).is_file()]
    for name in review.runs:
        standards = [path.resolve(strict=True) for path in sources(review, name, repo_standards)]
        # Full messages for the reviewer that reads the diff: the author's
        # account of the work, as orientation over it.
        commits = git("log", *(["--oneline"] if name == "tests" else []), f"{review.base}..{review.head}")
        review.prompt(name).write_text(render(review, name, parts, standards, commits), errors="surrogateescape")
        # The range is the same for the same branch state, and an earlier run's
        # report left in place would read as this run's.
        review.report(name).unlink(missing_ok=True)


def give_checkout(review: Review) -> None:
    print(f"+ git worktree add --detach {review.checkout} {review.head}", file=sys.stderr, flush=True)
    git_or_refuse("worktree", "add", "--quiet", "--detach", str(review.checkout), review.head,
        refusal=f"cannot give the Tests reviewer a checkout at {review.checkout}")
    done = call([HERE / "link-installs", review.root, review.checkout], stdout=subprocess.PIPE)
    for line in done.stdout.splitlines():
        say(f"linked {line}")
    if done.returncode:
        drop(review.checkout)
        raise Refused(f"cannot give the Tests reviewer's checkout the installs of {review.root}")


def run_reviewers(review: Review) -> dict[str, int]:
    """Runs them all at once, to each one's exit status."""
    running = {}
    # Ctrl-C ends this script and leaves the reviewers it started at work.
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    for name in review.runs:
        print(shown(review, name), file=sys.stderr, flush=True)
        cwd, command = launch(review, name)
        with review.prompt(name).open() as prompt, review.log(name).open("w") as log:
            one = subprocess.Popen(command, cwd=cwd, stdin=prompt, stdout=log, stderr=log, close_fds=False)
        running[one.pid] = name, one
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    statuses = {}
    while running:
        pid, ended = os.wait()
        name, one = running.pop(pid)
        one.returncode = os.waitstatus_to_exitcode(ended)
        # A signal's number as a shell reports it.
        statuses[name] = one.returncode if one.returncode >= 0 else 128 - one.returncode
        say(f"the {name} reviewer exited {statuses[name]}")
        # Whatever it left there, and whether it finished or died: the checkout is
        # this run's, not the worktree's.
        if name == "tests":
            drop(review.checkout)
    return statuses


if __name__ == "__main__":
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    try:
        main(sys.argv[1:])
    except (Refused, OSError) as why:
        say(str(why))
        sys.exit(1)
