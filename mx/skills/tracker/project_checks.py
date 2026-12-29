"""A project held in memory for the checks of the tracker's rules: its ticket files as text, its repos
as `history.InMemory` ones. Each command's method asks the rule the command asks, on the tracker as it
stands, writes what comes back into the project, and answers with the refusal, empty where the rule
took it.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from pathlib import Path

import tracker as tr
from ticket_files import indexed
from history import InMemory, commit_of, merge_base

ROOT = Path("/lamp")  # no check opens it
TODAY = "2026-10-24"


def ticket_text(slug: str, body: str = "", **meta: object) -> str:
    """A ticket file's text the tracker's rules accept, with `meta` on its frontmatter and `body` under
    its brief. The frontmatter is written the way `/mx:tracker` writes one, not the way the command does."""
    declared = {"status": "open", "priority": 1, "size": "M", **meta}
    written = "---\n" + "".join(f"{key}: {value}\n" for key, value in declared.items() if value is not None) + "---\n"
    written += f"\n# {slug.replace('-', ' ').capitalize()}\n\n## Brief\n\nWhat {slug} is, cold.\n"
    return written + (f"\n{body.strip()}\n" if body.strip() else "")


def refused(rule: Callable[..., object], *given: object) -> str:
    """What the rule refuses `given` with; empty where it takes it."""
    try:
        rule(*given)
    except tr.Refused as no:
        return str(no)
    return ""


# ---- a repo's commits ------------------------------------------------------


def commit(repo: InMemory, what: str, files: Mapping[str, str | None] = {}, branch: str = "") -> str:
    """The next commit on `branch`, or on the one `repo` has out: its SHA."""
    ref = f"refs/heads/{branch or repo.head}"
    parents = [repo.tips[ref]] if ref in repo.tips else []
    repo.tips[ref] = repo.commit(what, *parents, files=files, at=len(repo.graph))
    return repo.tips[ref]


def built(repo: InMemory, branch: str, start: str, what: str, files: Mapping[str, str | None] = {}) -> str:
    """`branch` cut from `start` with one commit on it, in a file of its own: the range that commit is."""
    repo.tips[f"refs/heads/{branch}"] = fork = commit_of(repo, start)
    return f"{fork}..{commit(repo, what, files or {branch.replace('/', '-') + '.txt': what}, branch)}"


def merged(repo: InMemory, branch: str, subject: str = "", tickets: Sequence[str] = ()) -> None:
    """`branch` merged --no-ff into the branch `repo` has out, as the orchestrator merges a round."""
    onto = f"refs/heads/{repo.head}"
    tip, fork = repo.tips[f"refs/heads/{branch}"], merge_base(repo, repo.head, branch)
    before, after = repo.trees[fork], repo.trees[tip]
    brought = {path: after.get(path) for path in before.keys() | after.keys() if before.get(path) != after.get(path)}
    repo.tips[onto] = repo.commit(subject or f"{branch} merged", repo.tips[onto], tip, files=brought, at=len(repo.graph), tickets=tickets)


def merge_agent(agent: InMemory, slug: str) -> None:
    merged(agent, f"ticket/{slug}", f"Merge branch 'ticket/{slug}'")


# ---- the project -----------------------------------------------------------


class Project:
    """A code repo with its agent repo inside, one commit deep each, or the one repo a project has
    before `agent/` is one of its own."""

    def __init__(self, root: Path = ROOT, one_repo: bool = False) -> None:
        self.root, self.tickets = root, root / tr.TICKETS
        self.texts: dict[Path, str] = {}
        self.told: list[str] = []  # what a landing or an accept says beside its answer
        self.code = InMemory(top=root)
        self.agent = self.code if one_repo else InMemory(top=root / "agent")
        for repo in {id(one): one for one in (self.code, self.agent)}.values():
            commit(repo, "first")
        self.repos_toml = ""
        self.listed: dict[Path, InMemory] = {}

    @property
    def tracker(self) -> tr.Tracker:
        return replace(indexed(self.tickets, self.texts), code=self.code, agent=self.agent,
                       repos_toml=self.repos_toml, repo_at=self.listed.get)

    def lists(self, name: str, path: str, integration: str = "") -> InMemory:
        """A listed repo one commit deep on `main`, `path` as the repo list writes it."""
        repo = InMemory(top=(self.root / path).resolve())
        commit(repo, "first")
        self.listed[repo.top] = repo
        self.repos_toml += f'[{name}]\npath = "{path}"\n' + (f'integration = "{integration}"\n' if integration else "")
        return repo

    def ticket(self, slug: str, body: str = "", **meta: object) -> Path:
        path = self.tickets / f"{slug}.md"
        self.texts[path] = ticket_text(slug, body, **meta)
        return path

    def text(self, slug: str) -> str:
        return self.texts[self.tickets / f"{slug}.md"]

    def line_of(self, path: Path, words: str) -> int:
        """The line `words` sits on, as an editor counts: what a refusal has to name."""
        return next(n for n, line in enumerate(self.texts[path].splitlines(), start=1) if words in line)

    def committed(self, what: str = "the tickets") -> str:
        """The ticket files as they stand, committed on the branch the agent repo has out: the SHA."""
        at = {str(path.relative_to(self.agent.top)): text for path, text in self.texts.items()}
        held = self.agent.trees[commit_of(self.agent, "HEAD")]
        gone = {name: None for name in held if name.endswith(".md") and (self.agent.top / name).parent == self.tickets and name not in at}
        return commit(self.agent, what, {**at, **gone})

    def report(self, slug: str, text: str) -> str:
        """`text` committed as the ticket's report on its agent branch, cut where it is new, as a worker's
        next commit there: the SHA."""
        branch = f"ticket/{slug}"
        self.agent.tips.setdefault(f"refs/heads/{branch}", commit_of(self.agent, "HEAD"))
        name = str((self.tickets.parent / "show" / slug / "report.md").relative_to(self.agent.top))
        return commit(self.agent, "the report", {name: text}, branch)

    # what each command reads

    def check(self, *files: Path | str) -> str:
        """What `check` prints of the files, a slug standing for its ticket's."""
        return "\n".join(tr.checked(self.tracker, [one if isinstance(one, Path) else self.tickets / f"{one}.md" for one in files]))

    def data(self, slug: str) -> dict:
        tracker = self.tracker
        return tr.as_data(tracker.found(slug), tracker)

    def get(self, slug: str, field: str) -> str:
        return tr.field_of(self.tracker.found(slug), field)

    def frontier(self) -> tuple[str, str]:
        """The lines `frontier` prints before `waiting`, and those after it."""
        ready, _, waiting = ("\n".join(tr.frontier_lines(self.tracker)) + "\n").partition("waiting\n")
        return ready, waiting

    # what each command writes

    def write(self, rule: Callable[..., tr.Ticket], *given: object) -> str:
        """The ticket the rule answers with, written, or its refusal."""
        def written() -> None:
            after = rule(*given)
            self.texts[after.path] = after.text
        return refused(written)

    def set(self, slug: str, *assignments: str) -> str:
        tracker = self.tracker
        return self.write(lambda: tr.assigned(tracker.ticket(slug), assignments, tracker)[0])

    def rule(self, slug: str, tag: str, answer: str) -> str:
        tracker = self.tracker
        return self.write(lambda: tr.ruled(tracker.ticket(slug), tag, answer, TODAY, tracker))

    def imported(self, slug: str) -> str:
        """The refusal, or why there was no report to bring in."""
        tracker, why = self.tracker, []

        def bring() -> tr.Ticket:
            after, _, none = tr.with_its_report(tracker.ticket(slug), tracker)
            why.append(none)
            return after
        return self.write(bring) or why[0]

    def merging_own(self, meanwhile: Callable[[], object]) -> Callable[[str], tr.Tracker]:
        """Lands a round's agent branch, `meanwhile` run before the tracker is read again."""
        def merge_own(own: str) -> tr.Tracker:
            merge_agent(self.agent, own)
            meanwhile()
            return self.tracker
        return merge_own

    def land(self, slug: str, merge: bool = False, accepting: bool = False, dry_run: bool = False,
             meanwhile: Callable[[], object] = lambda: None) -> tr.Landing:
        """The landing, written, `meanwhile` run while its agent branch merges; it raises its refusal."""
        tracker = self.tracker
        made = tr.landing(tracker.ticket(slug), tracker, self.told.append, merge, accepting, None if dry_run else self.merging_own(meanwhile))
        if not dry_run:
            self.texts[made.after.path] = made.after.text
        return made

    def accept(self, slug: str, meanwhile: Callable[[], object] = lambda: None) -> list[tr.Ticket]:
        """The accept of a parent ticket, written, `meanwhile` run while its own agent branch merges; it
        raises its refusal."""
        tracker = self.tracker
        taken = tr.ruled_whole(tracker.ticket(slug), tracker, self.merging_own(meanwhile), self.told.append)
        self.texts |= {one.path: one.text for one in taken}
        return taken

    def retire(self) -> tuple[dict[str, list[str]], dict[str, str]]:
        """The slugs each finished tree took out, by its root's, in a commit of their own, and what
        holds each done tree that stays."""
        trees, held = tr.finished(self.tracker)
        for one in (one for tree in trees.values() for one in tree):
            del self.texts[one.path]
        if trees:
            self.committed("retired")
        return {root: [one.slug for one in tree] for root, tree in trees.items()}, held

    def on_disk(self) -> Path:
        """The project in git at its root, its ticket files as they stand: one git process per repo,
        and one more for one whose commits hold files, which are checked out."""
        for repo in {id(one): one for one in (self.code, self.agent, *self.listed.values())}.values():
            repo.write(repo.top)
            with open(repo.top / ".git" / "config", "a") as config:
                config.write("[user]\n\temail = checks@example.com\n\tname = checks\n[commit]\n\tgpgsign = false\n")
            if repo.trees[commit_of(repo, "HEAD")]:
                tr.git(repo.top, "reset", "-q", "--hard")
        if self.agent is not self.code:
            (self.root / ".git" / "info").mkdir(exist_ok=True)
            (self.root / ".git" / "info" / "exclude").write_text("/agent/\n")
        self.tickets.mkdir(parents=True, exist_ok=True)
        for path, text in self.texts.items():
            path.write_text(text)
        return self.root
