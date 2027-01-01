"""Checks for what a retro's run decides (`retro_decisions.py`), each rule called with values: no check
starts a process, reads a file or looks at the clock. The oracles are the retro's own tickets
(retro-semi-automated, retro-runs-after-ten-merges, a-retro-runs-at-most-every-three-days,
retro-take-ups-reach-a-worker-without-max) and
`retro_run.py --help`. That a run does what is decided here is test_retro_run.py's.
Run: make test, or pytest on this file with tyro, pyyaml and markdown-it-py[linkify].
"""

import fnmatch
import json
import subprocess
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

import retro_decisions as decide
from retro_checks import SINCE
from retro_collect import stamp
from retro_decisions import REPO, WORKFLOW, Reach, Terms

FIRST = datetime(2026, 10, 12, 2, tzinfo=UTC)
DAY, WEEK = timedelta(days=1), timedelta(weeks=1)
AGENTS, AGENT, RUN = Path("/agents"), Path("/agents/agent"), Path("/data/agents/runs/2026-10-12T020000Z")
REPORT = AGENT / "retro/report.md"
TERMS = Terms(AGENTS, SINCE, FIRST, "", [], "base1")


# ── whether it is due ────────────────────────────────────────────────────────
# The tickets' rules: the count of merges and the newest commit (retro-runs-after-ten-merges), and the starts
# of earlier runs (a-retro-runs-at-most-every-three-days).

A_COMMIT = f"a commit at {stamp(FIRST)} in /repo (0123abc)"


def test_a_gated_run_waits_for_its_number_of_merges() -> None:
    assert decide.gate(10, 9, FIRST, FIRST + DAY, [], A_COMMIT) == ("", (
        f"9 of 10 merges into its trunks since {stamp(FIRST)}, "
        f"and its 14-day backstop falls due at {stamp(FIRST + 14 * DAY)}"))
    assert decide.gate(10, 10, FIRST, FIRST + DAY, [], A_COMMIT) == (
        f"10 merges into its trunks since {stamp(FIRST)}", "")


def test_a_due_run_is_held_until_three_days_after_the_last_start() -> None:
    last = FIRST + DAY
    ran = [FIRST - 5 * DAY, last]
    assert decide.gate(10, 20, FIRST, last + 3 * DAY - timedelta(seconds=1), ran, A_COMMIT) == ("", (
        "due (20 merges into its trunks since 2026-10-12T02:00:00Z), "
        "but held until 2026-10-16T02:00:00Z, 3 days after its last start"))
    assert decide.gate(10, 20, FIRST, last + 3 * DAY, ran, A_COMMIT) == (
        "20 merges into its trunks since 2026-10-12T02:00:00Z", "")
    assert decide.gate(10, 0, FIRST, FIRST + 14 * DAY, [FIRST + 13 * DAY], A_COMMIT) == ("", (
        f"due (the 14-day backstop, with {A_COMMIT}), but held until 2026-10-28T02:00:00Z, 3 days after its last start"))


def test_a_gated_run_with_a_commit_and_too_few_merges_is_due_fourteen_days_after_its_last_and_with_no_commit_never() -> None:
    assert decide.gate(10, 0, FIRST, FIRST + 13 * DAY, [], A_COMMIT)[0] == ""
    assert decide.gate(10, 0, FIRST, FIRST + 14 * DAY, [], A_COMMIT) == (f"the 14-day backstop, with {A_COMMIT}", "")
    assert decide.gate(10, 0, FIRST, FIRST + 60 * DAY, [], "") == ("", (
        f"0 of 10 merges into its trunks since {stamp(FIRST)}, and with no commit since then, no backstop either"))


def test_the_starts_a_run_log_holds_are_its_started_lines_alone_whatever_a_message_runs_over() -> None:
    line = decide.start_line(WORKFLOW, TERMS, resume=False, due="")
    log = (f"2026-10-12T02:00:01Z {decide.dirname(FIRST)} {line}\n"
           "2026-10-13T00:00:00Z 2026-10-13T000000Z failed: collect: git log exited 128: fatal: x\n"
           "hint:\n\nhint: see git help\n"
           f"2026-10-13T00:00:00Z 2026-10-13T000000Z failed: collect: {decide.dirname(FIRST)} {line}\n"
           f"2026-10-14T00:00:00Z 2026-10-14T000000Z {decide.start_line(WORKFLOW, TERMS, resume=True, due='')}\n")

    assert decide.started(log) == [FIRST], "a resumed run started once"
    assert decide.started("") == []


def test_a_runs_first_line_says_what_it_is_of_and_why_it_is_due() -> None:
    focused = Terms(AGENTS, SINCE, FIRST, "the backup scripts", [], None)
    assert decide.start_line(REPO, focused, resume=False, due="3 merges") == (
        "started: repo retro of /agents, 2026-10-05T00:00:00Z to 2026-10-12T02:00:00Z, focus: the backup scripts; due: 3 merges")


def test_the_code_a_workflow_retro_reads_is_the_agents_repos_and_a_repo_retros_every_repos() -> None:
    """The repos `retro/repos` lists are read for their git; their code, and so their merges, are not."""
    assert decide.code_of(WORKFLOW, [AGENTS, Path("/dotfiles")]) == [AGENTS]
    assert decide.code_of(REPO, [Path("/dotfiles"), Path("/quartz")]) == [Path("/dotfiles"), Path("/quartz")]


# ── the terms a run keeps ────────────────────────────────────────────────────


def start(kind: decide.Kind, last: datetime | None = None, since: datetime | None = None) -> datetime:
    return decide.period_start(kind, REPORT, last, FIRST, since, decide.FIRST_WEEKS)


@pytest.mark.parametrize("kind", [WORKFLOW, REPO])
def test_a_period_starts_where_the_last_run_ended_or_at_since(kind: decide.Kind) -> None:
    assert start(kind, last=SINCE) == SINCE
    assert start(kind, last=SINCE, since=SINCE - DAY) == SINCE - DAY


def test_a_repo_retros_first_run_takes_the_eight_weeks_before_it_and_a_workflow_retros_is_refused() -> None:
    assert start(REPO) == FIRST - timedelta(weeks=8)
    with pytest.raises(SystemExit, match="^no earlier run of this retro in /agents/agent/retro/report.md's history: pass --since$"):
        start(WORKFLOW)


KEPT = Terms(AGENTS, SINCE, FIRST, "the suite", [Path("/old/REPORT.md")], "base1")


def test_a_resumed_run_keeps_its_period_focus_seed_and_base() -> None:
    kept = KEPT.kept({"agents": AGENTS}, [AGENTS, Path("/dotfiles")])
    assert decide.resumed(RUN, kept, AGENTS, REPORT, "base1", None, "", []) == KEPT
    assert json.loads(kept)["code"] == {"agents": "/agents"}, "what probe.py may run"
    assert decide.kept_repos(kept) == [AGENTS, Path("/dotfiles")], "not what `retro/repos` lists by then"
    assert decide.kept_repos('{"repo": "/agents"}') == [], "a run collected before run.json held them"


def test_a_run_whose_stages_are_elsewhere_is_brought_back_though_the_report_moved_and_its_commit_is_refused() -> None:
    terms = decide.resumed(RUN, KEPT.kept({}, []), AGENTS, REPORT, "base2", None, "", [], elsewhere=True)
    assert terms == KEPT
    assert "was committed to while the run ran" in decide.uncommittable(AGENT, terms.base, None, "base2", "")


@pytest.mark.parametrize(("change", "says"), [
    ({"kept": None}, f"{RUN} holds no run.json"),
    ({"since": SINCE - WEEK}, f"{RUN} keeps its own period, focus and seed"),
    ({"focus": "the hub"}, f"{RUN} keeps its own period, focus and seed"),
    ({"seed": [Path("/x")]}, f"{RUN} keeps its own period, focus and seed"),
    ({"repo": Path("/dotfiles")}, f"{RUN} is a run of /agents, not of /dotfiles"),
    ({"base": "base2"}, f"{REPORT} was committed to since {RUN.name} began"),
])
def test_a_resume_of_a_run_it_cannot_continue_is_refused_naming_it(change: dict, says: str) -> None:
    given = dict(run=RUN, kept=KEPT.kept({}, []), repo=AGENTS, report=REPORT, base="base1", since=None, focus="", seed=[])
    with pytest.raises(SystemExit) as refused:
        decide.resumed(**given | change)
    assert str(refused.value).startswith(says)


# ── what a stage may touch ───────────────────────────────────────────────────


PLACE = Path("/tmp/retro-x")


def asked(stage: decide.Stage, within: Reach, need: str, reader: bool = False) -> list[str]:
    """The values of one need of a stage's model run, or of one of its readers'."""
    held = decide.held(stage, RUN, within)
    if reader:
        held = json.loads(decide.environment(held, PLACE, "/bin")["SPAWN_NEEDS"])
    return [arg.split("=", 1)[1] for arg in (held if reader else decide.launch(stage, RUN, held, PLACE, "first")) if arg.startswith(f"--{need}=")]


def refused(command: str, stage: decide.Stage, within: Reach, reader: bool = False) -> bool:
    """Whether a stage's command is refused, or its reader's, as `model-runs` holds it: `*` matches any text, a refusal
    wins over a listed command, and a command nobody listed is refused, with nobody to ask."""
    def matches(need: str) -> bool:
        return any(fnmatch.fnmatchcase(command, pattern) for pattern in asked(stage, within, need, reader))
    return matches("refuse") or not matches("command")


HOME = Path("/home/u")
QUARTZ, DOTFILES = HOME / "quartz", HOME / ".dotfiles"
KINDS = {WORKFLOW: decide.reach(WORKFLOW, [AGENTS, DOTFILES], [AGENT, DOTFILES / "agent"]),
         REPO: decide.reach(REPO, [DOTFILES, QUARTZ], [DOTFILES / "agent"])}
STAGES = [pytest.param(kind, stage, id=f"{kind.name}: {stage.name}") for kind in KINDS for stage in kind.stages if not stage.script]


@pytest.mark.parametrize(("kind", "stage"), STAGES)
def test_a_stage_writes_in_its_run_directory_alone_and_runs_no_command_but_gits_reads_and_its_readers(kind: decide.Kind, stage: decide.Stage) -> None:
    within = KINDS[kind]
    assert asked(stage, within, "writes") == [str(RUN)]
    for d in within.git:
        for command in ("push", "status", "diff /dev/null /etc/hosts", "log --output=/x", "blame --contents /x -- a"):
            assert refused(f"git -C {d} {command}", stage, within), command
        assert refused(f"git -C {d} log -p -- a", stage, within) == stage.fresh
    assert refused(f"rm -rf {RUN}", stage, within) and refused("git -C /elsewhere log", stage, within)
    assert not refused("spawn batch-01 'Read it.' --kind understand --model opus --effort medium", stage, within)
    assert not refused("job wait batch-01 --deadline 100", stage, within)
    for command in ("job run x -- rm -rf /data", "job wait batch-01 --log /etc/passwd", "job wait --status /etc/passwd"):
        assert refused(command, stage, within), command
    line = decide.launch(stage, RUN, decide.held(stage, RUN, within), PLACE, "first")
    assert line[line.index("--inherit") + 1] == "nothing"
    assert "--unwaited" in line, "it waits out an outage, as the readers it waits on do"


@pytest.mark.parametrize(("kind", "stage"), STAGES)
def test_a_reader_may_do_what_its_stage_may_but_start_readers(kind: decide.Kind, stage: decide.Stage) -> None:
    within = KINDS[kind]
    for need in ("writes", "hides", "command-timeout"):
        assert asked(stage, within, need, reader=True) == asked(stage, within, need)
    assert set(asked(stage, within, "reads")) - set(asked(stage, within, "reads", reader=True)) == {str(PLACE / "readers")}, \
        "a stage reads its readers' reports, and a reader no other's run"
    commands = asked(stage, within, "command", reader=True)
    assert set(asked(stage, within, "command")) - set(commands) == {"spawn *", "job wait *"}
    assert bool(commands) != stage.fresh, "one of read-fresh's runs no command at all"
    for d in within.git:
        assert refused(f"git -C {d} log --output=/x", stage, within, reader=True)


@pytest.mark.parametrize(("kind", "stage"), STAGES)
def test_what_a_stages_readers_are_kept_in_is_out_of_reach_of_what_it_and_they_write(kind: decide.Kind, stage: decide.Stage) -> None:
    env = decide.environment(decide.held(stage, RUN, KINDS[kind]), PLACE, "/bin")
    kept = [Path(env[name]) for name in ("SPAWN_STATE_DIR", "JOB_STATE_DIR", "JOB_TMUX_SOCKET")]
    for written in map(Path, asked(stage, KINDS[kind], "writes")):
        assert not any(k.is_relative_to(written) for k in kept)
    read = list(map(Path, asked(stage, KINDS[kind], "reads")))
    assert [any(k.is_relative_to(r) for r in read) for k in kept] == [True, False, False], "a job's directory holds the environment as it starts"


@pytest.mark.parametrize(("kind", "stage"), STAGES)
def test_a_stages_prompt_says_how_its_readers_start_and_on_what(kind: decide.Kind, stage: decide.Stage) -> None:
    template, readers = ((decide.HERE / "stages" / f"{name}.md").read_text() for name in (stage.name, "readers"))
    prompt = decide.stage_prompt(replace(stage, model="opus", effort="low"), template, readers,
                                 decide.prompt_values(kind, TERMS, RUN, AGENT, [AGENTS]))
    assert "spawn <reader> '<task>' --kind understand --model opus --effort " in prompt and f"{RUN}/prompts/{stage.name}.md" in prompt
    assert "--effort <effort> --short-cache\n" in prompt
    assert "subagent" not in prompt.lower() and "Agent tool" not in prompt and "{{" not in prompt
    assert ("medium effort" if stage.fresh or stage.name == "prompting" else "at low effort") in prompt


@pytest.mark.parametrize(("kind", "stage"), STAGES)
def test_read_fresh_reads_its_run_directory_alone_and_the_later_stages_the_repos_their_trackers_and_the_skills(
        kind: decide.Kind, stage: decide.Stage) -> None:
    repos = {WORKFLOW: [AGENTS, DOTFILES, AGENT, DOTFILES / "agent"], REPO: [DOTFILES, QUARTZ, DOTFILES / "agent"]}[kind]
    assert stage.fresh == (stage is kind.stages[0])
    assert asked(stage, KINDS[kind], "reads", reader=True) == [str(d) for d in ([RUN] if stage.fresh else [RUN, *repos, decide.HERE.parent])]


@pytest.mark.parametrize("kind", [WORKFLOW, REPO], ids=lambda kind: kind.name)
def test_read_fresh_runs_before_the_months_reading_and_is_told_of_none_of_it(kind: decide.Kind) -> None:
    assert names(list(kind.stages[:2])) == ["read-fresh", "read-messages"]
    template, readers = ((decide.HERE / "stages" / f"{name}.md").read_text() for name in ("read-fresh", "readers"))
    prompt = decide.stage_prompt(kind.stages[0], template, readers, decide.prompt_values(kind, TERMS, RUN, AGENT, [AGENTS]))
    assert "prompting/" not in prompt and "again.md" not in prompt


def test_a_repo_retros_stages_reach_no_session_page_of_its_agent_repos_and_a_workflow_retros_do() -> None:
    sessions = DOTFILES / "agent/sessions"
    for stage in (s for s in REPO.stages[1:] if not s.script):
        assert asked(stage, KINDS[REPO], "hides") == [str(sessions)]
        assert refused(f"git -C {DOTFILES / 'agent'} show HEAD:sessions/0123abcd/session.md", stage, KINDS[REPO])
        assert not refused(f"git -C {QUARTZ} log -p -- quartz.config.ts", stage, KINDS[REPO]), "a listed repo's history is read"
    for stage in (s for s in WORKFLOW.stages[1:] if not s.script):
        assert asked(stage, KINDS[WORKFLOW], "hides") == []
        assert not refused(f"git -C {AGENT} show HEAD:sessions/0123abcd/session.md", stage, KINDS[WORKFLOW])


@pytest.mark.parametrize(("kind", "stage"), STAGES)
def test_the_lens_pass_alone_may_run_the_probes_and_prompting_the_replays_each_on_its_own_run_directory_alone(
        kind: decide.Kind, stage: decide.Stage) -> None:
    command, lens = f"{decide.PROBE} {RUN}", stage.name == "lens-pass"
    replay, prompts = f"{decide.REPLAY} {RUN}", stage.name == "prompting"
    assert refused(command, stage, KINDS[kind]) == (not lens)
    assert refused(replay, stage, KINDS[kind]) == (not prompts) and refused(f"{decide.REPLAY} /data", stage, KINDS[kind])
    assert refused(f"{decide.PROBE} /data", stage, KINDS[kind]) and refused(f"{command}; rm -rf {RUN}", stage, KINDS[kind])
    assert asked(stage, KINDS[kind], "command-timeout") == ([str(decide.STAGE_TIMEOUT)] if lens or prompts else []), \
        "the probes take an hour and more, which is cut off otherwise"
    assert decide.prompt_values(kind, TERMS, RUN, AGENT, [AGENTS])["probe"] == command, "the prompt names the command its rule allows"
    assert decide.prompt_values(kind, TERMS, RUN, AGENT, [AGENTS])["replay"] == replay


def test_a_prompt_names_the_repos_the_code_and_the_focus_and_an_unknown_name_in_one_is_an_error() -> None:
    repos = [AGENTS, DOTFILES]
    workflow = decide.prompt_values(WORKFLOW, TERMS, RUN, AGENT, repos)
    assert (workflow["repos"], workflow["code"]) == ("- /agents\n- /home/u/.dotfiles", "- /agents")
    assert workflow["focus"] == "The user named no focus for this run." and "every interactive session" in workflow["sessions"]
    repo = decide.prompt_values(REPO, KEPT, RUN, AGENT, repos)
    assert repo["code"] == repo["repos"] and '"the suite"' in repo["focus"] and "worked in its repos" in repo["sessions"]
    assert decide.render("{{kind}} of {{repo}}, {{since}}", workflow) == "workflow retro of /agents, 2026-10-05T00:00:00Z"
    with pytest.raises(KeyError):
        decide.render("{{nobody}}", workflow)


# ── which stages run, and what one lacks ─────────────────────────────────────


def names(stages: list[decide.Stage]) -> list[str]:
    return [stage.name for stage in stages]


def test_a_workflow_retro_runs_its_deep_dives_and_a_repo_retro_none() -> None:
    assert names(decide.stages_to_run(WORKFLOW, False, {}.get, "", "")) == ["read-fresh", "read-messages", "follow-up", "go-deep", "lens-pass", "prompting", "synthesize"]
    assert names(decide.stages_to_run(REPO, False, {}.get, "", "")) == ["read-fresh", "read-messages", "follow-up", "lens-pass", "prompting", "synthesize"]


def test_every_stage_runs_on_its_own_model_unless_the_run_names_one() -> None:
    own, named = (decide.stages_to_run(WORKFLOW, False, {}.get, *given) for given in (("", ""), ("claude-sonnet-5-5", "medium")))
    assert [(s.model, s.effort) for s in own] == [(s.model, s.effort) for s in WORKFLOW.stages]
    assert {(s.model, s.effort) for s in named} == {("claude-sonnet-5-5", "medium")}
    line = decide.launch(named[-1], RUN, [], PLACE, "first")
    assert [line[line.index(flag) + 1] for flag in ("--model", "--effort")] == ["claude-sonnet-5-5", "medium"]


WRITTEN = {"batches.json": '[{"name": "batch-01"}, {"name": "sample-01"}]',
           **dict.fromkeys(("notes/batch-01.md", "notes/sample-01.md", "notes/git.md", "follow-up.md", "again.md", "deep/leading-words.md",
                            "deep/permissions.md", "lens-pass/architecture.md", "lens-pass/bloat.md", "lens-pass/tests.md",
                            "lens-pass/footguns.md", "lens-pass/escaped-defects.md", "prompting/patterns.md", "prompting/evidence.md", "report.md", "changes.md"), "written\n"),
           "prompting.json": "{}",
           "take-ups.json": "[]\n"}


@pytest.mark.parametrize(("lost", "runs"), [
    ([], []),
    (["notes/sample-01.md"], ["read-fresh"]),
    (["deep/permissions.md", "report.md"], ["go-deep", "synthesize"]),
])
@pytest.mark.parametrize("how", ["left out", "empty"])
def test_a_resumed_run_runs_the_stages_that_left_out_a_file(lost: list[str], runs: list[str], how: str) -> None:
    files = {name: text for name, text in WRITTEN.items() if name not in lost} | (dict.fromkeys(lost, "") if how == "empty" else {})
    assert names(decide.stages_to_run(WORKFLOW, True, files.get, "", "")) == runs
    assert names(decide.stages_to_run(WORKFLOW, False, files.get, "", "")) == names(list(WORKFLOW.stages)), "a new run runs them all"


def test_a_resumed_run_runs_synthesis_again_where_its_output_failed_its_check() -> None:
    assert names(decide.stages_to_run(WORKFLOW, True, (WRITTEN | synthesis("live", [FAST])).get, "", "")) == ["synthesize"]


def test_a_stage_run_again_says_whether_the_one_before_it_was_cut_off_or_failed_its_check() -> None:
    synthesis = WORKFLOW.stages[-1]
    cut_off = {name: text for name, text in WRITTEN.items() if name != "report.md"}
    assert [decide.why_started(synthesis, ran, read.get) for ran, read in ((False, cut_off), (True, cut_off), (True, WRITTEN | {"take-ups.json": "{"}))] == \
        ["first", "cut-off", "checks"]


def test_a_stage_that_failed_reads_apart_from_one_that_left_out_a_file_and_one_whose_output_fails_its_check() -> None:
    fresh, synthesis = WORKFLOW.stages[0], WORKFLOW.stages[-1]
    assert decide.went_wrong(fresh, 0, WRITTEN.get) == decide.went_wrong(synthesis, 0, WRITTEN.get) == ""
    assert decide.went_wrong(fresh, 143, WRITTEN.get) == "exited 143"
    assert decide.went_wrong(fresh, 0, {"batches.json": WRITTEN["batches.json"], "notes/batch-01.md": "x"}.get) == \
        "left out notes/sample-01.md, notes/git.md"
    broken = WRITTEN | {"take-ups.json": "{"}
    assert decide.went_wrong(synthesis, 0, broken.get).startswith("wrote what fails its check: take-ups.json is no list of take-ups (")
    quoteless = "# R\n\nRun x\n\n## Findings and candidates\n\n### F1 A way of putting it\n\n- **Lens**: prompting\n- **Replay**: a reading\n"
    for stage, file in ((decide.PROMPTING, "prompting/patterns.md"), (synthesis, "report.md")):
        assert "F1 has fewer than two evidence lines" in decide.went_wrong(stage, 0, (WRITTEN | {file: quoteless}).get)
    made_up = json.dumps({"does": [{"cases": [{"at": "2026-12-21T09:00:00Z", "session": "95b46b42", "text": "made up"}]}]})
    assert 'the page quotes "made up"' in decide.went_wrong(decide.READING, 0, (WRITTEN | {"prompting.json": made_up}).get)


def test_the_periods_sessions_are_batched_a_project_together_and_the_older_samples_in_batches_of_their_own() -> None:
    third = decide.BATCH_CHARS // 3 + 1  # two fit in a batch, three do not
    rows = [dict(id=sid, set="sessions", project=f"/repos/{project}", start=f"2026-10-06T{hour:02d}:00:00Z")
            for sid, project, hour in (("b2", "b", 12), ("a1", "a", 9), ("b1", "b", 10), ("a2", "a", 11))]
    rows += [dict(id=f"day{day}", set="sample", project="/repos/a", start=f"2026-09-0{day}T09:00:00Z") for day in (5, 4, 3, 2, 1)]
    size = {"sample/day5.md": decide.BATCH_CHARS + 1}

    batches = decide.batches(rows, lambda digest: size.get(digest, third))

    assert [(b["name"], b["digests"], b["chars"]) for b in batches] == [
        ("batch-01", ["sessions/a1.md", "sessions/a2.md"], 2 * third),
        ("batch-02", ["sessions/b1.md", "sessions/b2.md"], 2 * third),
        ("sample-01", ["sample/day1.md", "sample/day2.md"], 2 * third),
        ("sample-02", ["sample/day3.md", "sample/day4.md"], 2 * third),
        ("sample-03", ["sample/day5.md"], decide.BATCH_CHARS + 1),
    ]


def test_a_first_run_has_no_earlier_report() -> None:
    assert decide.earlier_reports("", "", {}) == {}


# ── where the stages run ─────────────────────────────────────────────────────
# The ticket's rule (the-retros-run-off-the-laptop): the machine a run takes follows what is free, and never
# is one that holds max's own files.

TARGETS = json.dumps([dict(target="agent@pc", account="personal"), dict(target="agent@xmg19", account="personal"),
                      dict(target="agent-hl@pc", account="helferline"), dict(target="max@zephylux", account=None)])


def test_a_run_takes_the_first_free_host_that_isolates_its_worker() -> None:
    listing = "max@zephylux\tnot isolated\nagent@xmg19\tisolated\nagent@pc\tisolated\n"
    assert decide.isolated_host("personal", TARGETS, 0, listing) == "agent@xmg19"
    assert decide.isolated_host("personal", TARGETS, 0, "max@zephylux\tnot isolated\n") == "", "none free now, one may be later"
    assert decide.isolated_host("personal", TARGETS, 3, "") == ""


@pytest.mark.parametrize(("account", "status", "says"), [
    ("work", 0, "no worker host is on the account work"),
    ("", 0, "no worker host is on the account an empty --place names"),
    ("personal", 1, "`hosts place personal` names no host for the stages"),
])
def test_a_placement_no_wait_would_end_is_refused(account: str, status: int, says: str) -> None:
    with pytest.raises(SystemExit) as refused:
        decide.isolated_host(account, TARGETS, status, "max@zephylux\tnot isolated\n")
    assert str(refused.value).startswith(says)


def test_a_placed_run_goes_on_with_the_stages_an_earlier_one_left_and_refuses_what_it_would_drop() -> None:
    def goes_on(left: Path | None, **asked: object) -> bool:
        return decide.picked_up(left, "agent@pc", **dict(resume=None, since=None, focus="", seed=[]) | asked)

    assert goes_on(RUN) and not goes_on(None) and not goes_on(None, focus="the hub")
    assert not goes_on(RUN, resume=RUN), "asked for by name"
    for other in (dict(since=SINCE), dict(focus="the hub"), dict(seed=[Path("/x")]), dict(resume=RUN.with_name("another"))):
        with pytest.raises(SystemExit, match=f"^the stages of {RUN} are still on agent@pc: "):
            goes_on(RUN, **other)


def test_what_the_other_host_runs_is_the_rest_of_this_run_on_the_models_it_was_given_and_no_commit() -> None:
    assert decide.stages_command(AGENTS, RUN, "", "") == ["skills/retro/retro_run.py", "/agents", "--resume", str(RUN), "--stages-only"]
    assert decide.stages_command(AGENTS, RUN, "claude-sonnet-5-5", "medium")[5:] == ["--model", "claude-sonnet-5-5", "--effort", "medium"]


def test_a_path_outside_the_home_cannot_go_to_another_host() -> None:
    home = Path("/home/max")
    assert decide.outside(home, [home / "agents", home / "data/runs/x"]) == ""
    assert decide.outside(home, [home / "agents", Path("/srv/quartz")]).startswith("/srv/quartz is outside /home/max")


def ended(status: str, *printed: str) -> decide.Ended:
    return decide.Ended("\n".join(["host-slots: slot 6 of 8 taken", *printed]).strip(), status)


def test_a_run_says_what_it_sends_largest_first_and_is_refused_past_its_bound() -> None:
    sizes = {"/agents": 1_500_000, "the run directory": 98_500_000}
    assert decide.sending("agent@pc", sizes) == "to send to agent@pc: 100.0 MB (the run directory 98.5 MB, /agents 1.5 MB)"
    assert decide.too_much(sizes, 100, Path("/runs/x")) == ""
    refused = decide.too_much({**sizes, "mx": 100_000}, 100, Path("/runs/x"))
    assert refused.startswith("100.1 MB to send is more than the 100 MB ") and "--resume /runs/x --send-at-most 101 " in refused


def test_what_rsync_would_send_is_read_off_its_statistics() -> None:
    stats = "Number of files: 3\nTotal file size: 9000 bytes\nTotal transferred file size: 1234567 bytes\nLiteral data: 0 bytes\n"
    assert decide.transferred(stats) == 1_234_567


def test_the_log_takes_in_what_a_run_logged_elsewhere_and_not_that_it_was_resumed_there() -> None:
    mine = [f"2026-10-12T02:10:00Z {RUN.name} {event}" for event in ("resumed: workflow retro of /agents", "read-fresh done", "lens-pass done")]
    there = ended("0", mine[0], mine[1], "a warning", mine[2], "")
    assert there.logged(RUN.name) == mine[1:] and there.ran


@pytest.mark.parametrize(("status", "ran", "says"), [
    ("full", False, ""),
    ("gone", False, "the stages on agent@pc left nothing there: "),
    ("", True, "the stages on agent@pc were cut off: "),
    ("1", True, "the stages on agent@pc exited 1: "),
])
def test_stages_that_ended_elsewhere_unfinished_fail_the_run_unless_the_host_was_full(status: str, ran: bool, says: str) -> None:
    there = ended(status, "lens-pass exited 1")
    assert there.ran == ran
    assert there.failed("agent@pc", WORKFLOW.stages[3:]) == (says and f"{says}lens-pass exited 1")
    assert there.failed("agent@pc", []) == "", "every file it owes is there, whatever the status"


def test_stages_cut_off_before_they_printed_anything_say_so() -> None:
    assert decide.Ended("", "").failed("agent@pc", WORKFLOW.stages) == "the stages on agent@pc were cut off: they printed nothing"


def test_a_silent_hosts_run_is_kept_for_the_next_check_which_gives_it_up() -> None:
    assert "the next run with --place looks for its stages there" in decide.given_up("agent@pc", ".cache/mx-runs/x", last_try=False)
    assert "the run is given up, and ~/.cache/mx-runs/x stays there" in decide.given_up("agent@pc", ".cache/mx-runs/x", last_try=True)


# ── the commit ───────────────────────────────────────────────────────────────


@pytest.mark.parametrize(("change", "says"), [
    ({}, ""),
    ({"underway": "a merge"}, "/agents/agent is in the middle of a merge"),
    ({"head": "verdict"}, "/agents/agent/retro/report.md was committed to while the run ran"),
    ({"base": None}, "/agents/agent/retro/report.md was committed to while the run ran"),
    ({"status": "M  retro/report.md\n M retro/report.html\n"}, "retro/report.md, retro/report.html has changes of its own in /agents/agent"),
    ({"status": " M retro/report.md\n"}, "retro/report.md has changes of its own in /agents/agent"),
])
def test_a_report_is_not_committed_over_an_operation_under_way_or_a_verdict_written_into_it(change: dict, says: str) -> None:
    assert decide.uncommittable(**dict(agent=AGENT, base="base1", underway=None, head="base1", status="") | change) == says


def test_the_commits_body_is_the_why_of_each_change_and_its_trailers_the_period() -> None:
    assert decide.commit_message(WORKFLOW, TERMS, "- F1 sharpened\n\n") == (
        "retro: the workflow retro of 2026-10-05 to 2026-10-12\n\n- F1 sharpened\n\n"
        "Retro-since: 2026-10-05T00:00:00Z\nRetro-until: 2026-10-12T02:00:00Z\n")


def test_what_failed_is_said_with_what_git_printed_or_by_its_type() -> None:
    locked = subprocess.CalledProcessError(128, ["git", "-C", "/agents/agent", "commit", "-m", "x"], "", "fatal: index.lock exists\n")
    hook = subprocess.CalledProcessError(1, ["git", "-C", "/agents/agent", "commit"], "the hook says no\n", "")
    assert decide.failure(locked) == "git -C /agents/agent commit -m x exited 128: fatal: index.lock exists"
    assert decide.failure(FileNotFoundError("no seed")) == "FileNotFoundError: no seed"
    assert decide.uncommitted(locked) == "git commit failed (fatal: index.lock exists)"
    assert decide.uncommitted(hook) == "git commit failed (the hook says no)"
    assert decide.uncommitted(KeyError("F1")) == "its page failed (KeyError: 'F1')"


# ── max's take-ups ───────────────────────────────────────────────────────────

FAST = dict(entry="F1", comment="C1", slug="fast-suite", title="Run the suite in parallel", priority=2, size="S",
            brief="The suite takes nine minutes.\n", criteria=["Under two minutes", "No test is skipped"])


def synthesis(state: str, asked: object, changes: str = "- F1: C1 took it up", comments: str = "- C1, 2026-10-14, on the run of x: fix this",
              current: str = "live") -> dict[str, str]:
    """The files synthesis's check reads: F1 in `state` now and in `current` in the report before."""
    report = "# Workflow retro: agents\n\nRun x\n\n## Findings\n\n### F1 The suite is slow\n\n- **State**: {}\n"
    return {"report.md": report.format(state), "previous/current.md": report.format(current), "previous/comments.md": comments,
            "changes.md": changes, "take-ups.json": json.dumps(asked)}


@pytest.mark.parametrize(("files", "says"), [
    (synthesis("taken up as fast-suite", [FAST]), []),
    (synthesis("live", [], changes="- C1 read as context"), []),
    (synthesis("taken up as fast-suite", [FAST], comments="", current="to take up, C1"), []),  # an older run left it to a session to file
    (synthesis("live", [FAST]), ["F1's State does not say `taken up as fast-suite`"]),
    (synthesis("to take up, C1", []), ["F1's State is `to take up, C1`, and the run files a take-up itself"]),
    (synthesis("live", [], changes="- F1 sharpened, C11"), ["changes.md does not say how it read C1"]),
    (synthesis("taken up as fast-suite", [FAST | {"comment": "C9"}]), ["fast-suite answers C9, which is no open comment of the user's"]),
    (synthesis("live", [{"entry": "F1"}]), ["take-ups.json is no list of take-ups ("]),
])
def test_a_synthesis_whose_take_ups_and_report_disagree_is_named_where_they_do(files: dict[str, str], says: list[str]) -> None:
    found = decide.take_up_problems(files.get)
    assert len(found) == len(says) and all(f.startswith(s) for f, s in zip(found, says)), found


def listing(findings: int, candidates: int = 0, dismissed: int = 0) -> str:
    return ("# R\n\nRun x\n\n## Findings and candidates\n\n"
            + "".join(f"### F{n} A friction\n\n- **State**: live\n\n" for n in range(findings))
            + "".join(f"### A{n} A change\n\n- **State**: taken up as a-ticket\n\n" for n in range(candidates))
            + "## Proposed tickets\n\n- a-ticket, b-ticket: one cause, F1\n\n## Watched\n\n- A miss: the rule. \"no\" (0123abcd, 2026-10-06)\n\n## Dismissed\n\n" + "".join(f'- **F{900 + n}** Another. "no" (2026-10-01)\n' for n in range(dismissed)))


def test_a_report_of_more_than_fifty_findings_and_candidates_fails_synthesis_which_a_resumed_run_runs_again() -> None:
    within, over = (WRITTEN | {"report.md": listing(30, candidates, dismissed=12)} for candidates in (20, 21))
    assert decide.went_wrong(decide.SYNTHESIZE, 0, within.get) == "", "the other sections are outside the limit"
    assert decide.went_wrong(decide.SYNTHESIZE, 0, over.get) == (
        "wrote what fails its check: report.md holds 51 findings and candidates, more than the 50 a report may")
    assert names(decide.stages_to_run(WORKFLOW, True, over.get, "", "")) == ["synthesize"]
    prompting = {"report.md": listing(51).replace("- **State**", "- **Lens**: prompting\n- **State**", 4)}
    assert len(decide.over_limit(prompting.get)) == 1, "a prompting finding counts"


def prepared(built: dict[str, str], **named: str) -> dict[str, str]:
    """A report whose entries each name in their Artefacts the patch of the entry given, in the shape REPORT.md gives an entry."""
    return {"patches/built.json": json.dumps(built), "report.md": "# R\n\nRun x\n\n## Findings and candidates\n\n" + "".join(
        f"### {eid} A friction\n\n**Problem**: it hurts.\n\n#### Evidence and references\n\n- **State**: live\n"
        + (f"- **Artefacts**: `show/x/a.svg`, `retro/diffs/{patch}.patch`\n\n" if patch else "\n") for eid, patch in named.items())}


@pytest.mark.parametrize(("files", "says"), [
    (prepared({"F1": "", "A2": "", "F3": ""}, F1="F1", A2="A2", F3="F3", F4=""), []),
    (prepared(dict.fromkeys(("F1", "F2", "F3", "F4"), ""), F1="F1", F2="F2", F3="F3", F4="F4"), ["diffs/ prepares 4 diffs, more than the 3 a report may"]),
    (prepared({"F1": "changes nothing in agents"}, F1="F1"), ["diffs/F1 changes nothing in agents"]),
    (prepared({"F1": ""}, F1=""), ["F1's Artefacts do not name `retro/diffs/F1.patch`, or the report has no F1"]),
    (prepared({"F9": ""}, F1=""), ["F9's Artefacts do not name `retro/diffs/F9.patch`, or the report has no F9"]),
    (prepared({}, F1="F1"), ["F1's Artefacts name `retro/diffs/F1.patch`, which this run did not prepare for it"]),
    (prepared({"F2": ""}, F1="F2", F2="F2"), ["F1's Artefacts name `retro/diffs/F2.patch`, which this run did not prepare for it"]),
])
def test_a_prepared_diff_is_of_an_entry_that_names_it_three_at_most_and_none_is_left_from_an_earlier_run(files: dict[str, str], says: list[str]) -> None:
    assert decide.prepared_problems(files.get) == says
    assert bool(says) == (names(decide.stages_to_run(WORKFLOW, True, (WRITTEN | files).get, "", "")) == ["synthesize"])


def test_a_prepared_diff_is_of_one_of_the_runs_repos() -> None:
    repos = ["agents", "dotfiles"]
    assert decide.unbuildable(["dotfiles"], repos) == ""
    for held, what in (([], "no directory"), (["quartz"], "quartz"), (repos, "agents, dotfiles")):
        assert decide.unbuildable(held, repos) == f"holds {what}, where one directory has the name of one of the run's repos"


COMMENTS = [{"id": "C1", "at": "2026-10-14T09:00:00Z", "text": "definitely fix this\n\nplease"}]
[TAKE_UP] = decide.take_ups(json.dumps([FAST]))


def test_a_ticket_is_filed_open_its_brief_opening_on_the_entry_the_report_and_maxs_words() -> None:
    assert decide.filing(TAKE_UP, COMMENTS, "", FIRST + WEEK) == decide.Filing(
        ["fast-suite", "--status", "open", "--priority", "2", "--size", "S", "--title", "Run the suite in parallel",
         "--message", "file fast-suite: the user took up the retro's F1 in C1"],
        "From the retro's F1, `retro/report.md` of 2026-10-19, which the user took up in their comment C1 on its page, 2026-10-14:\n\n"
        "> definitely fix this\n>\n> please\n\nThe suite takes nine minutes.\n",
        "- [ ] Under two minutes\n- [ ] No test is skipped\n")


def test_a_ticket_already_filed_for_the_same_entry_and_comment_is_not_filed_again() -> None:
    filed = "---\nstatus: open\n---\n\n# Run it\n\n## Brief\n\n" + decide.filing(TAKE_UP, COMMENTS, "", FIRST).brief
    assert decide.filing(TAKE_UP, COMMENTS, filed, FIRST + WEEK) == ""
    assert isinstance(decide.filing(TAKE_UP, COMMENTS, filed.replace("comment C1", "comment C2"), FIRST), decide.Filing), \
        "the tracker refuses a slug another ticket holds"


def test_a_take_up_of_a_comment_the_page_lost_is_not_filed_without_maxs_words() -> None:
    assert decide.filing(TAKE_UP, [], "", FIRST) == "fast-suite takes up C1, which the page's comments do not hold"
