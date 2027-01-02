"""Checks for what each `dispatch` command does, as `dispatch_steps.py` decides it. Run: pytest
test_dispatch_steps.py

Two seams: a command played on a `World`, a project, its tracker and its hosts as data, and the
functions over a run record, a round's files or a remote shell's words. No check starts a process,
reads a file or patches a module. The oracles are `dispatch --help`, each command's
interface, and `/mx:dispatch`, what its orchestrator does with the answer. That `dispatch` performs
the steps on git, tmux and ssh is test_dispatch.py's and test_dispatch_ps.py's.
"""

import json
import re
from pathlib import Path

import pytest

import dispatch_steps as steps
import landing
from dispatch_checks import AGENT, FAR, LAMP, ME, World, a_repo, a_ticket
from dispatch_steps import Done
from history import InMemory
from trial import Worked

SLUG = "warm-preset"
BRANCH = f"refs/heads/ticket/{SLUG}"
MARK = f"refs/remotes/agent-far/ticket/{SLUG}"
SCRATCH = ".local/state/dispatch/lamp-main"
ON_FAR = rf"^{FAR}\$ .*"
PROMPT = LAMP / ".git" / "dispatch" / "prompts" / "main" / f"prompt-{SLUG}.md"
ROUND = PROMPT.parent / "round"
NOBODY = Done(255)  # ssh with no host at the other end


def on_far(**given: object) -> World:
    """warm-preset's run on another host, the round there one commit past `base` in both repos."""
    world = World(**given)
    world.recorded(("main", SLUG, FAR))
    for name in ("code", "agent"):
        world.repos[name].commit("the round", "base", id=f"{name}-round")
        world.held[FAR, name] = {f"ticket/{SLUG}": f"{name}-round"}
    return world


def spawning(**given: object) -> World:
    """A world a spawn of warm-preset starts in."""
    return World(files={PROMPT: "Work it.\n"}, answers={"runs-on": "claude\n"}, **given)


def started(world: World) -> list[str]:
    """Each `dispatch-ctl spawn` or `resume` asked of a host."""
    return [line for line in world.ran if re.search(r"dispatch-ctl (spawn|resume) ", line)]


def built(world: World, *names: str, merged: bool = False) -> None:
    """warm-preset's branch in each repo, one commit past the trunk, and merged into it or not."""
    for name in names:
        repo = world.repos[name]
        repo.tips[BRANCH] = repo.commit(f"warm in {name}", "base", id=f"{name}-tip")
        if merged:
            merge(repo)


def merge(repo: InMemory, branch: str = BRANCH) -> None:
    trunk = f"refs/heads/{repo.head}"
    repo.tips[trunk] = repo.commit("merged", repo.tips[trunk], repo.tips[branch])


def landed(world: World, *ranges: str, merged: bool = False, status: str = "review", slug: str = SLUG) -> str:
    """What `tracker land` and `accept` print of a round of <ranges>, the ticket left at <status>."""
    ticket = {**world.ticket(slug), "status": status, "diff": list(ranges)}
    return json.dumps({"tickets": [ticket], "merged": merged, "round": [{"range": one} for one in ranges]})


# ---- the command line, and where a command runs --------------------------------


@pytest.mark.parametrize(("args", "says"), [
    (["light"], "unknown command: light"),
    (["claim"], "claim takes a ticket's slug"),
    (["ctl", "--host"], "--host takes user@host"),
    (["ctl", "--account", ""], "--account takes the account a record names"),
    (["ctl", "--needs"], "--needs takes a capability a host offers (`hosts`)"),
    (["ctl", "--setup-cmd", ""], "--setup-cmd takes the project's setup line"),
    (["ctl", "--host", "agent@far", "spawn"], "spawn takes a ticket's slug"),
    (["ctl", "spawn", "warm-preset"], "spawn takes the model right after the slug: dispatch ctl spawn warm-preset <model>"),
    (["ctl", "resume", "warm-preset", "--effort", "low"], "resume takes the model right after the slug: dispatch ctl resume warm-preset <model>"),
    (["review", "warm-preset", "--verify", "true"], "review takes --merge, then --verify <cmd>, after the slug, or nothing"),
    (["review", "warm-preset", "--merge", "--verify", "make", "test"], "review takes --merge, then --verify <cmd>, after the slug, or nothing"),
    (["review", "warm-preset", "--merge", "--verify"], "--verify takes the command that checks a merge"),
    (["accept", "warm-preset", "--merge"], "accept takes --verify <cmd> after the slug, or nothing"),
    (["accept", "warm-preset", "--verify", "make", "test"], "accept takes --verify <cmd> after the slug, or nothing"),
    (["accept", "warm-preset", "--verify"], "--verify takes the command that checks a merge"),
    (["ps", "--wide"], "ps takes --color and --follow, or --session and ids, and nothing else"),
    (["ps", "--session"], "--session takes the ids of one or more sessions"),
    (["peek", "warm-preset", "ten"], "peek takes a number of lines, not `ten`"),
])
def test_a_command_typed_wrong_is_refused_before_it_reads_or_writes_anything(args: list[str], says: str) -> None:
    world = World()
    assert (world.play(*args), world.said, world.ran) == (1, [says], [])


@pytest.mark.parametrize("broken, says", [
    ({"answers": {"--show-toplevel": 128}}, "not in a git worktree"),
    ({"repos": {"code": InMemory(head="base", graph=a_repo().graph), "agent": a_repo()}},
     "detached HEAD; run this on the branch the ticket branches cut from"),
    ({"repos": {"code": a_repo(), "agent": InMemory(head="base", graph=a_repo().graph)}},
     f"{AGENT} is on a detached HEAD; ticket files are written on the branch it has out"),
    ({"answers": {f"-C {AGENT} rev-parse --show-toplevel": str(LAMP)}},
     f"{AGENT} is no git repo of its own, so this project is not two repos yet; /mx:project-setup splits it out"),
    ({"tracker": {"root": None}}, "tracker refused root"),
])
def test_a_command_in_no_project_of_two_repos_on_a_branch_each_is_refused_by_name(broken: dict, says: str) -> None:
    world = World([a_ticket(SLUG, "open")], **broken)
    assert world.play("claim", SLUG) == 1
    assert world.said == [says] and world.ticket(SLUG)["status"] == "open"


def test_a_word_for_a_remote_shell_is_quoted_and_its_leading_equals_sign_escaped() -> None:
    assert steps.remote_line(["tmux", "attach", "-t", "=name:", "it's", "a b", ""]) == r"""tmux attach -t \=name: 'it'"'"'s' 'a b' ''"""


# ---- claim and prompt ----------------------------------------------------------


def test_a_claim_is_taken_from_the_frontier_and_a_claimed_ticket_is_in_somebodys_hands() -> None:
    world = World([a_ticket(SLUG, "open")])
    assert world.play("claim", SLUG) == 0
    assert world.ran[-1] == f"tracker set {SLUG} status=claimed --message claim {SLUG}"
    assert world.play("claim", SLUG) == 1
    assert world.said == [f"{SLUG} is already claimed; a claim is taken from the frontier"]


def test_what_a_tracker_write_prints_is_shown() -> None:
    world = World([a_ticket(SLUG, "open")], tracker={"set": "warm-preset open → claimed\n"})
    assert world.play("claim", SLUG) == 0
    assert world.printed == ["warm-preset open → claimed"]


def test_a_claim_the_tracker_refuses_fails() -> None:
    world = World([a_ticket(SLUG, "open")], tracker={"set": None})
    assert world.play("claim", SLUG) == 1
    assert world.said == ["tracker refused set"]


def test_a_ticket_the_tracker_lacks_is_named_with_the_tracker_it_is_not_in() -> None:
    world = World()
    assert world.play("accept", "warm-presett") == 1
    assert world.said == [f"no ticket warm-presett in the tracker at {AGENT}/tickets"]


def test_a_message_waits_here_for_the_tickets_next_round() -> None:
    world = World(typed="Work it.\n")
    assert world.play("prompt", SLUG) == 0
    assert world.files == {PROMPT: "Work it.\n"}


# ---- the run record --------------------------------------------------------------

# warm-preset ran here first and on agent@far since, while another branch, lamp-ui, has runs of its
# own, one of them of warm-preset too, on a host main has none on.
RUN_RECORD = (f"main\twarm-preset\t{ME}\nlamp-ui\twarm-preset\tagent@near\nmain\twarm-preset\tagent@far\n"
              f"main\tdim-preset\t{ME}\nlamp-ui\tcold-preset\tagent@near\n")


@pytest.mark.parametrize("base, slug, host", [
    ("main", "warm-preset", "agent@far"), ("lamp-ui", "warm-preset", "agent@near"), ("main", "cold-preset", "")])
def test_a_ticket_is_followed_to_the_host_its_branch_last_ran_it_on(base: str, slug: str, host: str) -> None:
    assert steps.host_of(RUN_RECORD, base, slug) == host


def test_a_host_holds_the_runs_of_a_branch_that_last_went_there() -> None:
    assert [steps.runs_on(RUN_RECORD, "main", host) for host in (ME, "agent@far", "agent@near")] == [["dim-preset"], ["warm-preset"], []]


def test_the_hosts_a_branch_fans_out_over_are_each_host_it_has_a_run_on_once() -> None:
    assert sorted(steps.hosts_used(RUN_RECORD, "main")) == ["agent@far", ME]


def test_a_forgotten_run_leaves_every_other_run_on_file() -> None:
    assert steps.forgotten(RUN_RECORD, "main", "warm-preset") == (
        f"lamp-ui\twarm-preset\tagent@near\nmain\tdim-preset\t{ME}\nlamp-ui\tcold-preset\tagent@near\n")


def test_a_run_recorded_on_local_is_found_on_this_machine_by_its_name() -> None:
    world = World()
    world.recorded(("main", SLUG, "local"), ("main", "dim-preset", FAR))
    assert world.play("wait", SLUG) == 0
    assert world.ran[-1] == f"bash /home/agent/{SCRATCH}/dispatch-ctl wait {SLUG}"
    assert world.runs == [("main", SLUG, ME), ("main", "dim-preset", FAR)]


# ---- the register of sessions ------------------------------------------------------


def sessions_runs(world: World, *sessions: str) -> list[str]:
    """The rows `dispatch ps --session` prints under its header, having asked no host."""
    assert world.play("ps", "--session", *sessions) == 0 and world.ran == []
    assert world.printed[0] == "HOST\tBASE\tTICKET\tLAST\tAT"
    return [" ".join(row.split("\t")) for row in world.printed[1:]]


def test_a_run_is_found_by_each_session_that_had_a_part_in_it_with_what_was_last_done_to_it() -> None:
    world = spawning(session="first")
    world.play("ctl", "--host", FAR, "spawn", SLUG, "opus")
    assert sessions_runs(world, "first") == [f"{FAR} main {SLUG} started 2026-10-06T08:00:00+00:00"]
    world.session, world.now, world.answers["dispatch-ctl wait"] = "second", "2026-10-06T09:00:00+00:00", 5
    world.play("wait", SLUG, "--deadline", "60")
    assert sessions_runs(world, "first") == sessions_runs(world, "second") == sessions_runs(world, "first", "second") == [
        f"{FAR} main {SLUG} waited 2026-10-06T09:00:00+00:00"], "it runs on past the deadline"
    assert sessions_runs(world, "third") == []
    world.session, world.answers["dispatch-ctl wait"] = "", 0
    world.play("wait", SLUG)
    assert [row.split()[3] for row in sessions_runs(world, "first")] == ["ended"], "as the user saw from a shell of theirs"


@pytest.mark.parametrize("command, code, last", [
    (("wait", SLUG), 0, "ended"), (("wait", SLUG), 1, "ended"), (("wait", SLUG), 2, "waited"), (("ctl", "wait", SLUG), 0, "ended"),
    (("ctl", "stop", SLUG), 0, "ended"), (("ctl", "stop", SLUG), 1, None), (("ctl", "log", SLUG), 0, None)])
def test_what_a_command_saw_of_a_run_is_what_is_known_of_it_here(command: tuple[str, ...], code: int, last: str | None) -> None:
    world = on_far(session="first", answers={"dispatch-ctl (wait|stop)": code})
    assert world.play(*command) == code
    assert [row.split()[3] for row in sessions_runs(world, "first")] == ([last] if last else [])


def test_a_wait_is_on_the_register_while_it_waits() -> None:
    world = on_far(session="first")
    seen = []
    world.answers["dispatch-ctl wait"] = lambda: seen.append(next(text for at, text in world.files.items() if at.name == "sessions")) or Done(0)
    world.play("wait", SLUG)
    assert [last for *_, last, _ in steps.runs_of(seen[0], ["first"])] == ["waited"]


@pytest.mark.parametrize("sub, last", [("spawn", "started"), ("resume", "resumed")])
def test_a_run_is_on_the_register_once_it_started(sub: str, last: str) -> None:
    world = {"spawn": spawning, "resume": resuming}[sub](session="first")
    world.answers[f"dispatch-ctl {sub}"] = 1
    world.play("ctl", "--host", FAR, sub, SLUG, "opus")
    assert sessions_runs(world, "first") == []
    del world.answers[f"dispatch-ctl {sub}"]
    assert world.play("ctl", "--host", FAR, sub, SLUG, "opus") == 0
    assert [row.split()[3] for row in sessions_runs(world, "first")] == [last]


def test_a_run_cleaned_up_leaves_the_register_and_one_of_its_slug_elsewhere_stays() -> None:
    world = on_far(session="first", answers={"dispatch-ctl wait": 5})
    world.play("wait", SLUG)
    register = Path("/home/agent/.local/state/dispatch/sessions")
    world.files[register] += f"first\tstarted\t2026-10-06T07:00:00+00:00\t{ME}\t/w/other/.git/dispatch\tmain\t{SLUG}\n"
    assert [row.split()[0] for row in sessions_runs(world, "first")] == [FAR, ME], "the newest first"
    world.play("ctl", "cleanup", SLUG)
    assert [row.split()[0] for row in sessions_runs(world, "first")] == [ME]


# ---- ctl -------------------------------------------------------------------------


@pytest.mark.parametrize("asked", [[], ["-h"], ["--help"]])
def test_a_ctl_with_no_command_becomes_dispatch_ctls_help(asked: list[str]) -> None:
    world = World()
    world.play("ctl", *asked)
    assert world.ran == ["bash /mx/skills/dispatch/dispatch-ctl --help"]


def test_a_ctl_with_flags_alone_is_told_a_command_is_missing() -> None:
    world = World()
    assert world.play("ctl", "--account", "work") == 1
    assert world.said == ["ctl takes a dispatch-ctl command after its flags"]


@pytest.mark.parametrize("command", [("stop", SLUG), ("log", SLUG, "50"), ("wait", SLUG)])
def test_a_command_about_a_run_goes_to_the_host_its_ticket_is_on_and_answers_as_dispatch_ctl_does(command: tuple[str, ...]) -> None:
    world = on_far(answers={"dispatch-ctl": 5}, env={"DISPATCH_EFFORT": "low", "AGENT_FILE_LIMIT": "1G"})
    assert world.play("ctl", *command) == 5
    assert world.ran[-1] == f"{FAR}$ env DISPATCH_EFFORT=low AGENT_FILE_LIMIT=1G bash {SCRATCH}/dispatch-ctl {' '.join(command)}"


def test_a_command_about_a_run_nothing_records_asks_for_its_host() -> None:
    world = World()
    assert world.play("ctl", "stop", SLUG) == 1
    assert world.said == [f"no run of {SLUG} recorded here; `queue` shows what has not started yet, and --host names the host to run this on"]


def test_a_spawn_naming_this_machine_local_is_refused_with_its_name() -> None:
    world = spawning()
    assert world.play("ctl", "--host", "local", "spawn", SLUG, "opus") == 1
    assert world.said == [f"--host takes this machine by its name, {ME}, as it takes any other"]


def test_a_spawn_naming_its_host_and_what_placement_reads_is_refused() -> None:
    world = spawning()
    assert world.play("ctl", "--host", FAR, "--needs", "gpu", "spawn", SLUG, "opus") == 1
    assert world.said == [f"--account and --needs place a spawn, and {SLUG} goes to {FAR}: pass them to a spawn with no run recorded and no --host"]


def test_a_ticket_the_user_is_in_the_loop_for_is_never_handed_to_a_worker() -> None:
    world = spawning(tickets=[a_ticket(SLUG, **{"needs-user": True})])
    assert world.play("ctl", "--host", FAR, "spawn", SLUG, "opus") == 1
    assert world.said == [f"{SLUG} needs the user in the loop: it is worked with them, never handed to a worker"]
    assert not any(FAR in line for line in world.ran)


def test_a_ticket_no_reader_can_read_reaches_no_worker() -> None:
    world = spawning(tracker={"data": None})
    assert world.play("ctl", "--host", FAR, "spawn", SLUG, "opus") == 1
    assert world.said == ["tracker refused data"] and not any(FAR in line for line in world.ran)


def test_a_runner_that_is_no_file_stops_the_spawn_before_the_host_is_touched() -> None:
    world = spawning(runner="/w/no-such-runner.sh")
    assert world.play("ctl", "--host", FAR, "spawn", SLUG, "opus") == 1
    assert world.said == ["DISPATCH_RUNNER=/w/no-such-runner.sh is not a file"]
    assert not any(FAR in line for line in world.ran) and world.runs == []


# ---- staging a host ------------------------------------------------------------------


def test_a_spawn_takes_the_number_the_queue_gave_it_along_and_a_resume_none() -> None:
    env = {"QUEUE_START": "max@laptop 7 5"}
    world = spawning(env=env)
    assert world.play("ctl", "--host", FAR, "spawn", SLUG, "opus") == 0
    assert started(world) == [f"{FAR}$ env DISPATCH_HARNESS=claude 'QUEUE_START=max@laptop 7 5' bash {SCRATCH}/dispatch-ctl spawn {SLUG} opus"]
    world = resuming(env=env)
    assert world.play("ctl", "resume", SLUG, "opus") == 0 and "QUEUE_START" not in started(world)[0]


def test_a_first_spawn_stages_its_host_and_starts_the_worker_on_the_tickets_context() -> None:
    world = spawning()
    world.recorded(("lamp-ui", "dim-preset", ME))
    assert world.play("ctl", "--host", FAR, "--setup-cmd", "make it", "spawn", SLUG, "opus", "--effort", "low") == 0
    assert world.remotes == {("code", "agent-far"): f"{FAR}:repos/dispatch/lamp.git", ("agent", "agent-far"): f"{FAR}:repos/dispatch/lamp-agent.git"}
    assert f"{FAR}$ bash {SCRATCH}/dispatch-ctl init lamp main '' '' '' main" in world.ran
    assert next(one for one in world.given if one.input).input == "digest\n", "the stamp"
    assert [line for line in world.ran if " push " in line] == [
        f"git -C {AGENT} push -q --no-verify agent-far main", f"git -C {LAMP} push -q --no-verify agent-far main"]
    assert started(world) == [f"{FAR}$ env DISPATCH_HARNESS=claude bash {SCRATCH}/dispatch-ctl spawn {SLUG} opus --effort low"]
    assert world.runs == [("lamp-ui", "dim-preset", ME), ("main", SLUG, FAR)]
    context = f"# {SLUG}, as it stands\n"
    assert world.files[ROUND / f"ticket-{SLUG}.md"] == context, "what the next round's is compared with"
    assert world.files[ROUND / f"prompt-{SLUG}.md"] == world.files[ROUND / f"context-{SLUG}.md"] == f"{context}\n## this round's message\n\nWork it.\n"


def test_every_file_reaches_a_host_through_a_side_directory_and_a_rename() -> None:
    world = spawning(runner="/w/run.sh")
    world.files[Path("/w/run.sh")] = "#!/bin/sh\n"
    assert world.play("ctl", "--host", FAR, "spawn", SLUG, "opus") == 0
    aside = f"{SCRATCH}/.staging.7"
    at = world.ran.index(f"scp -q /w/run.sh {FAR}:{aside}/")
    assert world.ran[at - 1:at + 3] == [f"{FAR}$ mkdir -p {aside}", f"scp -q /w/run.sh {FAR}:{aside}/",
                                       f"{FAR}$ mv {aside}/run.sh {SCRATCH}/runner-{SLUG}", f"{FAR}$ rmdir {aside}"]
    assert f"DISPATCH_RUNNER=runner-{SLUG}" in started(world)[0]


def test_a_host_staged_as_things_stand_takes_a_new_setup_line_and_nothing_else() -> None:
    world = spawning()
    world.answers["cat .*/stamp"] = "digest\n"
    assert world.play("ctl", "--host", FAR, "spawn", SLUG, "opus") == 0
    assert not any("/aside/" in line or " init " in line for line in world.ran)
    assert world.play("ctl", "--host", FAR, "--setup-cmd", "make it", "spawn", SLUG, "opus") == 0
    assert [line for line in world.ran if "/aside/" in line] == [f"scp -q /aside/setup {FAR}:{SCRATCH}/.staging.7/"]
    assert not any(" init " in line for line in world.ran)


def test_on_this_machine_a_spawn_cuts_from_the_checkouts_here_and_pushes_nothing() -> None:
    world = spawning()
    assert world.play("ctl", "--host", ME, "spawn", SLUG, "opus") == 0
    scratch = f"/home/agent/{SCRATCH}"
    assert f"bash {scratch}/dispatch-ctl init lamp main {LAMP} /w {AGENT} main" in world.ran
    assert f"cp /aside/dispatch-ctl {scratch}/.staging.7/" in world.ran
    assert not any(" push " in line or " remote " in line or line.startswith("ssh") for line in world.ran)


@pytest.mark.parametrize("pattern, answer, says", [
    ("mkdir -p", 255, f"cannot reach {FAR}"),
    (r"\$ (mkdir -p|sh -c)", 3, f"{FAR}: its /home is locked: `hosts unlock far` opens it, and nothing is spawned or resumed there till then"),
    ("^bare ", 1, f"staging {FAR} stopped at its bare repos; the line above says why"),
    ("dispatch-ctl init", 1, f"init on {FAR} failed"),
    ("^scp", 1, f"copying dispatch-ctl to {FAR}:{SCRATCH} failed"),
])
def test_a_host_that_fails_while_it_is_staged_starts_no_worker_and_is_named(pattern: str, answer: int, says: str) -> None:
    world = spawning()
    world.answers[pattern] = answer
    assert world.play("ctl", "--host", FAR, "spawn", SLUG, "opus") == 1
    assert world.said == [says]
    assert started(world) == [] and world.runs == [] and not any("tee" in line for line in world.ran), "and is staged again next time"


@pytest.mark.parametrize("at, says", [
    ("/elsewhere.git", f"remote agent-far at {AGENT} names /elsewhere.git, not {FAR}:repos/dispatch/lamp-agent.git, the host's bare repo, so nothing is pushed there"),
    (f"{FAR}:repos/dispatch/workspace-agent.git", None),
])
def test_a_hosts_remote_left_by_an_older_project_name_is_repointed_and_somebody_elses_stops_the_spawn(at: str, says: str | None) -> None:
    world = spawning(remotes={("agent", "agent-far"): at})
    assert world.play("ctl", "--host", FAR, "spawn", SLUG, "opus") == (1 if says else 0)
    if says:
        assert world.said == [says, f"staging {FAR} stopped at its git remotes; the line above says why"]
        assert world.remotes["agent", "agent-far"] == at and not any(" push " in line for line in world.ran)
    else:
        assert world.remotes["agent", "agent-far"] == f"{FAR}:repos/dispatch/lamp-agent.git"


# ---- spawn ---------------------------------------------------------------------------


def test_a_ticket_with_no_run_or_no_message_says_what_starts_one() -> None:
    world = World(answers={"runs-on": "claude\n"})
    assert (world.play("push"), world.printed) == (0, ["no run recorded for main: no host holds it yet"])
    assert world.play("fetch", SLUG) == 1
    assert world.said == [f"no run of {SLUG} recorded here; spawn it: dispatch ctl spawn {SLUG} <model>"]
    assert world.play("ctl", "--host", ME, "spawn", SLUG, "opus") == 1
    assert world.said == [f"no message for {SLUG} here; write one: dispatch prompt {SLUG} < <file>"]
    assert world.runs == [] and not any("mkdir" in line for line in world.ran), "nothing staged and no run recorded"


def test_a_spawn_whose_context_the_tracker_refuses_starts_no_worker() -> None:
    world = spawning(tracker={"context": None})
    assert world.play("ctl", "--host", ME, "spawn", SLUG, "opus") == 1
    assert world.said == ["tracker refused context", f"could not assemble {SLUG}'s prompt; `tracker context {SLUG}` says why"]
    assert started(world) == []


def test_a_model_no_base_harness_is_known_for_starts_no_worker() -> None:
    world = spawning()
    world.answers["runs-on"] = 1
    assert world.play("ctl", "--host", ME, "spawn", SLUG, "opus") == 1
    assert world.said == ["`runs-on opus` failed, so nothing says which base harness the worker runs on"]


@pytest.mark.parametrize("refused, why, says", [
    (f"{LAMP} push", "! [remote rejected] main -> main (branch is currently checked out)", f"pushing main of the code repo to {FAR} failed: branch is currently checked out"),
    (f"{AGENT} push", "ssh: gone", f"pushing main of the agent repo to {FAR} failed: the lines above say why"),
])
def test_a_spawn_on_a_host_that_refuses_this_branch_starts_no_worker(refused: str, why: str, says: str) -> None:
    world = spawning()
    world.answers[refused] = Done(1, f"To far\n {why}\nerror: failed\n")
    assert world.play("ctl", "--host", FAR, "spawn", SLUG, "opus") == 1
    assert world.said == [says, f"{SLUG} is not spawned: {FAR} did not take this branch's tip, as the lines above say"]
    assert len([line for line in world.ran if " push " in line]) == 2, "the other repo's is pushed all the same"


def test_a_spawn_carries_the_ticket_branches_here_and_stops_at_one_its_host_refuses() -> None:
    world = spawning()
    built(world, "agent")
    assert world.play("ctl", "--host", FAR, "spawn", SLUG, "opus") == 0
    push = f"git -C {AGENT} push -q --no-verify agent-far ticket/{SLUG}:refs/heads/ticket/{SLUG}"
    assert [line for line in world.ran if "ticket/" in line and " push " in line] == [push]
    world.answers[re.escape(push)] = 1
    assert world.play("ctl", "--host", FAR, "spawn", SLUG, "opus") == 1
    assert started(world) == [] and world.said[0].startswith(f"pushing ticket/{SLUG} of the agent repo to {FAR} failed")
    assert f"`dispatch fetch {SLUG}` first" in world.said[1] and "did not take its ticket branches" in world.said[2]


def listing_backend(world: World, slug: str = SLUG) -> InMemory:
    """`Backend`, nested in the project, on trunk `development`, named by the ticket."""
    world.ticket(slug)["repos"] = ["Backend"]
    return world.lists("Backend", a_repo("development"), str(LAMP / "Backend"), "development", "make backend")


def test_a_spawn_gives_its_worker_each_listed_repo_the_ticket_names_from_the_trunk_that_is_ahead() -> None:
    world = spawning()
    backend = listing_backend(world)
    backend.tips["refs/remotes/origin/development"] = backend.commit("a PR merged there", "base")
    jarvis = world.lists("jarvis", a_repo())
    jarvis.tips["refs/remotes/origin/main"] = jarvis.commit("theirs", "base")
    jarvis.tips["refs/heads/main"] = jarvis.commit("mine", "base")
    world.ticket(SLUG)["repos"].append("jarvis")

    assert world.play("ctl", "--host", FAR, "spawn", SLUG, "opus") == 0
    assert {f"bare {FAR}:repos/dispatch/lamp-Backend.git {LAMP}/Backend", f"bare {FAR}:repos/dispatch/lamp-jarvis.git /w/jarvis"} <= {*world.ran}
    assert f"git -C {LAMP}/Backend push -q --no-verify agent-far-lamp +origin/development:refs/heads/development" in world.ran
    assert "git -C /w/jarvis push -q --no-verify agent-far-lamp +main:refs/heads/main" in world.ran, "diverged, so the local one"
    assert started(world)[0].endswith(f"spawn {SLUG} opus --repo Backend development Backend '' --repo jarvis main '' ''")
    assert f"- Backend: `Backend/` in your worktree, from `development`\n- jarvis: `../jarvis-{SLUG}`, beside your worktree, from `main`\n" \
        in world.files[ROUND / f"context-{SLUG}.md"]

    assert world.play("ctl", "--host", ME, "spawn", SLUG, "opus") == 0
    assert started(world)[0].endswith(f"--repo Backend origin/development Backend {LAMP}/Backend --repo jarvis main  /w/jarvis")
    assert pushed(world) == []


@pytest.mark.parametrize("broken", [{"^bare .*Backend": 1}, {"Backend push": 1}])
def test_a_host_that_does_not_take_a_listed_repos_base_starts_no_worker(broken: dict[str, int]) -> None:
    world = spawning()
    listing_backend(world)
    world.answers.update(broken)
    assert world.play("ctl", "--host", FAR, "spawn", SLUG, "opus") == 1
    assert started(world) == [] and world.said[-1] == f"{SLUG} is not spawned: {FAR} did not take the base of a listed repo, as the lines above say"


def test_a_listed_repo_whose_remote_for_the_host_points_elsewhere_is_pushed_nothing() -> None:
    world = spawning(remotes={("Backend", "agent-far-lamp"): "/elsewhere.git"})
    listing_backend(world)
    assert world.play("ctl", "--host", FAR, "spawn", SLUG, "opus") == 1
    assert world.said[0].startswith(f"remote agent-far-lamp at {LAMP}/Backend names /elsewhere.git, not {FAR}:repos/dispatch/lamp-Backend.git")
    assert not any("Backend push" in line for line in world.ran) and started(world) == []


def test_a_ticket_naming_a_repo_the_list_lacks_starts_no_worker() -> None:
    world = spawning(tickets=[a_ticket(SLUG, repos=["attic"])])
    assert world.play("ctl", "--host", FAR, "spawn", SLUG, "opus") == 1
    assert world.said == [f"{SLUG}'s repos: names attic, which `tracker repos` does not list"]
    world.tracker["repos"] = None
    assert world.play("ctl", "--host", FAR, "spawn", SLUG, "opus") == 1
    assert world.said == ["tracker refused repos"]


# ---- placing a spawn, and waiting for a slot ----------------------------------------------


def test_a_placed_spawn_takes_its_account_from_the_flag_else_the_environment() -> None:
    world = spawning()
    world.answers |= {"hosts place": f"{FAR}\tisolated\n", "runs-on gemini-4-neon": "agy\n"}
    asked = []
    for env, flags in (({}, []), ({"DISPATCH_ACCOUNT": "work"}, []), ({"DISPATCH_ACCOUNT": "work"}, ["--account", "other", "--needs", "gpu", "--needs", "display"])):
        world.env = env
        world.recorded()
        assert world.play("ctl", *flags, "spawn", SLUG, "gemini-4-neon") == 0
        assert world.said == [f"placing {SLUG} on {FAR}"] and world.runs == [("main", SLUG, FAR)]
        asked += [line for line in world.ran if line.startswith("hosts place")]
    assert asked == ["hosts place personal --harness agy", "hosts place work --harness agy", "hosts place other --needs gpu --needs display --harness agy"]


@pytest.mark.parametrize("code, says", [
    (1, f"no worker host could ever take {SLUG}; `hosts place` says why above"), (2, f"`hosts place` failed, so no host was chosen for {SLUG}")])
def test_a_spawn_the_placer_finds_no_host_for_is_refused_at_once(code: int, says: str) -> None:
    world = spawning()
    world.answers["hosts place"] = code
    assert world.play("ctl", "--needs", "gpu", "spawn", SLUG, "opus") == 1
    assert world.said == [says] and world.waits == []


def test_a_spawn_with_no_placer_here_is_refused_and_told_to_name_its_host() -> None:
    world = spawning(installed=False)
    assert world.play("ctl", "spawn", SLUG, "opus") == 1
    assert world.said == [f"no `hosts` here to place {SLUG} from; --host names the host to run it on"]


def test_a_placed_spawn_every_machine_turned_away_asks_again_and_leaves_no_run_recorded_meanwhile() -> None:
    world = spawning()
    rounds = iter([Done(0, f"{FAR}\n{ME}\n"), Done(3), Done(0, f"{ME}\n")])
    world.answers["hosts place"] = lambda: next(rounds)
    codes = iter([3, 3, 0])
    recorded = []
    world.answers["dispatch-ctl spawn"] = lambda: (recorded.append(world.runs), Done(next(codes)))[1]
    assert world.play("ctl", "spawn", SLUG, "opus") == 0
    assert world.waits == [("slot", 60)] * 2
    assert f"no room on any machine {SLUG} may go to; looking again in 60s" in world.said
    assert recorded == [[("main", SLUG, FAR)], [("main", SLUG, ME)], [("main", SLUG, ME)]], "none left behind by the one before"


def test_a_spawn_on_the_machine_it_named_waits_there_and_keeps_its_record() -> None:
    world = spawning()
    codes = iter([3, 1])
    world.answers["dispatch-ctl spawn"] = lambda: Done(next(codes))
    recorded = []
    world.waited = lambda: recorded.append(set(world.runs))
    assert world.play("ctl", "--host", FAR, "spawn", SLUG, "opus") == 1
    assert world.waits == [("slot", 60)] and world.said == [f"no room on the machine of {FAR}; looking again in 60s"]
    assert recorded == [{("main", SLUG, FAR)}] and set(world.runs) == recorded[0], "a failed spawn still says where to look"
    assert ROUND / f"ticket-{SLUG}.md" not in world.files, "no round started on that context"


# ---- the queue ---------------------------------------------------------------------------------


def test_a_spawn_without_a_host_is_handed_to_the_queue_with_what_starts_it_later() -> None:
    world = spawning(env={"PATH": "/bin", "DISPATCH_EFFORT": "low", "AGENT_FILE_LIMIT": "100G", "SECRET": "x"}, session="s1", runner="/w/runner")
    world.files[Path("/w/runner")] = ""
    world.answers |= {"^queue add": 0, "runs-on gemini-4-neon": "agy\n"}
    assert world.play("ctl", "--account", "work", "--needs", "gpu", "--setup-cmd", "make it", "spawn", SLUG, "gemini-4-neon", "--kind", "make") == 0
    assert world.given[-1].command == (
        "queue", "add", f"dispatch-lamp-{SLUG}", "--account", "work", "--needs", "gpu", "--harness", "agy", "--",
        "env", "PATH=/bin", "DISPATCH_EFFORT=low", "AGENT_FILE_LIMIT=100G", "DISPATCH_RUNNER=/w/runner", "DISPATCH_SESSION=s1", "DISPATCH_QUEUED=main", "DISPATCH_ACCOUNT=work",
        "/mx/skills/dispatch/dispatch.py", "ctl", "--host", "{}", "--setup-cmd", "make it", "spawn", SLUG, "gemini-4-neon", "--kind", "make")
    assert (started(world), world.runs, world.waits) == ([], [], [])


def test_a_spawn_the_queue_does_not_take_starts_nothing_and_says_so() -> None:
    world = spawning()
    world.answers["^queue add"] = 1
    assert (world.play("ctl", "--needs", "gpu", "spawn", SLUG, "opus"), world.said, started(world)) == (1, [f"`queue add` failed, so {SLUG} is not started"], [])


def test_a_spawn_in_a_permission_mode_its_base_harness_has_no_worker_in_is_refused_before_the_queue() -> None:
    world = spawning(env={"DISPATCH_PERMISSION_MODE": "auto"})
    world.answers |= {"^queue add": 0, "harness_takes_mode": Done(1, "it runs with its permissions skipped\n")}
    assert (world.play("ctl", "spawn", SLUG, "gemini-4-neon"), world.said) == (1, [f"dispatch-lamp-{SLUG} cannot run on gemini-4-neon here: it runs with its permissions skipped"])
    assert not [line for line in world.ran if line.startswith("queue")]
    world.answers["harness_takes_mode"] = 0
    assert world.play("ctl", "spawn", SLUG, "opus") == 0


def test_a_spawn_whose_message_went_while_it_waited_for_a_slot_starts_no_worker() -> None:
    world = spawning()
    world.answers["dispatch-ctl spawn"] = 3
    world.waited = lambda: world.files.pop(PROMPT)
    assert world.play("ctl", "--host", FAR, "spawn", SLUG, "opus") == 1
    assert world.said[-1] == f"no message for {SLUG} here; write one: dispatch prompt {SLUG} < <file>" and len(started(world)) == 1


def test_a_spawn_with_no_message_stays_out_of_the_queue() -> None:
    world = World(answers={"^queue add": 0})
    assert (world.play("ctl", "spawn", SLUG, "opus"), world.said) == (1, [f"no message for {SLUG} here; write one: dispatch prompt {SLUG} < <file>"])


def test_a_spawn_the_queue_makes_leaves_the_waiting_to_the_queue() -> None:
    world = spawning(env={"DISPATCH_QUEUED": "main"})
    world.answers["dispatch-ctl spawn"] = 3
    assert world.play("ctl", "--host", FAR, "spawn", SLUG, "opus") == 3
    assert (world.waits, world.runs) == ([], []), "no run recorded where nothing started"
    world.answers["dispatch-ctl spawn"] = 0
    assert world.play("ctl", "--host", FAR, "spawn", SLUG, "opus") == 0
    assert world.runs == [("main", SLUG, FAR)]


def test_a_spawn_the_queue_makes_is_refused_where_the_checkout_has_another_branch_out() -> None:
    world = spawning(env={"DISPATCH_QUEUED": "lamp-ui"})
    world.files.pop(PROMPT)  # kept by branch, so there is none under the one that is out
    assert world.play("ctl", "--host", FAR, "spawn", SLUG, "opus") == 1
    assert world.said == [f"{LAMP} has main out, and {SLUG} was handed to the queue from lamp-ui; spawn it again from there"]


def test_a_wait_begins_in_the_queue_and_its_deadline_covers_both() -> None:
    world = World()

    def starts() -> Done:
        world.recorded(("main", SLUG, FAR))
        world.now = "2026-10-06T08:10:00+00:00"
        return Done(0)
    world.answers["^queue wait"] = starts
    assert world.play("wait", SLUG, "--stall", "60", "--deadline", "900") == 0
    assert [line.partition("dispatch-ctl ")[2] or line for line in world.ran if " wait " in line] == [
        f"queue wait dispatch-lamp-{SLUG} --deadline 900", f"wait {SLUG} --stall 60 --deadline 300"]


@pytest.mark.parametrize("code, says", [
    (1, []), (5, []), (3, [f"no run of {SLUG} recorded here; spawn it: dispatch ctl spawn {SLUG} <model>"])])
def test_a_wait_for_a_worker_that_did_not_start_ends_as_the_queue_says(code: int, says: list[str]) -> None:
    world = World(answers={"^queue wait": code})
    assert (world.play("wait", SLUG), world.said) == (code if code != 3 else 1, says)


@pytest.mark.parametrize("code, ends", [(0, 0), (3, 0), (255, 0), (1, 1)], ids=["it started", "it left the queue before", "the queue is away", "its start failed"])
def test_a_wait_for_a_recorded_run_begins_in_the_queue_where_its_start_is_under_way(code: int, ends: int) -> None:
    world = on_far(answers={"^queue wait": code})
    world.recorded(("main", SLUG, FAR))
    assert world.play("wait", SLUG) == ends
    assert [line.partition("dispatch-ctl ")[2] or line for line in world.ran if " wait " in line] == [
        f"queue wait dispatch-lamp-{SLUG} --now", *([f"wait {SLUG}"] if ends == 0 else [])]


def test_a_wait_without_the_queues_command_goes_to_the_run() -> None:
    world = on_far(installed=False)
    world.recorded(("main", SLUG, FAR))
    assert world.play("wait", SLUG) == 0 and not [line for line in world.ran if line.startswith("queue ")]


def test_a_probe_names_the_workers_of_this_checkout_that_wait() -> None:
    def waits(name: str, at: Path = LAMP, source: str = ME) -> dict:
        return {"name": name, "source": source, "at": str(at), "why": "xmg19: it is full"}
    world = World(answers={"^queue --json": json.dumps({"waiting": [waits("dispatch-lamp-a"), waits("dispatch-lamp-b", at=LAMP / "docs"),
                                                                   waits("dispatch-lamp-c", at=Path("/w/lamp-2")), waits("dispatch-lamp-d", source=FAR)]})})
    assert world.play("ctl", "probe") == 0
    assert world.printed == ["queue  dispatch-lamp-a waits  (xmg19: it is full)", "queue  dispatch-lamp-b waits  (xmg19: it is full)"]


# ---- a trial on builds -------------------------------------------------------------------------


GIVEN = {
    "the model": (Worked("small", "sonnet", "model", "claude-sonnet-5-6"), "claude-sonnet-5-6 --kind make --effort high"),
    "the effort": (Worked("calm", "low", "effort", "low"), "opus --kind make --effort low"),
    "a skill's text": (Worked("terse", "short", "skills/testing/SKILL.md", "terse/testing.md"), "opus --kind make --effort high"),
    "the default": (Worked("calm", "high", "effort", None), "opus --kind make --effort high"),
}


@pytest.mark.parametrize("worked, args", GIVEN.values(), ids=GIVEN)
def test_what_a_trial_gives_a_worker_stays_with_the_ticket_through_its_resumes(worked: Worked, args: str) -> None:
    """The trial, its file and its text gone meanwhile. The commands are echoed to the dispatcher, so none names the side."""
    world, text = spawning(worked=worked), Path("/mx/trials/terse/testing.md")
    world.files[text] = "Test less."
    for name in ("code", "agent"):
        world.held[FAR, name] = {f"ticket/{SLUG}": "base"}
    asked = (SLUG, "opus", "--effort", "high", "--kind", "make")

    def held() -> None:
        [line] = started(world)
        assert sorted(line.partition(f"{SLUG} ")[2].replace(" --because comments", "").split()) == sorted(args.split())
        [copied] = [one for one in world.ran if one.startswith("scp") and str(ROUND / f"tried-{SLUG}") in one]
        assert json.loads(world.files[ROUND / f"tried-{SLUG}"])["side"] == worked.side
        assert (str(ROUND / f"skill-{SLUG}") in copied) == (worked.trial == "terse")
        assert worked.trial != "terse" or world.files[ROUND / f"skill-{SLUG}"] == "Test less."
        assert f"under the trial {worked.trial}" in world.said[-1] and not any(f"{worked.trial}={worked.side}" in one for one in [*world.ran, *world.said])

    assert world.play("ctl", "--host", FAR, "spawn", *asked) == 0
    held()
    assert (world.tossed[0].ticket, world.tossed[0].picked) == (f"lamp {SLUG}", {"model": "opus", "effort": "high"})
    world.worked = None
    del world.files[text]
    assert world.play("ctl", "resume", *asked, "--because", "comments") == 0
    held()
    assert len(world.tossed) == 1, "a resume tosses nothing"
    assert world.play("ctl", "--host", FAR, "spawn", *asked) == 0
    assert world.files[ROUND / f"tried-{SLUG}"] == "", "one begun anew is under what runs now"


def test_a_wait_says_that_its_ticket_is_under_a_trial() -> None:
    """A start the queue made said so to the queue's log alone."""
    world = on_far()
    world.recorded(("main", SLUG, FAR))
    assert world.play("wait", SLUG) == 0 and world.said == []
    world.files[ROUND / f"tried-{SLUG}"] = json.dumps({"trial": "calm", "side": "low", "changes": "effort", "value": "low"})
    assert world.play("wait", SLUG) == 0
    assert [f"{SLUG} is under the trial calm" in said for said in world.said] == [True]


@pytest.mark.parametrize("host, listed, spawns, tried", [
    (FAR, "personal", "work", True), (FAR, "work", "personal", False), (FAR, None, "personal", True), (FAR, None, "work", False)])
def test_only_a_build_on_the_users_own_account_is_tried_on(host: str, listed: str | None, spawns: str, tried: bool) -> None:
    """The account the host works on, else the spawn's."""
    world = spawning(env={"DISPATCH_ACCOUNT": spawns}, worked=Worked("calm", "low", "effort", "low"))
    world.answers["^hosts targets"] = json.dumps([{"target": FAR, "account": listed}])
    assert world.play("ctl", "--host", host, "spawn", SLUG, "opus") == 0
    assert ("--effort low" in started(world)[0], bool(world.files[ROUND / f"tried-{SLUG}"])) == (tried, tried)
    assert world.tossed[-1].picked["effort"] == "medium"
    world = spawning(installed=False, env={"DISPATCH_ACCOUNT": spawns}, worked=world.worked)
    assert world.play("ctl", "--host", host, "spawn", SLUG, "opus") == 0
    assert ("--effort low" in started(world)[0]) == (spawns == "personal"), "with no machines list, the spawn's"


# ---- resume ----------------------------------------------------------------------------------


def resuming(**given: object) -> World:
    world = on_far(answers={"runs-on": "claude\n"}, files={PROMPT: "Again.\n"}, **given)
    world.recorded(("main", SLUG, FAR))
    return world


@pytest.mark.parametrize("last, listed, prompt", [
    (f"# {SLUG}, as it stands\n", "", "Again.\n"),
    ("# as it stood\n", "- jarvis: beside\n", "Your ticket's context changed since your last round: read `$DISPATCH_CONTEXT` again, whole, before you act on the message under this line.\n\nAgain.\n"),
    (None, "", "Your ticket's context may have changed since your last round: read `$DISPATCH_CONTEXT` again, whole, before you act on the message under this line.\n\nAgain.\n"),
])
def test_a_resumed_worker_is_sent_the_message_alone_unless_its_context_changed(last: str | None, listed: str, prompt: str) -> None:
    world = resuming()
    world.files |= {ROUND / f"listed-{SLUG}": listed} | ({ROUND / f"ticket-{SLUG}.md": last} if last else {})
    assert world.play("ctl", "resume", SLUG, "opus") == 0
    assert world.files[ROUND / f"prompt-{SLUG}.md"] == prompt
    assert world.files[ROUND / f"context-{SLUG}.md"] == f"# {SLUG}, as it stands\n\n## this round's message\n\nAgain.\n" + (f"\n{listed}" if listed else "")
    assert "DISPATCH_HARNESS=claude DISPATCH_DEFAULT_HARNESS=claude" in started(world)[0]


def test_a_worker_spawned_before_there_were_trials_is_resumed_on_no_side() -> None:
    world = resuming()
    world.files.pop(ROUND / f"tried-{SLUG}", None)
    assert world.play("ctl", "resume", SLUG, "opus") == 0
    assert world.files[ROUND / f"tried-{SLUG}"] == "", "the host is sent the file, so it has to be there"


def test_a_resume_whose_options_are_refused_leaves_the_ticket_and_the_host_as_they_were() -> None:
    world = on_far(tickets=[a_ticket(SLUG, "review")], answers={"dispatch-ctl resume-options": Done(1, "dispatch-ctl: a resume says why\n")})
    assert world.play("ctl", "resume", SLUG, "opus", "--because", "first") == 1
    assert world.said == ["a resume says why"] and world.ticket(SLUG)["status"] == "review"
    assert world.ran == [f"bash /mx/skills/dispatch/dispatch-ctl resume-options {SLUG} opus --because first"]


def test_a_resume_fetches_and_imports_the_round_then_claims_a_ticket_in_review_again() -> None:
    world = resuming(tickets=[a_ticket(SLUG, "review")])
    assert world.play("ctl", "resume", SLUG, "opus") == 0
    order = [next(at for at, line in enumerate(world.ran) if part in line) for part in
             (" fetch ", "tracker import", "tracker set", "dispatch-ctl resume ")]
    assert order == sorted(order) and world.ticket(SLUG)["status"] == "claimed"
    assert world.play("ctl", "resume", SLUG, "opus") == 0
    assert not any("tracker set" in line for line in world.ran), "a claimed one is claimed already"


@pytest.mark.parametrize("broken, says", [
    ({"answers": {" fetch ": 1}}, [f"fetching ticket/{SLUG} from {FAR} into {LAMP} failed", f"fetching {SLUG}'s round from {FAR} failed, so it was not resumed"]),
    ({"tracker": {"import": None}}, ["tracker refused import", f"the tracker refused {SLUG}'s report, so it was not resumed; the lines above say why"]),
    ({"tracker": {"set": None}}, ["tracker refused set"]),
])
def test_a_resume_that_cannot_take_the_last_round_in_starts_no_worker(broken: dict, says: list[str]) -> None:
    world = resuming(tickets=[a_ticket(SLUG, "review")])
    world.answers |= broken.get("answers", {})
    world.tracker |= broken.get("tracker", {})
    assert world.play("ctl", "resume", SLUG, "opus") == 1
    assert world.said == says and started(world) == []


def test_a_resume_brings_every_base_to_its_host_before_the_worker_starts() -> None:
    world = resuming()
    listing_backend(world)
    world.held[FAR, "Backend"] = {f"ticket/{SLUG}": "base"}
    assert world.play("ctl", "resume", SLUG, "opus") == 0
    assert pushed(world) == [("agent", "agent-far", "main"), ("lamp", "agent-far", "main"),
                             ("Backend", "agent-far-lamp", "+development:refs/heads/development")]
    assert max(at for at, line in enumerate(world.ran) if " push " in line) < world.ran.index(started(world)[0])


def test_a_resume_that_waited_for_a_slot_brings_the_bases_as_they_stand_when_it_starts() -> None:
    world = resuming()
    backend = listing_backend(world)
    world.held[FAR, "Backend"] = {f"ticket/{SLUG}": "base"}
    codes = iter([3, 0])
    world.answers["dispatch-ctl resume "] = lambda: Done(next(codes))
    world.waited = lambda: backend.tips.update({"refs/remotes/origin/development": backend.commit("a PR merged there", "base")})
    assert world.play("ctl", "resume", SLUG, "opus") == 0
    assert [what for _, _, what in pushed(world)] == ["main", "main", "+development:refs/heads/development",
                                                      "main", "main", "+origin/development:refs/heads/development"]


@pytest.mark.parametrize("refused, says", [
    (f"{LAMP} push", "this branch's tip"), ("Backend push", "the base of a listed repo")])
def test_a_resume_whose_host_does_not_take_a_base_says_so_and_starts_no_worker(refused: str, says: str) -> None:
    world = resuming()
    listing_backend(world)
    world.held[FAR, "Backend"] = {f"ticket/{SLUG}": "base"}
    world.answers[refused] = 1
    assert world.play("ctl", "resume", SLUG, "opus") == 1
    assert world.said[-1] == f"{SLUG} is not resumed: {FAR} did not take {says}, as the lines above say"
    assert started(world) == []


def test_a_cleanup_stages_the_host_pulls_its_log_and_forgets_the_run_once_it_is_gone() -> None:
    world = on_far(answers={"dispatch-ctl cleanup": 1})
    assert world.play("ctl", "cleanup", SLUG) == 1
    assert world.runs == [("main", SLUG, FAR)], "a cleanup that failed is asked for again"
    world.answers = {"model-runs pull": 1}
    assert world.play("ctl", "cleanup", SLUG, "--force") == 0
    assert f"{FAR}$ env bash {SCRATCH}/dispatch-ctl cleanup {SLUG} --force" in world.ran and world.runs == []
    assert world.said == [f"the model-runs log on {FAR} could not be pulled; model-runs pull {FAR} tries again"]
    world.files.clear()
    assert world.play("ctl", "--host", FAR, "cleanup", SLUG) == 0 and world.files == {}, "no record to forget it from"


# ---- wait and push ---------------------------------------------------------------------------


def test_a_wait_tries_a_host_it_lost_for_two_minutes_and_ends_as_the_run_did() -> None:
    world = on_far(answers={"dispatch-ctl wait": NOBODY})
    assert world.play("wait", SLUG, "--stall", "900") == 1
    assert world.waits == [("retry", 15)] * 8
    assert world.said[0] == f"no connection to {FAR} (attempt 1 of 8); retrying in 15s"
    assert world.said[-1] == f"{FAR} unreachable for two minutes; probe it when it is back and arm a new wait"
    codes = iter([255, 2])
    world.answers["dispatch-ctl wait"] = lambda: Done(next(codes))
    assert world.play("wait", SLUG, "--stall", "900") == 2, "the run stalled"
    assert world.ran[-1].endswith(f"dispatch-ctl wait {SLUG} --stall 900") and len(world.waits) == 1


def test_a_wait_over_connections_that_each_held_is_one_wait_with_one_deadline() -> None:
    """Ten connections of an hour, as a laptop that sleeps now and then drops them."""
    world, codes = on_far(), iter([255] * 10 + [5])

    def held() -> Done:
        world.passes(3600)
        return Done(next(codes))

    world.answers["dispatch-ctl wait"] = held
    assert world.play("wait", SLUG, "--deadline", "40000", "--stall", "900") == 5
    assert not [line for line in world.said if "unreachable" in line]
    asked = [line.split("dispatch-ctl wait ")[1] for line in world.ran if "dispatch-ctl wait" in line]
    assert asked[:2] == [f"{SLUG} --deadline 40000 --stall 900", f"{SLUG} --deadline {40000 - 3615} --stall 900"]
    assert asked[-1] == f"{SLUG} --deadline {40000 - 36150} --stall 900"


def pushed(world: World) -> list[tuple[str, str, str]]:
    """Each push: the repo, the remote and what was pushed."""
    return [(Path(words[2]).name, words[-2], words[-1]) for line in world.ran if " push " in line for words in [line.split()]]


def test_a_push_takes_this_branch_and_each_runs_listed_bases_to_every_host_with_a_run() -> None:
    world = World(tickets=[a_ticket(SLUG), a_ticket("here", repos=["Backend"])])
    listing_backend(world)
    world.recorded(("main", "long-retired", FAR), ("main", SLUG, FAR), ("main", "here", ME), ("lamp-ui", SLUG, "agent@near"))
    assert (world.play("push"), world.said) == (0, [])
    assert pushed(world) == [("agent", "agent-far", "main"), ("lamp", "agent-far", "main"),
                             ("Backend", "agent-far-lamp", "+development:refs/heads/development")], "this machine cuts from the checkouts here"


@pytest.mark.parametrize("broken, says", [
    ({"answers": {"lamp push .*agent-near": 1}}, "pushing main of the code repo to agent@near failed: the lines above say why"),
    ({"tickets": [a_ticket("broken", repos=["attic"]), a_ticket(SLUG)]}, "broken's repos: names attic, which `tracker repos` does not list"),
    ({"tickets": [a_ticket("broken"), a_ticket(SLUG)], "tracker": {"data broken": None}}, "tracker refused data"),
])
def test_a_push_that_fails_for_one_host_or_ticket_stops_none_of_the_rest(broken: dict, says: str) -> None:
    world = World(**broken)
    listing_backend(world)
    world.recorded(("main", "broken", "agent@near"), ("main", SLUG, FAR))
    assert (world.play("push"), world.said) == (1, [says])
    assert ("lamp", "agent-far", "main") in pushed(world) and ("Backend", "agent-far-lamp", "+development:refs/heads/development") in pushed(world)


def test_a_push_passes_over_a_host_that_does_not_answer_and_names_it() -> None:
    world = World(tickets=[a_ticket("away"), a_ticket(SLUG)], answers={"^agent@off": Done(255, "ssh: connect to host off port 22: Connection timed out\n")})
    world.recorded(("main", "away", "agent@off"), ("main", SLUG, FAR))
    assert (world.play("push"), world.said) == (
        1, ["agent@off did not answer, so nothing was pushed there: ssh: connect to host off port 22: Connection timed out"])
    assert pushed(world) == [("agent", "agent-far", "main"), ("lamp", "agent-far", "main")]
    words = next(one.command for one in world.given if one.command[0] == "ssh")
    first = {key: int(value) for key, _, value in reversed([word.partition("=") for word in words]) if value.isdecimal()}  # ssh takes an option's first value
    assert first["ConnectTimeout"] <= 10 and first["ServerAliveInterval"] * (first["ServerAliveCountMax"] + 1) <= 10


def test_a_push_to_a_host_whose_runs_cannot_be_read_says_so_and_still_takes_this_branch_there() -> None:
    world = on_far(answers={"dispatch-ctl probe": Done(127, "bash: dispatch-ctl: No such file or directory\n")})
    assert (world.play("push"), world.said) == (
        1, [f"the runs on {FAR} could not be read, so no ticket branch moved here goes there: bash: dispatch-ctl: No such file or directory"])
    assert pushed(world) == [("agent", "agent-far", "main"), ("lamp", "agent-far", "main")]


@pytest.mark.parametrize("state, last_had, goes", [
    ("exited", "base", True),
    ("gone", "base", True),
    ("exited", "code-tip", False),  # nothing moved here, and the run's new commits wait for a fetch
    ("running", "base", False),
])
def test_a_push_takes_a_ticket_branch_moved_here_to_its_ended_run_alone(state: str, last_had: str, goes: bool) -> None:
    world = on_far(answers={"dispatch-ctl probe": f"dispatch-lamp-{SLUG} {state}  run=1\n"})
    listing_backend(world)
    built(world, "code", "Backend")
    for name, remote in (("code", "agent-far"), ("Backend", "agent-far-lamp")):
        world.repos[name].tips[f"refs/remotes/{remote}/ticket/{SLUG}"] = last_had.replace("code", name)
    assert world.play("push") == 0
    moved = f"ticket/{SLUG}:{BRANCH}"
    assert [one for one in pushed(world) if one[2] == moved] == ([("lamp", "agent-far", moved), ("Backend", "agent-far-lamp", moved)] if goes else [])


def test_a_ticket_branch_its_ended_run_refuses_is_named_with_the_command_that_takes_it_there() -> None:
    world = on_far(answers={"dispatch-ctl probe": f"dispatch-lamp-{SLUG} exited  run=1\n", "push .*ticket/": Done(
        1, f" ! [remote rejected] ticket/{SLUG} -> ticket/{SLUG} (Working directory has unstaged changes)\n")})
    built(world, "code")
    assert world.play("push") == 1
    assert world.said[0] == f"pushing ticket/{SLUG} of the code repo to {FAR} failed: Working directory has unstaged changes"
    assert f"`dispatch fetch {SLUG}`" in world.said[1] and f"`dispatch ctl resume {SLUG} <model> --because unblocked`" in world.said[1]


# ---- fetch -----------------------------------------------------------------------------------


def test_a_fetch_moves_each_branch_here_to_the_hosts_tip() -> None:
    world = on_far()
    assert world.play("fetch", SLUG) == 0
    assert [world.repos[name].tips[BRANCH] for name in ("code", "agent")] == ["code-round", "agent-round"]
    assert world.ran[-1] == f"bash /mx/skills/model-runs/model-runs pull {FAR}"


def test_a_branch_ahead_of_the_hosts_stays_and_is_said() -> None:
    world = on_far()
    world.repos["code"].tips[BRANCH] = world.repos["code"].commit("mine", "code-round", id="mine")
    assert world.play("fetch", SLUG) == 0
    assert world.repos["code"].tips[BRANCH] == "mine" and world.repos["agent"].tips[BRANCH] == "agent-round"
    assert world.said == [f"ticket/{SLUG} in {LAMP} is ahead of {FAR}'s, which lacks what was committed here, so it stays; `dispatch push` takes it there once the run has ended"]


def before_and_after(world: World) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """Every ref here before a fetch that fails, and after it."""
    before = [dict(repo.tips) for repo in world.repos.values()]
    assert world.play("fetch", SLUG) == 1
    return before, [repo.tips for repo in world.repos.values()]


def test_a_fetch_that_would_drop_a_commit_made_here_names_it_and_puts_every_ref_back() -> None:
    world = on_far()
    code, agent = world.repos["code"], world.repos["agent"]
    code.tips[BRANCH] = code.commit("made here", "base", id="made-here")
    code.tips[MARK] = "base"
    before, after = before_and_after(world)
    assert after == before and MARK not in agent.tips
    assert world.said[0].startswith(f"ticket/{SLUG} on {FAR} lacks commits made here since its last fetch, so no branch moved:\n"
                                    f"  in {LAMP}, whose branch on {FAR} is at code-ro:\n    made-he made here\nkeep them by ")


@pytest.mark.parametrize("broken, says", [
    (f"{AGENT} fetch", f"fetching ticket/{SLUG} from {FAR} into {AGENT} failed"),
    (f"{AGENT} branch -q -f ticket/{SLUG} agent-round", f"moving ticket/{SLUG} in {AGENT} to agent-round failed, so every branch and ref is back where it was"),
])
@pytest.mark.parametrize("had", [None, "base"])
def test_a_fetch_that_fails_partway_puts_every_ref_back(broken: str, says: str, had: str | None) -> None:
    world = on_far(answers={broken: 1})
    if had:
        world.repos["code"].tips |= {BRANCH: had, MARK: had}
    before, after = before_and_after(world)
    assert after == before and world.said == [says]


def test_a_fetch_onto_a_branch_out_in_a_worktree_here_moves_nothing() -> None:
    world = on_far(out_in_a_worktree={("agent", f"ticket/{SLUG}")})
    before, after = before_and_after(world)
    assert after == before
    assert world.said == [f"ticket/{SLUG} is out in a worktree of {AGENT} here, so no branch was fetched; `git worktree list` there names it"]


def test_a_listed_repo_the_host_still_holds_is_fetched_too_and_one_the_list_lacks_stops_the_fetch() -> None:
    world = on_far(answers={"cat .*/repos-": "jarvis\t/x\nBackend\t/y\n"})
    listing_backend(world)
    jarvis = world.lists("jarvis", a_repo())
    for name in ("Backend", "jarvis"):
        world.repos[name].commit("the round", "base", id=f"{name}-round")
        world.held[FAR, name] = {f"ticket/{SLUG}": f"{name}-round"}
    assert world.play("fetch", SLUG) == 0
    assert jarvis.tips[BRANCH] == "jarvis-round" and world.repos["Backend"].tips[BRANCH] == "Backend-round"
    assert world.said == [f"{SLUG}'s repos: no longer names jarvis, whose ticket/{SLUG} {FAR} still holds, so it is fetched too"]
    world.answers["cat .*/repos-"] = "attic\t/z\n"
    assert world.play("fetch", SLUG) == 1
    assert world.said == [f"{FAR} holds ticket/{SLUG} of attic for {SLUG}, which `tracker repos` does not list"]


def test_a_fetch_of_a_run_on_this_machine_finds_its_branches_here_or_names_the_repo_without_one() -> None:
    world = World()
    world.recorded(("main", SLUG, ME))
    built(world, "code")
    assert world.play("fetch", SLUG) == 1
    assert world.said == [f"no branch ticket/{SLUG} in {AGENT}"]
    built(world, "agent")
    assert world.play("fetch", SLUG) == 0
    assert world.printed == [f"{ME}: ticket/{SLUG} is already here, in every repo"]
    assert not any("model-runs" in line for line in world.ran), "its log is this machine's own"


# ---- review and accept -----------------------------------------------------------------------


def merges(world: World) -> list[str]:
    return [line for line in world.ran if "mq.py merge" in line]


def test_a_round_is_landed_then_rendered_with_its_notes_and_its_board_drawn() -> None:
    world = World([a_ticket(SLUG, "review", assumptions=[{"id": "A1", "path": "lamp.txt", "line": 1, "text": "2700K"}])])
    built(world, "code", "agent")
    world.tracker["land"] = landed(world, "code@base..code-tip", "agent@base..agent-tip")
    assert world.play("review", SLUG) == 0
    page = AGENT / "diffviews" / SLUG
    assert f"tracker land {SLUG}" in world.ran
    assert f"diffview {LAMP}@base..code-tip --notes {page}.notes.json -o {page}.html" in world.ran
    assert f"diffview --serve {AGENT}/diffviews" in world.ran
    assert json.loads(world.files[Path(f"{page}.notes.json")])["notes"] == [{"source": str(LAMP), "id": "A1", "path": "lamp.txt", "text": "2700K", "line": 1}]
    assert world.boards == 1 and BRANCH in world.repos["code"].tips and "tracker retire" not in world.ran


def test_a_merged_round_the_tracker_refuses_done_fails_the_review_and_renders_nothing() -> None:
    world = World(tracker={"land": None})
    assert world.play("review", SLUG) == 1
    assert world.said == ["tracker refused land"] and world.boards == 0


def test_a_round_that_built_nothing_is_no_landing() -> None:
    world = World()
    world.tracker["land"] = landed(world)
    assert world.play("review", SLUG) == 0
    assert world.boards == 0 and not any("diffview" in line for line in world.ran)


def test_a_round_with_no_code_gets_no_review_page() -> None:
    world = World()
    world.tracker["land"] = landed(world, "agent@base..agent-tip")
    assert world.play("review", SLUG) == 0
    assert world.said == [f"no round of {SLUG} carries code, so it gets no review page; its artefacts are on the board"]
    assert world.boards == 1 and not any("diffview" in line for line in world.ran)


@pytest.mark.parametrize("shows, code", [("", 1), (Done(1), 1), (f"{LAMP}@base..code-tip\n", 0)])
def test_a_page_showing_sources_review_does_not_render_is_left_as_it_is_and_said(shows: str | Done, code: int) -> None:
    page = AGENT / "diffviews" / f"{SLUG}.html"
    world = World(files={page: "by hand"}, answers={"diffview --sources-of": shows})
    built(world, "code")
    world.tracker["land"] = landed(world, "code@base..code-tip")
    assert world.play("review", SLUG) == code
    assert any(" -o " in line for line in world.ran) == (code == 0)
    if code:
        assert world.said == [f"{page} shows sources `dispatch review {SLUG}` does not render, so it leaves that page as it is; move it aside and run `dispatch review {SLUG}` again for its page"]


def test_a_review_reads_the_list_for_a_range_in_a_listed_repo_the_ticket_does_not_name() -> None:
    world = World([a_ticket(SLUG, diff=["Backend@base..tip"])])
    world.lists("Backend", a_repo("development"), str(LAMP / "Backend"), "development")
    world.tracker["land"] = landed(world, "Backend@base..tip")
    assert world.play("review", SLUG) == 0
    assert any(line.startswith(f"diffview {LAMP}/Backend@base..tip ") for line in world.ran)
    world.listed = ""
    assert world.play("review", SLUG) == 1
    assert world.said == [f"{SLUG}'s range Backend@base..tip names no repo `tracker repos` lists"]


def test_a_review_of_a_ticket_naming_a_repo_the_list_lacks_lands_nothing() -> None:
    world = World([a_ticket(SLUG, repos=["attic"])])
    assert world.play("review", SLUG) == 1
    assert world.said == [f"{SLUG}'s repos: names attic, which `tracker repos` does not list"]
    assert not any("tracker land" in line for line in world.ran)


def accepting(world: World, *names: str) -> World:
    """<world>'s ticket in review, built in <names>, whose merges land and whose accept writes `done`."""
    world.ticket(SLUG)["status"] = "review"
    built(world, *names)
    for name in names:
        # mq's part: the merge commit on the trunk.
        world.answers[rf"mq.py merge .* --into {world.repos[name].head}\b"] = lambda repo=world.repos[name]: (merge(repo), Done(0))[1]
    world.tracker["accept"] = landed(world, *(f"{name}@base..{name}-tip" for name in names), merged=True, status="done")
    return world


def test_an_accept_merges_each_repo_with_its_own_check_then_lands_and_retires_the_ticket() -> None:
    world = World()
    backend = listing_backend(world)
    accepting(world, "code", "Backend")
    assert world.play("accept", SLUG, "--verify", "make lamp") == 0
    assert merges(world) == [f"/mx/skills/mq/mq.py merge ticket/{SLUG} --into main --check make lamp",
                             f"/mx/skills/mq/mq.py merge ticket/{SLUG} --into development --check make backend"]
    asked = [one for one in world.given if "merge" in one.command]
    assert [(one.cwd, one.input) for one in asked] == [(LAMP, f"Warm preset\n\nTicket: {SLUG}\n"), (LAMP / "Backend", f"Warm preset\n\nTicket: {SLUG}\n")]
    order = [next(at for at, line in enumerate(world.ran) if part in line) for part in
             ("mq.py", "tracker accept", " -o ", "tracker retire", "branch -q -D")]
    assert order == sorted(order), "the page is rendered before the branches go"
    assert BRANCH not in world.repos["code"].tips and BRANCH not in backend.tips


def test_an_accept_sets_a_listed_repo_up_with_the_setup_the_list_names_for_it() -> None:
    world = World([a_ticket(SLUG, repos=["dotfiles"])])
    world.lists("dotfiles", a_repo(), setup="just install")
    accepting(world, "dotfiles")
    assert world.play("accept", SLUG) == 0
    assert merges(world) == [f"/mx/skills/mq/mq.py merge ticket/{SLUG} --into main --setup just install"]


def test_a_childs_review_with_merge_lands_a_listed_repo_on_its_parents_branch_there() -> None:
    world = World([a_ticket("lamp-ui"), a_ticket(SLUG, "review", "lamp-ui")])
    backend = listing_backend(world)
    backend.tips["refs/heads/lamp-ui"] = backend.commit("ui", "base", id="ui")
    backend.tips[BRANCH] = backend.commit("warm", "ui", id="Backend-tip")
    world.tracker["land"] = landed(world, "Backend@ui..Backend-tip")
    world.play("review", SLUG, "--merge")
    assert merges(world) == [f"/mx/skills/mq/mq.py merge ticket/{SLUG} --into lamp-ui --check make backend"]


def test_a_review_with_merge_takes_the_check_given_and_mqs_own_where_none_is() -> None:
    world = accepting(World(), "code")
    world.tracker["land"] = landed(world, "code@base..code-tip", merged=True)
    assert world.play("review", SLUG, "--merge") == 0
    assert merges(world) == [f"/mx/skills/mq/mq.py merge ticket/{SLUG} --into main"]
    assert f"tracker land {SLUG} --merge" in world.ran
    assert BRANCH in world.repos["code"].tips, "a child in review waits for its parent's ruling"
    world = accepting(World(), "code")
    world.tracker["land"] = landed(world, "code@base..code-tip", merged=True)
    assert world.play("review", SLUG, "--merge", "--verify", "true") == 0
    assert merges(world)[0].endswith("--check true")


@pytest.mark.parametrize("code, says", [
    (3, f"ticket/{SLUG} does not merge cleanly into development in Backend, so it is merged in code alone, where `git revert -m 1` undoes it: `dispatch push`, then resume the worker with \"the branch moved: rebase onto it, resolve, re-verify, report again\""),
    (4, f"the check went red on ticket/{SLUG} merged into development in Backend, so it is merged in code alone, where `git revert -m 1` undoes it: fix it on the ticket's branch, by a resume of its worker"),
    (1, f"mq refused ticket/{SLUG} into development in Backend, so it is merged in code alone, where `git revert -m 1` undoes it"),
])
def test_an_accept_refused_in_a_listed_repo_names_the_repo_already_merged_and_a_second_run_takes_up_there(code: int, says: str) -> None:
    world = World()
    listing_backend(world)
    accepting(world, "code", "Backend")
    merging = world.answers.pop(r"mq.py merge .* --into development\b")
    world.answers["--into development"] = code
    assert world.play("accept", SLUG) == 1
    assert world.said == [says] and "tracker accept" not in " ".join(world.ran)
    world.answers["--into development"] = merging
    assert world.play("accept", SLUG) == 0
    assert len(merges(world)) == 1 and "--into development" in merges(world)[0]


def test_an_accept_refused_at_the_first_repo_says_nothing_is_merged() -> None:
    world = accepting(World(), "code")
    world.answers["mq.py merge"] = world.answers[r"mq.py merge .* --into main\b"] = 4
    assert world.play("accept", SLUG) == 1
    assert world.said[0].startswith(f"the check went red on ticket/{SLUG} merged into main in code, so nothing is merged: ")


def test_a_childs_review_with_merge_before_its_review_merges_nothing() -> None:
    world = accepting(World(), "code")
    world.ticket(SLUG)["status"] = "claimed"
    assert world.play("review", SLUG, "--merge") == 1
    assert world.said == [f"{SLUG} is claimed, not in review, so nothing is merged"] and merges(world) == []


def test_an_accept_that_leaves_the_checkout_behind_stops_there() -> None:
    world = accepting(World(), "code")
    repo = world.repos["code"]

    def left_behind() -> Done:
        merge(repo)
        repo.head = "base"  # detached
        return Done(0)

    world.answers["mq.py merge"] = world.answers[r"mq.py merge .* --into main\b"] = left_behind
    assert world.play("accept", SLUG) == 1
    assert world.said == [f"ticket/{SLUG} is merged into main in code, whose checkout could not follow, as mq says above: catch it up, then run this again"]
    assert "tracker accept" not in " ".join(world.ran)


def test_a_done_whose_retire_the_tracker_refuses_stands_and_is_said() -> None:
    world = accepting(World(tracker={"retire": None}), "code")
    assert world.play("accept", SLUG) == 0
    assert world.said == ["tracker refused retire", "the done is committed, and `tracker retire` refused; run it again once that is fixed"]
    assert BRANCH not in world.repos["code"].tips and world.boards == 1


# What each shape of merge on GitHub lands as is test_landing.py's.


def pulled(diffs: dict[str, list[str]], drops: list[tuple[str, str]], failed: bool = False, **tracker: None) -> World:
    """warm-preset's branch in Backend unmerged, its pull request read as <diffs>, <drops> and <failed>."""
    world = World([a_ticket(SLUG, "review", gh=["helferline/Backend#7"])], landings=[landing.Landed(diffs, drops, failed)], tracker=dict(tracker))
    listing_backend(world)
    built(world, "Backend")
    world.tracker["land"] = landed(world, "Backend@base..squash")
    return world


def test_a_squashed_pull_requests_range_is_recorded_before_the_landing_and_its_branch_goes() -> None:
    world = pulled({SLUG: ["Backend@base..squash"]}, [("Backend", f"ticket/{SLUG}")])
    assert world.play("review", SLUG) == 0
    assert [line for line in world.ran if line.startswith("tracker")] == [
        f"tracker land {SLUG} --dry-run", f"tracker set {SLUG} diff=[Backend@base..squash] --message {SLUG}: the ranges that landed on GitHub", f"tracker land {SLUG}"]
    assert BRANCH not in world.repos["Backend"].tips


def test_a_pull_request_that_could_not_be_read_fails_the_review_after_its_page() -> None:
    world = pulled({}, [], failed=True)
    assert world.play("review", SLUG) == 1
    assert world.boards == 1 and BRANCH in world.repos["Backend"].tips


def test_ranges_from_github_the_tracker_refuses_land_nothing() -> None:
    world = pulled({SLUG: ["Backend@base..squash"]}, [("Backend", f"ticket/{SLUG}")], set=None)
    assert world.play("review", SLUG) == 1
    assert world.said == ["tracker refused set"] and BRANCH in world.repos["Backend"].tips
    assert world.ran[-1].startswith("tracker set")


def test_an_unmerged_listed_branch_with_no_pull_request_asks_github_nothing() -> None:
    world = pulled({}, [])
    world.ticket(SLUG)["gh"] = []
    assert world.play("review", SLUG) == 0
    assert len(world.landings) == 1, "still to be asked for"


# ---- a parent's accept, and retiring --------------------------------------------------------------


def tree(*children: str, **given: object) -> World:
    """lamp-ui in review over <children>, each with a run on agent@far under lamp-ui's branch, its work
    merged into this one."""
    world = World([a_ticket("lamp-ui", "review"), *(a_ticket(one, "review", "lamp-ui") for one in children)], **given)
    world.recorded(*(("lamp-ui", one, FAR) for one in children))
    for name in ("code", "agent"):
        repo = world.repos[name]
        repo.tips["refs/heads/lamp-ui"] = "base"
        for one in children:
            repo.tips[f"refs/heads/ticket/{one}"] = repo.commit(one, "base", id=f"{name}-{one}")
            merge(repo, f"refs/heads/ticket/{one}")
    world.tracker["accept"] = json.dumps({"tickets": [{**one, "status": "done"} for one in world.tickets]})
    return world


def test_a_parents_accept_retires_each_childs_run_and_one_that_fails_stops_no_other() -> None:
    world = tree("warm-preset", "dim-preset", answers={"cleanup warm-preset": 1})
    assert world.play("accept", "lamp-ui") == 1
    assert world.said == ["warm-preset is done, and its cleanup on agent@far failed; `dispatch ctl cleanup warm-preset` from lamp-ui tries again"]
    assert f"{FAR}$ bash .local/state/dispatch/lamp-lamp-ui/dispatch-ctl cleanup dim-preset" in world.ran
    assert world.runs == [("lamp-ui", "warm-preset", FAR)] and world.boards == 1
    assert [ref for ref in world.repos["code"].tips if "ticket" in ref] == ["refs/heads/ticket/warm-preset"]
    world.answers = {}
    assert world.play("accept", "lamp-ui") == 0 and world.runs == []


def test_a_childs_repo_that_cannot_be_read_stops_no_other_childs_retiring() -> None:
    """warm-preset's host holds a listed repo no ticket names, and the list does not read."""
    world = tree("warm-preset", "dim-preset", answers={"cat .*/repos-warm-preset": "jarvis\t/x\n"}, tracker={"repos": None})
    assert world.play("accept", "lamp-ui") == 1
    assert world.said == ["tracker refused repos"] and world.runs == [("lamp-ui", "warm-preset", FAR)]


def test_a_parents_accept_the_tracker_refuses_retires_nothing() -> None:
    world = tree("warm-preset")
    world.tracker["accept"] = None
    assert world.play("accept", "lamp-ui") == 1
    assert world.said == ["tracker refused accept"] and len(world.runs) == 1 and world.boards == 0


def test_a_parents_accept_retires_a_childs_run_that_holds_a_repo_the_tree_no_longer_names() -> None:
    """Merged into lamp-ui's branch there and no further, which is the branch a child's work merges into."""
    world = tree("warm-preset", answers={"cat .*/repos-warm-preset": "jarvis\t/x\n"})
    jarvis = world.lists("jarvis", a_repo())
    jarvis.tips |= {"refs/heads/lamp-ui": jarvis.commit("ui", "base")}
    jarvis.tips[BRANCH] = jarvis.tips["refs/heads/lamp-ui"]
    assert world.play("accept", "lamp-ui") == 0
    assert world.runs == [] and BRANCH not in jarvis.tips


def test_a_parents_accept_reads_its_own_pull_request_in_a_listed_repo_first() -> None:
    world = tree("warm-preset", landings=[landing.Landed({"warm-preset": ["Backend@base..squash"]}, [("Backend", "lamp-ui"), ("Backend", f"ticket/{SLUG}")])])
    backend = listing_backend(world)
    world.ticket("lamp-ui")["gh"] = ["helferline/Backend#9"]
    backend.tips |= {"refs/heads/lamp-ui": backend.commit("ui", "base", id="ui"), BRANCH: "ui"}
    assert world.play("accept", "lamp-ui") == 0
    assert world.ran.index("tracker accept lamp-ui") > next(at for at, line in enumerate(world.ran) if "tracker set warm-preset diff=" in line)
    assert set(backend.tips) == {"refs/heads/development"}


def test_a_parents_pull_request_that_could_not_be_read_fails_its_accept() -> None:
    world = tree("warm-preset", landings=[landing.Landed({}, [], True)])
    backend = listing_backend(world)
    world.ticket("lamp-ui")["gh"] = ["helferline/Backend#9"]
    backend.tips["refs/heads/lamp-ui"] = backend.commit("ui", "base")
    assert world.play("accept", "lamp-ui") == 1
    assert "tracker accept lamp-ui" in world.ran and "refs/heads/lamp-ui" in backend.tips


def test_a_parents_accept_deletes_its_childs_branch_in_a_listed_repo_once_merged_there() -> None:
    world = tree("warm-preset")
    backend = listing_backend(world)
    backend.tips["refs/heads/lamp-ui"] = backend.tips[BRANCH] = backend.commit("ui", "base")
    merge(backend, "refs/heads/lamp-ui")
    assert world.play("accept", "lamp-ui") == 0
    assert set(backend.tips) == {"refs/heads/development", "refs/heads/lamp-ui"}


def done(*merged: str, unmerged: tuple[str, ...] = (), **given: object) -> World:
    """warm-preset, whose round the next review finds merged and `done`, with its run on agent@far."""
    world = World(**given)
    world.recorded(("main", SLUG, FAR))
    built(world, *merged, merged=True)
    built(world, *unmerged)
    world.tracker["land"] = landed(world, "code@base..code-tip", merged=True, status="done")
    return world


@pytest.mark.parametrize("name", ["code", "agent"])
def test_a_done_ticket_whose_branch_is_merged_into_no_branch_here_keeps_it_and_says_so(name: str) -> None:
    world = done(*({"code", "agent"} - {name}), unmerged=(name,))
    assert world.play("review", SLUG) == 1
    assert world.said == [f"ticket/{SLUG} in the {name} repo is merged into neither main nor the branch out here, so it stays"]
    assert BRANCH in world.repos[name].tips


def test_a_done_ticket_with_a_round_still_unmerged_is_not_retired() -> None:
    world = done("agent", unmerged=("code",))
    world.tracker["land"] = landed(world, "code@base..code-tip", merged=False, status="done")
    assert (world.play("review", SLUG), world.said) == (0, []) and len(world.runs) == 1


def test_a_branch_git_does_not_delete_fails_the_retiring_and_one_already_gone_is_passed_over() -> None:
    world = done("agent", answers={"branch -q -D": 1})
    assert world.play("review", SLUG) == 1
    world = done("agent")
    assert world.play("review", SLUG) == 0 and BRANCH not in world.repos["agent"].tips


def test_a_branch_in_a_listed_repo_not_merged_at_the_done_stays_and_says_so() -> None:
    world = done("code", "agent")
    backend = listing_backend(world)
    secrets = world.lists("secrets", a_repo())
    secrets.tips["refs/remotes/origin/main"] = "base"
    built(world, "Backend", merged=True)
    built(world, "secrets")
    assert world.play("review", SLUG) == 1
    assert world.said == [f"ticket/{SLUG} in secrets is not merged into main or origin/main, so it stays"]
    assert BRANCH in secrets.tips and BRANCH not in backend.tips and BRANCH not in world.repos["code"].tips


@pytest.mark.parametrize("held, says", [
    ("nowhere", f"{SLUG} is done, and ticket/{SLUG} in jarvis, which {FAR} holds, is not here, so its run stays; `dispatch fetch {SLUG}` brings it"),
    ("unmerged", f"{SLUG} is done, and ticket/{SLUG} in jarvis is not merged into main, so its run on {FAR} stays; `dispatch ctl cleanup {SLUG}` retires it once that work is merged or let go"),
])
def test_a_run_holding_the_only_other_copy_of_a_listed_branch_stays_and_says_why(held: str, says: str) -> None:
    world = done("code", "agent", answers={"cat .*/repos-": "jarvis\t/x\n"})
    world.lists("jarvis", a_repo())
    if held == "unmerged":
        built(world, "jarvis")
    assert world.play("review", SLUG) == 1
    assert world.said == [says] and len(world.runs) == 1 and not any("cleanup" in line for line in world.ran)


def test_a_run_whose_host_cannot_say_which_listed_branches_it_holds_stays_and_says_what_tries_again() -> None:
    world = done("code", "agent", answers={"cat .*/repos-": NOBODY})
    assert world.play("review", SLUG) == 1
    assert world.said == [f"the listed repos {FAR} holds ticket/{SLUG} of could not be read there; run this again once it answers",
                          f"{SLUG} is done, and its cleanup on {FAR} failed; `dispatch ctl cleanup {SLUG}` from main tries again"]
    assert len(world.runs) == 1 and BRANCH in world.repos["code"].tips


def test_a_run_holding_a_listed_branch_the_ticket_names_is_retired_whatever_became_of_it() -> None:
    """Its round has landed, a squash that left the branch deleted here among the ways."""
    world = done("code", "agent", answers={"cat .*/repos-": "Backend\t/x\n"})
    listing_backend(world)
    assert world.play("review", SLUG) == 0 and world.runs == []


def test_a_run_here_whose_listed_branch_was_deleted_since_is_cleaned_up_all_the_same() -> None:
    world = done("code", "agent", answers={"cat .*/repos-": "jarvis\t/x\n"})
    world.recorded(("main", SLUG, ME))
    world.lists("jarvis", a_repo())
    assert world.play("review", SLUG) == 0 and world.runs == []


# ---- the probe, and the sweep before it --------------------------------------------------------------


def test_a_probe_prints_each_hosts_runs_and_the_gone_and_goes_on_past_a_host_that_fails() -> None:
    world = World([a_ticket(one) for one in (SLUG, "dim-preset", "cold-preset")],
                  answers={rf"^{FAR}\$ .*probe": f"dispatch-lamp-{SLUG} running  12s\n", r"^agent@off\$": Done(255, "ssh: no route\n")})
    world.recorded(("main", "cold-preset", "agent@off"), ("main", SLUG, FAR), ("main", "dim-preset", FAR))
    assert world.play("ctl", "probe") == 1
    assert world.printed == [f"{FAR}  dispatch-lamp-{SLUG} running  12s",
                             f"{FAR}  dispatch-lamp-dim-preset gone  ({FAR} holds no trace of the run: its home was emptied or lost)"]
    assert world.said == ["agent@off  unreachable, or dispatch-ctl failed there: ssh: no route"]


@pytest.mark.parametrize("gap, code, line", [
    (3, 0, f"{FAR}  dispatch-lamp-{SLUG} locked  (its /home is locked: `hosts unlock far` opens it, and nothing is spawned or resumed there till then)"),
    (4, 0, f"{FAR}  dispatch-lamp-{SLUG} gone  ({FAR} holds no trace of the run: its home was emptied or lost)"),
    (0, 1, None),
])
def test_a_host_that_answers_and_gives_no_probe_is_told_apart_by_why(gap: int, code: int, line: str | None) -> None:
    world = on_far(answers={"dispatch-ctl probe": Done(1, "no manifest\n"), r"sh -c": gap})
    assert world.play("ctl", "probe") == code
    assert world.printed == ([line] if line else [])
    assert world.said == ([] if line else [f"{FAR}  unreachable, or dispatch-ctl failed there: no manifest"])


def test_a_probe_with_no_run_recorded_says_so() -> None:
    world = World()
    assert world.play("ctl", "probe") == 1
    assert world.said == ["no run recorded for main; nothing has been spawned from here"]
    assert world.play("ctl", "--host", FAR, "probe") == 0, "a host named is asked alone"
    assert world.ran[-1] == f"{FAR}$ env bash {SCRATCH}/dispatch-ctl probe"


def swept(world: World, *merged: str) -> World:
    """<world>, warm-preset `done` with its run on agent@far, whose branches there merged here in <merged>."""
    world.recorded(("main", SLUG, FAR))
    world.ticket(SLUG)["status"] = "done"
    built(world, "code", "agent")
    for name in ("code", "agent"):
        world.held[FAR, name] = {f"ticket/{SLUG}": f"{name}-tip"}
        if name in merged:
            merge(world.repos[name])
    return world


def test_a_probe_first_retires_the_runs_of_tickets_done_or_gone_whose_work_merged() -> None:
    """From any branch, with one probe per scratch dir, and says it all on stderr."""
    world = swept(World([a_ticket(SLUG), a_ticket("dim-preset"), a_ticket("cold-preset", "done")]), "code", "agent")
    world.recorded(("main", SLUG, FAR), ("main", "long-gone", FAR), ("lamp-ui", "cold-preset", FAR), ("main", "dim-preset", FAR))
    assert world.play("ctl", "probe") == 0
    assert world.runs == [("main", "dim-preset", FAR)]
    assert [line for line in world.ran if line.endswith("dispatch-ctl probe")] == [
        f"{FAR}$ bash {SCRATCH}/dispatch-ctl probe", f"{FAR}$ bash .local/state/dispatch/lamp-lamp-ui/dispatch-ctl probe",
        f"{FAR}$ bash {SCRATCH}/dispatch-ctl probe"], "the sweep's two, then the probe asked for"
    assert not world.on_stdout
    assert BRANCH not in world.repos["code"].tips


@pytest.mark.parametrize("change, why", [
    ({"answers": {"dispatch-ctl probe": f"dispatch-lamp-{SLUG} running  12s\n"}}, "its worker is still running"),
    ({"answers": {"ls-remote": 128}}, f"ticket/{SLUG} in code could not be read on {FAR}"),
    ({"held": {(FAR, "code"): {f"ticket/{SLUG}": "f" * 40}}},
     f"ticket/{SLUG} in code holds commits this machine lacks; fetch them, or let them go with `dispatch ctl cleanup {SLUG}` from main"),
    ({"answers": {"cat .*/repos-": "attic\t/x\n"}}, f"{FAR} holds its branch in attic, which `tracker repos` does not list"),
    ({}, f"ticket/{SLUG} in agent has not merged into main here; `dispatch ctl cleanup {SLUG}` from main retires it once that work is merged or let go"),
])
def test_a_run_whose_work_is_not_all_here_and_merged_stays_and_says_why(change: dict, why: str) -> None:
    world = swept(World(answers=change.get("answers", {})), "code", *(["agent"] if change else []))
    world.held |= change.get("held", {})
    world.play("ctl", "probe")
    assert world.said == [f"{SLUG} is done, and its run on {FAR} stays: {why}"]
    assert len(world.runs) == 1 and BRANCH in world.repos["code"].tips


@pytest.mark.parametrize("failing, says", [
    ("dispatch-ctl probe", f"the probe of main's runs on {FAR} failed, so those of tickets done or out of the tracker stay"),
    ("cat .*/repos-", f"the listed repos {FAR} holds ticket/{SLUG} of could not be read there; run this again once it answers")])
def test_a_run_its_host_cannot_be_asked_about_stays(failing: str, says: str) -> None:
    world = swept(World(answers={failing: 1}), "code", "agent")
    world.play("ctl", "probe")
    assert world.said[0] == says and len(world.runs) == 1


def test_a_run_here_is_swept_by_the_branches_here() -> None:
    world = swept(World(), "code")
    world.recorded(("main", SLUG, ME))
    world.play("ctl", "probe")
    assert f"ticket/{SLUG} in agent has not merged into main here" in world.said[0]
    merge(world.repos["agent"])
    world.play("ctl", "probe")
    assert world.runs == []


def test_a_sweep_asks_a_host_it_lost_nothing_more_and_sweeps_the_others() -> None:
    world = swept(World([a_ticket(SLUG), a_ticket("dim-preset", "done")], answers={r"^agent@off\$": NOBODY}), "code", "agent")
    world.recorded(("main", "dim-preset", "agent@off"), ("main", "gone-one", "agent@off"), ("main", SLUG, FAR))
    assert world.play("ctl", "probe") == 1
    assert world.said[0] == "agent@off did not answer, so its runs of tickets done or out of the tracker stay"
    assert len([line for line in world.ran if line.startswith("agent@off")]) == 2, "once by the sweep, once by the probe"
    assert ("main", SLUG, FAR) not in world.runs


def test_a_sweep_the_tracker_refuses_retires_nothing_and_a_run_it_refuses_stops_no_other() -> None:
    world = swept(World(tracker={"data": None}), "code", "agent")
    world.play("ctl", "probe")
    assert world.said == ["tracker refused data", "the tracker did not read, so no run of a done ticket was retired"] and len(world.runs) == 1
    world = swept(World([a_ticket("dim-preset", "done"), a_ticket(SLUG)], answers={"cat .*/repos-dim-preset": "jarvis\t/x\n"}, tracker={"repos": None}), "code", "agent")
    world.recorded(("main", "dim-preset", FAR), ("main", SLUG, FAR))
    world.play("ctl", "probe")
    assert world.said == ["tracker refused repos"] and world.runs == [("main", "dim-preset", FAR)]


def test_a_ticket_that_does_not_read_is_not_taken_for_one_that_is_gone() -> None:
    read = {"root": "/", "tickets": [a_ticket("dim-preset")], "unread": [{"slug": SLUG, "path": f"/{SLUG}.md", "parent": None, "refusals": [{"line": 2, "what": "no"}]}]}
    world = swept(World(tracker={"data": json.dumps(read)}), "code", "agent")
    world.play("ctl", "probe")
    assert world.said == ["the tracker did not read, so no run of a done ticket was retired"] and len(world.runs) == 1
    with pytest.raises(steps.Died, match=f"needs every ticket to read, .*{SLUG}"):
        next(given := steps.tracked())
        given.send(json.dumps(read))


def test_a_ticket_retired_from_under_an_open_parent_is_swept_by_that_parents_branch() -> None:
    """The whole tracker no longer has it, and `tracker data` finds it in history."""
    world = swept(World([a_ticket(SLUG), a_ticket("dim-preset")], answers={"cat .*/repos-": "jarvis\t/x\n"}), "code", "agent")
    jarvis = world.lists("jarvis", a_repo())
    jarvis.tips |= {"refs/heads/lamp-ui": jarvis.commit("ui", "base", id="ui"), BRANCH: "ui"}
    world.held[FAR, "jarvis"] = {f"ticket/{SLUG}": "ui"}
    whole = {"root": "/", "tickets": [a_ticket("dim-preset")]}
    world.tracker |= {"data": json.dumps(whole), f"data {SLUG}": json.dumps({"root": "/", "tickets": [a_ticket(SLUG, "done", "lamp-ui")]})}
    world.play("ctl", "probe")
    assert world.runs == [] and BRANCH not in jarvis.tips
    world = swept(World([a_ticket(SLUG), a_ticket("dim-preset")]), "code", "agent")
    world.repos["agent"].tips["refs/heads/main"] = "base"
    world.tickets.pop(0)
    world.play("ctl", "probe")
    assert world.said[0].startswith(f"{SLUG} is gone from the tracker, and its run on {FAR} stays: ticket/{SLUG} in agent has not merged")


# ---- ps, attach and peek ------------------------------------------------------------------------------


def worker(slug: str, base: str = "lamp/main", state: str = "running", pane: str = "y") -> str:
    """dispatch-ps's row for one worker."""
    return f"{base}\t{slug}\t{state}\t60\t5\tdispatch-{base.split('/')[0]}-{slug}\t{pane}\tworking\n"


def fleet(targets: str = f"{ME}\n{FAR}\n", **given: object) -> World:
    return World(answers={"hosts targets": targets, r"^env -u TMUX bash -s": worker(SLUG), ON_FAR + "bash -s": worker("far-away")}, **given)


def test_the_hosts_are_the_registers_and_the_repos_runs_each_once() -> None:
    world = fleet(f"{ME}\n")
    world.recorded(("elsewhere", "some-slug", FAR), ("elsewhere", SLUG, "local"))
    assert world.play("ps") == 0
    assert [line for line in world.ran if "bash -s" in line] == [f"{FAR}$ bash -s .local/state/dispatch", "env -u TMUX bash -s .local/state/dispatch"]
    assert SLUG in world.printed[0] and "far-away" in world.printed[0] and "local" not in world.printed[0]


@pytest.mark.parametrize("answer, says", [
    (NOBODY, "no answer from the host"), (3, "dispatch-ps failed there (exit 3)"), ("lamp/main\t-\tunreadable\t-\t-\t-\tn\tno probe\n", "no probe")])
def test_a_host_or_scratch_dir_left_unread_is_a_row_and_a_nonzero_exit(answer: Done | int | str, says: str) -> None:
    world = fleet()
    world.answers[ON_FAR + "bash -s"] = answer
    assert world.play("ps") == 1
    assert says in world.printed[0] and SLUG in world.printed[0], "beside the host that answered"


def test_a_register_that_fails_is_a_row_beside_the_hosts_that_are_left_and_names_itself_with_none_left() -> None:
    world = fleet()
    world.answers["hosts targets"] = 2
    assert world.play("ps") == 1
    assert world.said == ["`hosts targets` failed (exit 2): the hosts listed are only the ones this repo has run on, and it has run on none"]
    world.recorded(("main", SLUG, ME))
    assert world.play("ps") == 1
    assert "incomplete" in world.printed[0] and SLUG in world.printed[0]


@pytest.mark.parametrize("given", [{"installed": False}, {}])
def test_a_fleet_of_no_host_says_so_in_a_repo_or_out_of_one(given: dict) -> None:
    world = fleet("", **given)
    world.answers["--git-common-dir"] = 128
    assert world.play("ps") == 1
    assert world.said == ["no worker host: `hosts targets` publishes none and this repo has run on none"]
    assert given == {} or "hosts targets" not in world.ran


@pytest.mark.parametrize("terminal, env, args, width, painted", [
    (None, {}, [], 0, False), (None, {"COLUMNS": "40"}, ["--color"], 40, True), ((50, 9), {"COLUMNS": "40"}, [], 50, True),
    ((50, 9), {"NO_COLOR": "1"}, ["--color"], 50, False)])
def test_the_table_is_cut_to_its_terminal_and_painted_on_one_or_when_asked(
        terminal: tuple[int, int] | None, env: dict, args: list[str], width: int, painted: bool) -> None:
    world = fleet(terminal=terminal, env=env)
    assert world.play("ps", *args) == 0
    assert ("\x1b[" in world.printed[0]) == painted
    longest = max(len(re.sub(r"\x1b\[[0-9;]*m", "", line)) for line in world.printed[0].splitlines())
    assert longest == width if width else longest > 50


@pytest.mark.parametrize("args, color", [(["--follow"], False), (["--follow", "--color"], True)])
def test_a_follow_is_painted_as_the_table_is(args: list[str], color: bool) -> None:
    world = World()
    world.play("ps", *args)
    assert world.followed is not None and world.followed.color == color


def test_attach_opens_the_one_worker_named_on_its_host_with_a_terminal() -> None:
    world = fleet()
    world.play("attach", "far-away")
    assert world.ran[-1] == rf"ssh -t {FAR} tmux attach -t \=dispatch-lamp-far-away:"
    assert world.said == [f"{FAR}  lamp/main  far-away  running  dispatch-lamp-far-away", "detach with your prefix, then d"]
    world.env = {"TMUX": "/tmp/tmux"}
    world.play("attach", f"{ME}/{SLUG}")
    assert world.ran[-1] == f"tmux attach -t =dispatch-lamp-{SLUG}:" and world.said[-1].startswith("nested in your own session: ")


def test_a_worker_that_is_not_named_or_not_found_is_said() -> None:
    world = fleet()
    for command in ("attach", "peek"):
        assert world.play(command) == 1
        assert world.said == [f"{command} takes a worker: a ticket's slug, as `dispatch ps` lists them"]
    assert world.play("attach", "far") == 1
    assert world.said == ["no worker called `far`; `dispatch ps` lists them"]


def test_peek_prints_the_last_lines_and_a_pane_that_cannot_be_read_is_no_empty_one() -> None:
    world = fleet()
    world.answers["capture-pane"] = "one\ntwo\nthree\n\n\n"
    assert world.play("peek", SLUG, "2") == 0
    assert world.printed == ["two", "three"]
    assert world.ran[-1] == f"env -u TMUX tmux capture-pane -p -J -t =dispatch-lamp-{SLUG}: -S -2"
    assert world.play("peek", SLUG) == 0 and world.ran[-1].endswith("-S -100")
    world.answers["capture-pane"] = 1
    assert world.play("peek", SLUG) == 1
    assert world.said[-1] == f"could not read the pane of dispatch-lamp-{SLUG} on {ME}"


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q", "-p", "no:cacheprovider"]))
