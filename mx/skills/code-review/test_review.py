# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest"]
# ///
"""Checks for `review`. Run: uv run --with pytest pytest test_review.py

What it decides is called: values in, values out. The checks under "The script, run" start it, in a scratch repo with a
stand-in `claude` on PATH that records its arguments, works for a set time and writes the report its prompt names; they
hold what only a run shows, which is git's answers, the range's lock, the checkout and that the parts are joined.

The oracles are the user's rulings in `agent/tickets/review-launcher.md`: D113, a review that was killed,
by kill -9 or a crash, never blocks a later one, and a review that is still running, or anything
it started, is never disturbed by another; D114 and D115, a reviewer starts from none of the
caller's setup and runs at the effort the caller gives, by default the model table's for read and `medium` for tests; and
`agent/tickets/ticket-file-contract.md` P4, that a reviewer's context is the ticket's body with
every ancestor's, assembled by the one command that assembles a worker's prompt; and
`agent/tickets/review-says-when-an-axis-died.md`, that a reviewer that died reads
differently from one that reported, and that a fixed point read as a flag's value is refused naming what the flag takes;
and `agent/tickets/tickets-cut-by-independent-context.md`, that a review is one shape, two reviewers:
one reads the diff against the spec and the standards, one runs the suite.
"""

import json
import os
import re
import select
import shlex
import shutil
import signal
import subprocess
import sys
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

import review
from review import Args, Refused, Review, Run

REVIEW = Path(__file__).parent / "review.py"
TEMPLATES = review.templates()


def a_review(**given) -> Review:
    """A review of a diff that touches a test, by both reviewers."""
    return Review(**{"args": Args(), "root": Path("/work/lamp"), "base": "b" * 40, "head": "e" * 40, "range": "bbbbbbb..eeeeeee",
                     "dir": Path("/state/bbbbbbb..eeeeeee"), "kinds": frozenset({"test"}),
                     "runs": {"read": Run("opus", "high"), "tests": Run("opus", "medium")}, **given})


def prompt(one: Review, name: str, commits: str = "a commit") -> str:
    return review.render(one, name, TEMPLATES, [Path("/standards/one.md"), Path("/standards/two.md")], commits)


def commands(one: Review, name: str) -> list[str]:
    """The commands a reviewer may run."""
    launched = review.launch(one, name)[1]
    return [value for flag, value in zip(launched, launched[1:]) if flag == "--command"]


def value(argv: list[str], flag: str) -> str:
    return argv[argv.index(flag) + 1]


# The command line


def test_a_command_line_is_a_fixed_point_and_flags() -> None:
    assert review.parse(["main~1", "--reviewers", "read", "--minutes", "25", "--spec", "lamp-presets"]) == \
        Args(fixed="main~1", reviewers="read", minutes="25", spec="lamp-presets")
    assert review.parse(["--effort", "low", "--model", "opus", "--wrote", "claude"]) == Args(effort="low", model="opus", wrote="claude")


@pytest.mark.parametrize(("argv", "said"), [
    (["--effort", "main~1"], "--effort takes low, medium, high, xhigh or max, not main~1"),
    (["main~1", "--effort"], "--effort takes low, medium, high, xhigh or max, not nothing"),
    (["main~1", "--minutes", "soon"], "--minutes takes a whole number of minutes"),
    (["main~1", "--minutes", "0"], "--minutes takes a whole number of minutes"),
    (["main~1", "--spec"], "--spec takes a ticket's slug or a path"),
    (["main~1", "--because", "coments"], "--because takes first, findings, comments, checks, unblocked, handoff or cut-off, not coments"),
    (["main~1", "--axes", "read"], "unknown argument: --axes"),
])
def test_a_command_line_that_asks_for_no_review_is_refused_naming_what_the_flag_takes(argv, said) -> None:
    with pytest.raises(Refused) as refused:
        review.parse(argv)
    assert str(refused.value) == said


def test_help_names_every_flag(capsys) -> None:
    review.main(["--help"])
    said = capsys.readouterr().out
    assert [flag for flag in review.FLAGS if flag not in said] == []


# The range


def read_review(tip: str, **said) -> str:
    """The run log's line of a finished read reviewer."""
    return json.dumps({"at": "2026-12-01T10:00:00Z", "site": "review", "axis": "read", "range": f"0000000..{tip}", "exit": 0,
                       "end": "success", **said})


def test_with_no_fixed_point_a_review_runs_since_the_newest_finished_one_behind_head() -> None:
    log = [read_review("aaaaaaa", at="2026-12-02T10:00:00Z"), read_review("bbbbbbb"), "no JSON",
           read_review("ccccccc", at="2026-12-05T10:00:00Z")]
    assert review.last_reviewed(log, {"aaaaaaa", "bbbbbbb"}.__contains__) == "aaaaaaa"


@pytest.mark.parametrize("said", [
    {"site": "worker"}, {"axis": "tests"}, {"range": None}, {"end": "no result"},
    {"exit": 1},  # a run that died can still end in "success"
    {"denied": ["write_file"]},  # agy exits 0 on a refused action
], ids=str)
def test_a_run_that_is_no_finished_read_of_a_range_is_not_where_the_next_review_starts(said) -> None:
    with pytest.raises(Refused, match="^no fixed point given, and the run log holds no finished review of a commit behind HEAD: name one$"):
        review.last_reviewed([read_review("aaaaaaa", **said)], lambda commit: True)


# What `review` takes a changed file for, by the conventions of the languages this workflow meets
# (pytest, Go, Rust, Jest, RSpec, JUnit) and of its own documents: a test, which hands the reader of
# the diff the test sources; a process document, which hands it writing-for-agents; a glossary
# or an ADR, which hands it their formats; and a page, which hands it show and the house style.
CLASSED = {
    "test": ["test/lamp.sh", "tests/lamp.ts", "spec/lamp_helper.rb", "pkg/test_lamp.py", "pkg/conftest.py",
             "pkg/lamp_test.py", "lamp_test.go", "src/lamp_test.rs", "web/lamp_test.ts", "web/lamp_test.js",
             "web/lamp.test.tsx", "web/lamp.spec.tsx", "web/lamp.spec.js", "lib/lamp_spec.rb", "src/LampTest.java"],
    "process": ["SKILL.md", "sub/AGENTS.md", "CLAUDE.md", "mx/skills/lamp/run.sh", ".claude/commands/lamp.md",
                "claude/agents/lamp.md", "claude/output-styles/lamp.md", "worker-prompt.md"],
    "format": ["GLOSSARY.md", "docs/GLOSSARY-MAP.md", "decisions/0001-lamp.md"],
    "page": ["bin/lamp.html", "web/lamp.css", "web/Lamp.tsx", "web/Lamp.jsx", "web/Lamp.vue", "web/Lamp.svelte"],
}
HANDS = {"test": "TEST-SMELLS.md", "process": "writing-for-agents", "format": "GLOSSARY-FORMAT.md", "page": "show/SKILL.md"}
# Files whose names come near those without being any.
NEAR_MISSES = ["src/latest.py", "contest.py", "contests/lamp.py", "inspec/lamp.md", "pkg/attest_lamp.py",
               "docs/testing.md", "lamp_test.md", "README.md", "claude/settings.json", "my-decisions.md",
               "GLOSSARY.txt", "MYGLOSSARY.md", "my-decisions/lamp.md", "NOTSKILL.md", "myskills/lamp.sh",
               "myclaude/agents/lamp.md", "docs/prompt.txt", "prompts/lamp.sh", "prompts/lamp.md"]


@pytest.mark.parametrize(("kind", "path"), [(kind, path) for kind, paths in CLASSED.items() for path in paths])
def test_a_changed_file_is_of_its_kind(kind, path) -> None:
    assert review.kinds_in(["src/lamp.py", path]) == {kind}


def test_a_changed_file_whose_name_comes_near_a_kind_is_of_none() -> None:
    assert {path: review.kinds_in([path]) for path in NEAR_MISSES} == {path: frozenset() for path in NEAR_MISSES}


# Which reviewers run, on which models


def test_the_tests_reviewer_runs_when_the_diff_touches_a_test_and_read_runs_on_every_diff() -> None:
    assert review.choose("", "", frozenset({"test", "process"})) == (["read", "tests"], "")
    assert review.choose("", "", frozenset({"process"})) == (["read"], "")
    assert review.choose("tests", "", frozenset()) == (["tests"], "")


def test_a_reviewer_of_no_such_name_is_refused_naming_the_two() -> None:
    """`--axes` is gone, so the name a caller is likeliest to type wrong is an old axis's."""
    with pytest.raises(Refused, match="^no reviewer named correctness: there are read and tests$"):
        review.choose("read,correctness", "", frozenset())


def test_the_tests_reviewer_is_refused_on_a_gemini_model() -> None:
    with pytest.raises(Refused, match="holds those to its checkout"):
        review.choose("read,tests", "gemini-4-neon", frozenset({"test"}))
    names, said = review.choose("", "gemini-4-neon", frozenset({"test"}))
    assert names == ["read"] and "holds those to its checkout" in said


def test_tests_runs_on_opus_at_medium_unless_told_otherwise() -> None:
    assert review.tests_run(Args()) == Run("opus", "medium")
    assert review.tests_run(Args(model="sonnet", effort="max")) == Run("sonnet", "max")


def test_read_runs_on_what_pick_model_answers_at_the_effort_the_caller_gives() -> None:
    answer = json.dumps({"model": "gemini-4-neon", "effort": "high", "why": "the other family"})
    assert review.read_run(Args(), 0, answer) == (Run("gemini-4-neon", "high"), "the other family")
    assert review.read_run(Args(effort="low"), 0, answer)[0] == Run("gemini-4-neon", "low")


def test_pick_model_is_told_who_wrote_the_diff_and_which_model_the_caller_named() -> None:
    assert review.pick_asks(Args()) == ["review", "--runs", "gated", "--json"]
    assert review.pick_asks(Args(wrote="claude", model="opus"))[4:] == ["--wrote", "claude", "--model", "opus"]


@pytest.mark.parametrize(("status", "answer", "said"), [
    (3, '{"why": "full", "wait": {"until": "2099-01-02T00:00:00Z"}}', "no model has quota for the read reviewer until 2099-01-02T00:00:00Z"),
    (1, '{"why": "no such model"}', "pick-model named no model for the read reviewer: no such model"),
    (2, "", "pick-model named no model for the read reviewer: "),
])
def test_with_no_model_for_the_read_reviewer_the_review_says_why(status, answer, said) -> None:
    with pytest.raises(Refused, match=f"^{said}"):
        review.read_run(Args(), status, answer)


# What each reviewer is given


@pytest.mark.parametrize("kind", HANDS)
def test_a_kind_of_file_hands_read_its_standards_after_the_baselines_and_beside_the_repos_own(kind) -> None:
    own = Path("/work/lamp/AGENTS.md")
    given = review.sources(a_review(kinds=frozenset({kind}), runs={"read": Run("opus", "high")}), "read", [own])

    assert [k for k, source in HANDS.items() if source in "\n".join(map(str, given))] == [kind]
    assert [f"{path.parent.name}/{path.name}" for path in given[:3]] == \
        ["code-review/SMELLS.md", "writing-for-humans/SKILL.md", "writing-for-humans/CATALOGUE.md"]
    assert own in given
    assert any(source.match("show/house-style/SKILL.md") for source in given) == (kind == "page")


@pytest.mark.parametrize(("kinds", "runs", "handed"), [
    ({"test"}, ["read"], True),
    ({"test"}, ["read", "tests"], False),
    (set(), ["read"], False),
])
def test_the_test_sources_go_to_read_when_no_tests_reviewer_runs(kinds, runs, handed) -> None:
    """The read reviewer of a diff that touches tests reads them in the tests reviewer's place;
    beside a tests reviewer, or on a diff with no test in it, it needs no test baseline
    (`/mx:code-review`, What binds the review)."""
    one = a_review(kinds=frozenset(kinds), runs=dict.fromkeys(runs, Run("opus", "high")))
    tests = review.sources(one, "tests", [])
    given = review.sources(one, "read", [])
    assert given[-2:] == tests if handed else not set(tests) & set(given)


def test_the_tests_reviewer_reads_the_test_smells_and_the_testing_skill() -> None:
    given = review.sources(a_review(), "tests", [Path("/work/lamp/AGENTS.md")])
    assert [(path.parent.name, path.name) for path in given] == [("code-review", "TEST-SMELLS.md"), ("testing", "SKILL.md")]


@pytest.mark.parametrize("name", ["read", "tests"])
def test_a_prompt_holds_the_review_it_is_for(name) -> None:
    asked = prompt(a_review(args=Args(minutes="25")), name)
    assert "You have 25 minutes." in asked and "You have 10 minutes." in prompt(a_review(), name)
    assert f"Your report is `/state/bbbbbbb..eeeeeee/{name}.md`" in asked
    assert f"git diff {'b' * 40} {'e' * 40}" in asked
    assert "\n- /standards/one.md\n- /standards/two.md\n" in asked
    assert "{{" not in asked


@pytest.mark.parametrize(("name", "part"), [
    ("read", "## Spec: does it faithfully implement what was asked for?"),
    ("tests", "## Testing seams"),
])
def test_a_reviewer_judges_against_the_ticket_only_when_it_is_given_one(name, part) -> None:
    """Ticketed, the diff is read against what the ticket asked for and its tests against the seams
    it names; with no spec, both judge the diff on its own terms."""
    assert part not in prompt(a_review(), name)
    ticketed = prompt(a_review(spec="/state/ticket.md"), name)
    assert part in ticketed and "`/state/ticket.md`" in ticketed


def test_read_works_its_passes_in_order_and_opens_the_standards_last() -> None:
    """Progressive disclosure: one reviewer loads correctness, the spec and then the standards
    sources in turn, so the longest reading comes after the passes that need none of it."""
    asked = prompt(a_review(spec="/spec.md"), "read")
    passes = [asked.index(f"## {name}:") for name in ("Correctness", "Spec", "Standards", "Grug")]
    assert passes == sorted(passes), passes


def test_each_reviewer_numbers_its_findings_under_a_letter_of_its_own() -> None:
    """A finding is cited `review <range> R13` outside its report (`fewer-workflow-concepts`), which
    reads as one finding only while no two reviewers of a review share a letter."""
    assert {name: re.findall(r"### ([A-Z])1\b", prompt(a_review(), name)) for name in ("read", "tests")} == {"read": ["R"], "tests": ["T"]}


def test_a_commit_message_reaches_the_reviewer_as_it_was_written() -> None:
    message = r"fix: lamp & shade, \1 and {{SPEC}} kept"
    assert message in prompt(a_review(), "read", commits=message)


def test_a_template_that_is_missing_or_asks_for_what_no_review_has_is_refused() -> None:
    with pytest.raises(Refused, match=r"^prompts/tests.md asks for {{BULB}} {{SHADE}}, which this script does not substitute$"):
        review.render(a_review(), "tests", {"preamble": "{{ID}}", "tests": "{{SHADE}} {{BULB}} {{SHADE}}"}, [], "")
    with pytest.raises(Refused, match="^prompts/tests.md, part of the tests prompt, is not there$"):
        review.render(a_review(), "tests", {"preamble": ""}, [], "")


# The launch line


@pytest.mark.parametrize("name", ["read", "tests"])
def test_a_reviewer_is_launched_with_none_of_the_callers_setup_and_writes_only_beside_its_report(name) -> None:
    one = a_review(ticket="lamp-presets", runs={"read": Run("gemini-4-neon", "low"), "tests": Run("sonnet", "max")})
    launched = review.launch(one, name)[1]
    assert value(launched, "--inherit") == "nothing"
    assert [value for flag, value in zip(launched, launched[1:]) if flag == "--writes"] == [str(one.dir)]
    assert (value(launched, "--model"), value(launched, "--effort")) == (one.runs[name].model, one.runs[name].effort)
    assert "--short-cache" in launched, "a reviewer writes its cache at the 5-minute rate"
    assert [value(launched, flag) for flag in ("--site", "--ticket", "--axis", "--range")] == ["review", "lamp-presets", name, one.range]
    assert value(review.launch(a_review(built="lamp-shade"), name)[1], "--ticket") == "lamp-shade"
    assert (value(launched, "--kind"), value(launched, "--because")) == ("check", "first")
    assert value(review.launch(a_review(args=Args(because="comments")), name)[1], "--because") == "comments"


def test_the_tests_reviewer_starts_in_its_checkout_and_read_in_the_tree() -> None:
    one = a_review()
    assert review.launch(one, "tests")[0] == Path("/state/bbbbbbb..eeeeeee/checkout")
    assert review.launch(one, "read")[0] == one.root


# the retro of 2026-11-02, A57: a reviewer's loop reverted someone's uncommitted edits


@pytest.mark.parametrize("name", ["read", "tests"])
def test_a_reviewer_reads_history_and_the_clock_and_is_allowed_no_command_that_restores_a_file(name) -> None:
    allowed = commands(a_review(), name)
    assert {"date", "git log *", "git diff *", "git show *"} <= set(allowed)
    assert not [command for command in allowed if "restore" in command or "checkout" in command], allowed


def test_the_tests_reviewer_is_told_the_test_commands_it_may_run() -> None:
    """A reviewer told only to run the tests reached for `python3 -m pytest`, which it may not
    run, and reported every test unrun."""
    beyond_read = [command for command in commands(a_review(), "tests") if command not in commands(a_review(), "read")]
    assert {"make test", "pytest *", "uv run *"} <= set(beyond_read)
    assert all(f"`{command}`" in prompt(a_review(), "tests") for command in beyond_read), beyond_read


def test_only_a_reader_on_agy_searches_with_git_grep() -> None:
    """agy gives a reviewer no search tool."""
    one = a_review(runs={"read": Run("gemini-4-neon", "high"), "tests": Run("opus", "medium")})
    assert "git grep *" in commands(one, "read") and "git grep *" not in commands(one, "tests")
    assert "git grep *" not in commands(a_review(), "read")


def test_whoever_reads_the_glossary_format_runs_its_lint() -> None:
    one = a_review(kinds=frozenset({"format"}))
    assert "glossary-lint *" in commands(one, "read") and "glossary-lint *" not in commands(one, "tests")
    assert "glossary-lint *" not in commands(a_review(), "read")


def test_a_launch_is_shown_as_a_line_a_shell_reads_back() -> None:
    one = a_review(root=Path("/work/a lamp's"))
    cwd, launched = review.launch(one, "read")
    shown = review.shown(one, "read")
    assert shown.startswith("+ (cd ") and shown.endswith(")")
    assert shlex.split(shown[len("+ ("):-1]) == ["cd", str(cwd), "&&", *launched, "<", str(one.prompt("read")), ">", str(one.log("read"))]


def test_the_round_opens_by_naming_the_range_each_reviewers_model_and_where_the_reports_land() -> None:
    assert review.opening(a_review()) == \
        "bbbbbbb..eeeeeee, read on opus at high effort, tests on opus at medium effort, reports in /state/bbbbbbb..eeeeeee"


def test_every_worktree_of_a_repo_has_its_reviews_in_one_place_outside_it() -> None:
    assert review.reviews_dir("/state", "/work/lamp/.git") == Path("/state/mx/reviews/-work-lamp")
    assert review.reviews_dir("/state", "/work/lamp.git") == Path("/state/mx/reviews/-work-lamp.git")


def test_reviews_dir_resolves_a_state_directory_reached_through_a_link(tmp_path: Path) -> None:
    real = tmp_path / "real" / ".local" / "state"
    real.mkdir(parents=True)
    home = tmp_path / "agy-home"
    home.mkdir()
    (home / ".local").symlink_to(tmp_path / "real" / ".local")
    assert review.reviews_dir(str(home / ".local" / "state"), "/work/lamp.git") == real / "mx" / "reviews" / "-work-lamp.git"


# What came back


LIMIT = "Starting.\nYou've hit your limit · resets 3am\n\n  \n"


@pytest.mark.parametrize(("status", "reported", "log", "said"), [
    (0, True, "", ""),
    (0, False, LIMIT, "the tests reviewer left no report at {0}.md (\"You've hit your limit · resets 3am\"); its output is {0}.log"),
    (1, True, LIMIT, "the tests reviewer died: it exited 1 (\"You've hit your limit · resets 3am\"); "
                     "what it wrote before that is at {0}.md; its output is {0}.log"),
    (137, False, "", "the tests reviewer died: it exited 137; it left no report; its output is {0}.log"),
])
def test_a_reviewer_that_died_reads_differently_from_one_that_left_no_report_and_one_that_reported(status, reported, log, said) -> None:
    """The first four-axis review of testing-weight hit the usage limit: every reviewer had
    created its report and exited 1, and the paths were printed as if the reports had landed."""
    assert review.failure(a_review(), "tests", status, reported, log) == said.format("/state/bbbbbbb..eeeeeee/tests")


def test_a_reviewers_last_words_are_cut_at_300_characters() -> None:
    assert review.last_line("x" * 301) == "x" * 300


@pytest.mark.parametrize(("given", "missing", "flags"), [
    ({"args": Args(effort="low", model="opus", spec="lamp-presets"), "ticket": "lamp-presets", "spec": "/state/ticket.md"}, ["read"],
     "--reviewers read --spec lamp-presets --model opus --effort low --minutes 10 --because cut-off"),
    ({"args": Args(spec="../spec.md", minutes="25"), "spec": "/work/spec.md"}, ["read", "tests"],
     "--reviewers read,tests --spec /work/spec.md --minutes 25 --because cut-off"),
    ({"args": Args(wrote="gemini")}, ["read"], "--reviewers read --wrote gemini --minutes 10 --because cut-off"),
])
def test_what_is_missing_is_rerun_on_the_range_as_the_review_was_asked_for(given, missing, flags) -> None:
    """On the ticket rather than the file assembled from it, and with pick-model asked again where it chose the reader."""
    assert review.rerun(a_review(**given), missing) == f"review {'b' * 40} {flags}"


def test_a_checkout_git_would_not_remove_is_told_from_one_that_is_gone_all_the_same() -> None:
    checkout = Path("/state/checkout")
    assert review.dropped(checkout, "", True) == "the Tests reviewer's checkout at /state/checkout is removed"
    assert review.dropped(checkout, "fatal: no", False) == "the Tests reviewer's checkout is still at /state/checkout (fatal: no)"
    assert "(fatal: no); the directory is gone, and git still lists it" in review.dropped(checkout, "fatal: no", True)


def test_only_a_checkout_under_the_repos_own_reviews_is_one_a_review_left() -> None:
    listed = "".join(f"worktree {path}\nHEAD {'a' * 40}\ndetached\n\n" for path in (
        "/work/lamp", "/state/lamp/a..b/checkout", "/state/lamp-two/a..b/checkout", "/work/checkout", "/state/lamp/a..b/other"))
    assert review.checkouts(listed, Path("/state/lamp")) == [Path("/state/lamp/a..b/checkout")]


def test_a_test_smell_is_stated_in_one_of_the_two_files_a_tests_reviewer_reads() -> None:
    """The test-smell baseline names only what /mx:testing does not state, so whoever reviews a test
    is handed both, and each rule has one home."""
    smells, skill = (path.read_text() for path in review.sources(a_review(), "tests", []))
    named = re.findall(r"\*\*([A-Z][A-Za-z-]+(?: [A-Za-z-]+)+)\*\*", skill)
    assert named and not [name for name in named if f"**{name}**" in smells]


# The script, run


FAKE_CLAUDE = r"""#!/usr/bin/env bash
prompt=$(cat)
report=$(printf '%s' "$prompt" | grep -o '/[^ `]*/mx/reviews/[^ `]*\.md' | grep -v '/prompts/' | head -1)
printf '%s\n' "$@" > "$FAKE_ARGV"
printf '%s\n' "${FORCE_PROMPT_CACHING_5M:-}" > "$FAKE_ARGV.cache"
[ -z "${FAKE_STARTED:-}" ] || echo > "$FAKE_STARTED"
[ -z "${FAKE_RUNS:-}" ] || bash -c "$FAKE_RUNS" > "$FAKE_ARGV.ran" 2>&1
sleep "${FAKE_REVIEW_SECS:-0}"
if [ -n "${FAKE_DIES:-}" ] && [[ $report == */$FAKE_DIES.md ]]; then
    echo "# Review" > "$report"
    echo "You've hit your limit · resets 3am"
    exit 1
fi
[ -n "$report" ] && [ -z "${FAKE_NO_REPORT:-}" ] && echo "No findings." > "$report"
# the end of a turn, as claude reports it
echo '{"type": "result", "subtype": "success"}'
"""


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout


def commit(repo: Path, path: str, text: str, message: str = "") -> None:
    (repo / path).parent.mkdir(parents=True, exist_ok=True)
    (repo / path).write_text(text)
    git(repo, "add", path)
    git(repo, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", message or path)


@pytest.fixture(scope="session")
def template(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A repo whose last commit touches a test file, so the tests reviewer runs."""
    repo = tmp_path_factory.mktemp("template") / "repo"
    git(repo.parent, "init", "-q", "-b", "main", str(repo))
    commit(repo, "README.md", "A scratch repo.\n")
    commit(repo, "tests/test_one.py", "def test_one(): assert 1 + 1 == 2\n")
    return repo


@pytest.fixture
def repo(tmp_path: Path, template: Path) -> Path:
    """The template's copy, and the stand-in `claude`."""
    repo = tmp_path / "repo"
    shutil.copytree(template, repo)
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "claude").write_text(FAKE_CLAUDE)
    (tmp_path / "bin" / "claude").chmod(0o755)
    quota(repo, gemini=97)  # so no check reaches an agy this machine may have
    return repo


def quota(repo: Path, gemini: int, claude: int = 10) -> None:
    """A stand-in `clawd` that says what percent of each subscription's week is used; Gemini's resets a day later."""
    said = {"subscriptions": [
        {"subscription": name, "harness": name.partition("/")[0], "read": "2099-01-01T00:00:00Z", "error": None,
         "windows": {"week": {"used": used, "resets": resets}}}
        for name, used, resets in (("claude/personal", claude, "2099-01-02T00:00:00Z"), ("agy/gemini", gemini, "2099-01-03T00:00:00Z"))]}
    (repo.parent / "bin" / "clawd").write_text(f"#!/bin/sh\ncat <<'END'\n{json.dumps(said)}\nEND\n")
    (repo.parent / "bin" / "clawd").chmod(0o755)


def argv_file(repo: Path) -> Path:
    """Where the stand-in writes the arguments of the reviewer that started last."""
    return repo.parent / "argv"


def command(repo: Path, secs: int, args: tuple[str, ...], **extra: str) -> dict:
    env = {**os.environ, "PATH": f"{repo.parent / 'bin'}:{os.environ['PATH']}",
           "DISPATCH_ACCOUNT": "personal", "FAKE_REVIEW_SECS": str(secs), "FAKE_ARGV": str(argv_file(repo)),
           "MODEL_RUNS_LOG": str(repo.parent / "runs.jsonl"), "XDG_STATE_HOME": str(repo.parent / "state"), **extra}
    return {"args": [str(REVIEW), *args], "cwd": repo, "env": env, "text": True}


def bare(repo: Path, *args: str) -> subprocess.CompletedProcess:
    """A review given no fixed point."""
    return subprocess.run(**command(repo, 0, args), capture_output=True, timeout=60)


def run(repo: Path, *args: str, **extra: str) -> subprocess.CompletedProcess:
    return subprocess.run(**command(repo, 0, ("main~1", *args), **extra), capture_output=True, timeout=60)


@contextmanager
def running(repo: Path, *args: str):
    """A review whose reviewer works for 30 s, in its own process group so it can be killed whole,
    as a crash would; yielded once its reviewer has started, and killed on the way out. The model run is in no group of
    the script's and ends as its `model-runs` dies, which lets go of the range's lock."""
    lock = review_dir(repo) / ".lock"
    argv_file(repo).unlink(missing_ok=True)
    # The reviewer says it started down a pipe. The check holds a write end of its own, so the pipe
    # reads as empty until then rather than as closed, and no reviewer blocks writing to it.
    started = repo.parent / "started"
    started.unlink(missing_ok=True)
    os.mkfifo(started)
    ends = os.open(started, os.O_RDONLY | os.O_NONBLOCK), os.open(started, os.O_WRONLY)
    proc = subprocess.Popen(**command(repo, 30, ("main~1", *args), FAKE_STARTED=str(started)), stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, start_new_session=True)
    try:
        if not select.select(ends[:1], [], [], 60)[0]:
            raise AssertionError("the reviewer never started")
        yield proc
    finally:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.wait()
        subprocess.run(["flock", lock, "true"], check=True, timeout=60)
        for end in ends:
            os.close(end)


def killed(repo: Path, *args: str) -> None:
    with running(repo, *args):
        pass


def reviews(repo: Path) -> Path:
    """Where the reviews of the scratch repo land: the state directory, named for the repo's path."""
    return repo.parent / "state" / "mx" / "reviews" / str(repo).replace("/", "-")


def review_dir(repo: Path) -> Path:
    """The report directory of the range main~1..main."""
    base, head = (git(repo, "rev-parse", "--short=7", ref).strip() for ref in ("main~1", "main"))
    return reviews(repo) / f"{base}..{head}"


def worktrees(repo: Path) -> int:
    return git(repo, "worktree", "list").count("\n")


def launched(repo: Path) -> list[str]:
    return argv_file(repo).read_text().splitlines()


def logged(repo: Path) -> dict[str, dict]:
    """What the runs' log holds of each reviewer."""
    return {one["axis"]: one for one in map(json.loads, (repo.parent / "runs.jsonl").read_text().splitlines())}


# review-inside-agent-repo: where the reports land


@pytest.mark.starts_process
def test_a_review_leaves_the_reviewed_tree_as_it_found_it(repo):
    """Run from an agent repo, a listed repo or one nested in a worker's worktree, `review` once
    wrote its reports to an `agent/reviews/` of the tree it stood in, where nothing reads them and
    where they showed as untracked debris; the scratch repo has no `agent/` and ignores nothing."""
    (repo.parent / "runs.jsonl").write_text(read_review(short(repo, "main~1")) + "\n")

    done = bare(repo, "--reviewers", "tests")

    assert done.returncode == 0, done.stderr
    assert f"since {short(repo, 'main~1')}, the end of the last review" in done.stderr
    assert git(repo, "status", "--porcelain", "--ignored") == ""
    assert done.stdout.strip() == str(review_dir(repo) / "tests.md")


@pytest.mark.starts_process
@pytest.mark.parametrize(("where", "fixed", "said"), [
    ("repo", "main", " is empty; nothing to review"),
    ("repo", "no-such-branch", "no-such-branch does not resolve in "),
    ("bin", "main~1", "review: not in a git worktree"),
])
def test_what_is_no_range_of_a_repo_is_refused(repo, where, fixed, said):
    done = subprocess.run(**command(repo, 0, (fixed,)) | {"cwd": repo.parent / where}, capture_output=True, timeout=60)
    assert done.returncode == 1 and said in done.stderr


# D113: the range lock


@pytest.mark.starts_process
def test_a_killed_review_does_not_block_the_next_one(repo):
    killed(repo, "--reviewers", "tests")
    assert (review_dir(repo) / "checkout").exists()

    again = run(repo, "--reviewers", "tests")

    assert again.returncode == 0, again.stderr
    assert (review_dir(repo) / "tests.md").read_text() == "No findings.\n"
    assert worktrees(repo) == 1


@pytest.mark.starts_process
def test_a_second_review_of_a_running_range_is_refused_and_touches_nothing(repo):
    """The ticket it is asked against was edited since the first one began."""
    tickets = ticketed(repo)
    with running(repo, "--reviewers", "tests", "--spec", "lamp-presets") as first:
        given = [review_dir(repo) / "ticket.md", *(review_dir(repo) / "prompts").iterdir()]
        before = {path: path.stat().st_mtime_ns for path in given}
        (tickets / "lamp-presets.md").write_text((tickets / "lamp-presets.md").read_text() + "\nAnd its name.\n")

        second = run(repo, "--reviewers", "tests", "--spec", "lamp-presets")

        assert second.returncode == 1
        assert "is running" in second.stderr
        assert (review_dir(repo) / "checkout").exists()
        assert {path: path.stat().st_mtime_ns for path in given} == before
        assert first.poll() is None


def kill_the_script_alone(proc: subprocess.Popen) -> None:
    """Its reviewers work on."""
    os.kill(proc.pid, signal.SIGKILL)


def interrupt(proc: subprocess.Popen) -> None:
    """Ctrl-C, which reaches everything in the terminal's foreground group."""
    os.killpg(proc.pid, signal.SIGINT)


@pytest.mark.starts_process
@pytest.mark.parametrize("end", [kill_the_script_alone, interrupt])
def test_a_reviewer_that_outlives_its_script_still_holds_the_range(repo, end):
    with running(repo, "--reviewers", "tests") as first:
        end(first)
        first.wait(60)

        second = run(repo, "--reviewers", "tests")

        assert second.returncode == 1 and "is running" in second.stderr
        assert (review_dir(repo) / "checkout").exists()


@pytest.mark.starts_process
def test_a_checkout_a_killed_review_left_under_another_range_is_removed(repo):
    killed(repo, "--reviewers", "tests")
    left = review_dir(repo) / "checkout"
    commit(repo, "src/two.py", "TWO = 2\n")  # a new range, which the leftover is not under

    done = run(repo, "--reviewers", "read")

    assert done.returncode == 0, done.stderr
    assert not left.exists()
    assert worktrees(repo) == 1


@pytest.mark.starts_process
def test_a_live_review_of_another_range_keeps_its_checkout(repo):
    with running(repo, "--reviewers", "tests") as first:
        live = review_dir(repo) / "checkout"
        commit(repo, "src/two.py", "TWO = 2\n")

        done = run(repo, "--reviewers", "read")

        assert done.returncode == 0, done.stderr
        assert live.exists()
        assert worktrees(repo) == 2
        assert first.poll() is None


@pytest.mark.starts_process
def test_a_killed_reviews_directory_deleted_by_hand_does_not_block_its_range(repo):
    killed(repo, "--reviewers", "tests")
    shutil.rmtree(reviews(repo))  # git still lists the checkout

    again = run(repo, "--reviewers", "tests")

    assert again.returncode == 0, again.stderr
    assert worktrees(repo) == 1


@pytest.mark.starts_process
def test_a_checkout_from_before_range_locks_is_left_and_named(repo):
    old = reviews(repo) / "aaaaaaa..bbbbbbb" / "checkout"
    git(repo, "worktree", "add", "-q", "--detach", str(old), "main~1")

    done = run(repo, "--reviewers", "read")

    assert done.returncode == 0, done.stderr
    assert old.exists()
    assert f"git worktree remove --force {old}" in done.stderr


# The Tests reviewer's checkout


@pytest.mark.starts_process
def test_the_tests_reviewers_checkout_holds_the_worktrees_installs_and_its_removal_keeps_them(repo):
    """A suite that needs its installed dependencies once failed in a checkout that held none, and a `make test` in one
    that held them once ran `npm ci` through the link, which emptied the worktree's."""
    dep, moved = (repo / name / "node_modules" / "dep" / "index.js" for name in ("web", "moved"))
    for one, lock in ((dep, "package-lock.json"), (moved, "pnpm-lock.yaml")):
        commit(repo, f"{one.parts[-4]}/package.json", "{}\n")
        commit(repo, f"{one.parts[-4]}/{lock}", "{}\n")
        one.parent.mkdir(parents=True)
        one.write_text("module.exports = 2;\n")
    (repo / "moved" / "pnpm-lock.yaml").write_text("packages: {}\n")
    # the worktree's own install is older than its lock file
    os.utime(dep.parent.parent, (1e9, 1e9))
    commit(repo, "Makefile", "web/node_modules: web/package.json web/package-lock.json\nmoved/node_modules: moved/pnpm-lock.yaml\n"
                             "%/node_modules:\n\t@echo installs $@; mkdir -p $@; rm -rf $@/*; touch $@\n")
    commit(repo, "web/tests/test_two.js", "require('dep');\n")

    done = run(repo, "--reviewers", "tests",
               FAKE_RUNS="readlink web/node_modules; echo \"$PATH\"; make -s web/node_modules moved/node_modules")

    assert done.returncode == 0, done.stderr
    linked, path, *made = Path(f"{argv_file(repo)}.ran").read_text().splitlines()
    assert [line for line in made if line.startswith("installs")] == ["installs moved/node_modules"]
    assert "moved/node_modules left out: moved/pnpm-lock.yaml" in done.stderr
    assert linked == str(dep.parent.parent.resolve()), "no link, no reuse"
    assert path == command(repo, 0, ())["env"]["PATH"], "the suite runs on the caller's programs"
    assert not (review_dir(repo) / "checkout").exists()
    assert [one.read_text() for one in (dep, moved)] == ["module.exports = 2;\n"] * 2


@pytest.mark.starts_process
def test_a_checkout_that_cannot_have_the_installs_is_removed_and_no_reviewer_starts(repo):
    (repo / "node_modules").symlink_to("node_modules")

    done = run(repo, "--reviewers", "tests")

    assert done.returncode == 1 and "cannot give the Tests reviewer's checkout the installs of" in done.stderr
    assert worktrees(repo) == 1 and not argv_file(repo).exists()


@pytest.mark.starts_process
def test_a_checkout_git_no_longer_knows_blocks_no_review(repo):
    broken = run(repo, "--reviewers", "tests", FAKE_RUNS="rm .git")
    assert broken.returncode == 0 and "the directory is gone, and git still lists it" in broken.stderr

    git(repo, "worktree", "prune")
    (review_dir(repo) / "checkout" / "left").mkdir(parents=True)

    again = run(repo, "--reviewers", "tests")
    assert again.returncode == 0, again.stderr


# D114, D115: what a reviewer starts with


@pytest.mark.starts_process
def test_a_reviewer_starts_from_none_of_the_callers_setup_at_the_tables_effort(repo):
    assert run(repo, "--reviewers", "read", "--model", "opus").returncode == 0
    argv = launched(repo)
    assert value(argv, "--setting-sources") == ""
    assert {"--strict-mcp-config", "--disable-slash-commands"} <= set(argv)
    assert json.loads(value(argv, "--settings")) == {"autoMemoryEnabled": False}
    assert value(argv, "--permission-mode") == "manual"
    # The file and shell tools; Write is the one that creates the report.
    assert set(value(argv, "--tools").split(",")) == {"Read", "Grep", "Glob", "Bash", "Edit", "Write"}
    assert (value(argv, "--model"), value(argv, "--effort")) == ("opus", "high")
    assert Path(f"{argv_file(repo)}.cache").read_text() == "1\n", "a reviewer writes its cache at the 5-minute rate"


# ticket-file-contract#P4: what --spec reads


def ticketed(repo: Path) -> Path:
    """The repo with a tracker in it: a parent ticket and the child ticket the work is for."""
    tickets = repo / "agent" / "tickets"
    for slug, body in (
        ("lamp", "---\nstatus: open\npriority: 2\nsize: L\n---\n\n# Lamp\n\n## Brief\n\nWhat the whole lamp is for.\n"),
        ("lamp-presets", "---\nstatus: claimed\nparent: lamp\npriority: 2\nsize: S\n---\n\n# Lamp presets\n\n## Brief\n\nThe preset file.\n"),
    ):
        commit(repo, f"agent/tickets/{slug}.md", body)
    return tickets


@pytest.mark.starts_process
def test_a_spec_given_as_a_slug_is_the_ticket_with_every_ancestors_body(repo):
    ticketed(repo)

    done = run(repo, "--reviewers", "read", "--spec", "lamp-presets")

    assert done.returncode == 0, done.stderr
    # `run-log`: the reviewer's line names the ticket the spec came from, and the range it read
    line = logged(repo)["read"]
    assert (line["site"], line["ticket"], line["range"]) == ("review", "lamp-presets", review_dir(repo).name)
    assembled = (review_dir(repo) / "ticket.md").read_text()
    assert assembled.startswith("## lamp-presets")
    assert "## parent ticket: lamp" in assembled
    assert "What the whole lamp is for." in assembled
    assert str(review_dir(repo) / "ticket.md") in (review_dir(repo) / "prompts" / "read.md").read_text()


@pytest.mark.starts_process
def test_a_spec_given_as_a_slug_that_names_no_ticket_is_refused_before_any_reviewer(repo):
    ticketed(repo)

    done = run(repo, "--spec", "no-such-ticket")

    assert done.returncode == 1
    assert "neither a file nor a ticket of this tracker" in done.stderr
    assert not (review_dir(repo) / "prompts").exists(), "nothing was rendered, so nothing was started"


@pytest.mark.starts_process
def test_a_spec_file_the_repos_standards_and_the_commits_reach_the_reviewers(repo):
    (repo.parent / "spec.md").write_text("# Spec: add a test\n")
    commit(repo, "AGENTS.md", "How this repo is written.\n", "docs: how it is written\n\nThe reason it is.")

    done = run(repo, "--spec", "../spec.md", "--reviewers", "read,tests")

    assert done.returncode == 0, done.stderr
    read, tests = ((review_dir(repo) / "prompts" / f"{name}.md").read_text() for name in ("read", "tests"))
    assert f"`{repo.parent / 'spec.md'}`" in read
    assert f"- {repo / 'AGENTS.md'}\n" in read
    assert "The reason it is." in read and "docs: how it is written" in tests and "The reason it is." not in tests
    assert not (review_dir(repo) / "ticket.md").exists()


# What came back


@pytest.mark.starts_process
def test_a_reviewer_that_died_after_opening_its_report_is_named_and_the_other_ones_report_printed(repo):
    done = run(repo, FAKE_DIES="tests")

    assert done.returncode == 1
    assert done.stdout.split() == [str(review_dir(repo) / "read.md")]
    died = next(line for line in done.stderr.splitlines() if "tests reviewer died" in line)
    assert "exited 1" in died and "You've hit your limit" in died
    assert "--reviewers tests " in done.stderr.strip().splitlines()[-1]


@pytest.mark.starts_process
def test_a_reviewer_that_ended_without_a_report_fails_the_round_whatever_an_earlier_one_left(repo):
    review_dir(repo).mkdir(parents=True)
    (review_dir(repo) / "read.md").write_text("An earlier review's.\n")

    done = run(repo, "--reviewers", "read", FAKE_NO_REPORT="1")

    assert (done.returncode, done.stdout) == (1, "")
    assert "the read reviewer left no report" in done.stderr


# The fixed point


def reviewed_range(done: subprocess.CompletedProcess) -> str:
    return re.search(r"reviews/[^/]+/([0-9a-f]+\.\.[0-9a-f]+)/", done.stdout).group(1)


def short(repo: Path, ref: str) -> str:
    return git(repo, "rev-parse", "--short=7", ref).strip()


@pytest.mark.full_path
@pytest.mark.starts_process
def test_with_no_fixed_point_the_review_runs_since_the_last_one_the_log_holds_behind_head(repo):
    commit(repo, "src/two.py", "TWO = 2\n")
    reviewed = short(repo, "HEAD")
    commit(repo, "src/three.py", "THREE = 3\n")
    git(repo, "checkout", "-q", "-b", "elsewhere")
    commit(repo, "src/four.py", "FOUR = 4\n")
    aside = short(repo, "HEAD")
    git(repo, "checkout", "-q", "main")
    (repo.parent / "runs.jsonl").write_text(read_review(reviewed) + "\n" + read_review(aside, at="2026-12-09T10:00:00Z") + "\n")
    (repo / "scratch").write_text("untracked\n")

    done = bare(repo)

    assert done.returncode == 0, done.stderr
    assert reviewed_range(done) == f"{reviewed}..{short(repo, 'HEAD')}"
    assert f"uncommitted changes in {repo} are not part of" in done.stderr


# pick-model-by-the-work: read runs on the family that did not write the branch, tests on Claude


def stand_in_agy(repo: Path) -> None:
    """An `agy` that asks the hook it was started with about each call in `calls` and reports the end of a turn as
    agy does."""
    agy = FAKE_CLAUDE.replace("prompt=$(cat)", """prompt=$(jq -r .message.content)
hook=$(jq -r '.[].PreToolUse[0].hooks[0].command' ~/.gemini/config/hooks.json)
while IFS= read -r call; do sh -c "$hook" <<< "$call"; done < "$FAKE_ARGV.calls" > "$FAKE_ARGV.answers" """).replace(
        '{"type": "result", "subtype": "success"}', '{"event": "result", "result": {"status": "SUCCESS", "response": "Done."}}')
    (repo.parent / "bin" / "agy").write_text(agy)
    (repo.parent / "bin" / "agy").chmod(0o755)
    asked = [("write_file", {"Path": str(review_dir(repo) / "read.md")}), *(("run_command", {"CommandLine": c}) for c in ("git log -1", "git grep x")),
             ("write_file", {"Path": str(repo / "README.md")}), ("run_command", {"CommandLine": "touch x"})]
    Path(f"{argv_file(repo)}.calls").write_text("".join(
        json.dumps({"cwd": "/", "toolCall": {"name": name, "args": args}}) + "\n" for name, args in asked))


@pytest.mark.starts_process
def test_read_runs_on_the_family_that_did_not_write_the_branch_and_tests_on_claude(repo):
    stand_in_agy(repo)
    quota(repo, gemini=10)
    subprocess.run(["git", "-C", str(repo), "checkout", "-q", "-b", "ticket/lamp-shade"], check=True)

    done = run(repo, "--wrote", "claude")

    assert done.returncode == 0, done.stderr
    assert [line["ticket"] for line in logged(repo).values()] == ["lamp-shade"] * 2, "the branch's, in the Tests reviewer's detached checkout too"
    assert {name: (line["model"], line["effort"]) for name, line in logged(repo).items()} == \
        {"read": ("gemini-4-neon", "high"), "tests": ("opus", "medium")}
    assert "review: read runs on gemini-4-neon, the default for review" in done.stderr
    answers = [json.loads(line)["decision"] for line in Path(f"{argv_file(repo)}.answers").read_text().splitlines()]
    assert answers == ["allow"] * 3 + ["deny"] * 2, "its report, a git read and a search; not the tree, nor another command"
    assert done.stdout.split() == [str(review_dir(repo) / name) for name in ("read.md", "tests.md")]


@pytest.mark.starts_process
def test_a_review_on_a_gemini_model_says_that_read_judges_the_tests(repo):
    stand_in_agy(repo)

    done = run(repo, "--model", "gemini-4-neon", "--effort", "low")

    assert done.returncode == 0 and "read judges the tests instead" in done.stderr
    assert done.stdout.split() == [str(review_dir(repo) / "read.md")]
    assert (logged(repo)["read"]["model"], logged(repo)["read"]["effort"]) == ("gemini-4-neon", "low")
    assert "TEST-SMELLS.md" in (review_dir(repo) / "prompts" / "read.md").read_text()


@pytest.mark.full_path
@pytest.mark.starts_process
def test_a_claude_review_from_a_linked_home_writes_both_reports_and_exits_0(repo):
    """Drives the claude on PATH from a home whose `.local` is a link, as `agy_worker.sh` builds it, against a local
    endpoint that asks each reviewer to write the report path its prompt names."""
    if shutil.which("claude") is None:
        pytest.skip("no claude on PATH")
    real_home = repo.parent / "real-home"
    (real_home / ".local" / "state").mkdir(parents=True)
    agy_home = repo.parent / "agy-home"
    agy_home.mkdir()
    (agy_home / ".local").symlink_to(real_home / ".local")

    class WritesPromptReport(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)) or b"{}")
            if not self.path.startswith("/v1/messages"):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"{}")
                return
            messages = body.get("messages", [])
            has_result = any(isinstance(b, dict) and b.get("type") == "tool_result"
                             for m in messages if isinstance(m.get("content"), list) for b in m["content"])
            first = messages[0]["content"] if messages else ""
            prompt_text = first if isinstance(first, str) else " ".join(b.get("text", "") for b in first if isinstance(b, dict))
            match = re.search(r"Your report is `([^`]+)`", prompt_text)
            if not has_result and match:
                report_path = match.group(1)
                events = [
                    {"type": "message_start", "message": {"id": "m1", "type": "message", "role": "assistant", "content": [], "model": "claude-haiku-4-5-20251001", "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 10, "output_tokens": 1}}},
                    {"type": "content_block_start", "index": 0, "content_block": {"type": "tool_use", "id": "toolu_report", "name": "Write", "input": {}}},
                    {"type": "content_block_delta", "index": 0, "delta": {"type": "input_json_delta", "partial_json": json.dumps({"file_path": report_path, "content": "# Report\n"})}},
                    {"type": "content_block_stop", "index": 0},
                    {"type": "message_delta", "delta": {"stop_reason": "tool_use", "stop_sequence": None}, "usage": {"output_tokens": 10}},
                    {"type": "message_stop"},
                ]
            else:
                events = [
                    {"type": "message_start", "message": {"id": "m2", "type": "message", "role": "assistant", "content": [], "model": "claude-haiku-4-5-20251001", "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 10, "output_tokens": 1}}},
                    {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
                    {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "Done."}},
                    {"type": "content_block_stop", "index": 0},
                    {"type": "message_delta", "delta": {"stop_reason": "end_turn", "stop_sequence": None}, "usage": {"output_tokens": 5}},
                    {"type": "message_stop"},
                ]
            data = "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode()
            self.send_response(200)
            self.send_header("content-type", "text/event-stream")
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_: object) -> None:
            pass

    env = {**os.environ, "HOME": str(agy_home), "CLAUDE_CONFIG_DIR": str(real_home / ".claude"),
           "CLAUDECODE": "", "CLAUDE_CODE_OAUTH_TOKEN": "", "MODEL_RUNS_LOG": str(repo.parent / "runs.jsonl"),
           "ANTHROPIC_API_KEY": "none"}
    env.pop("XDG_STATE_HOME", None)
    with ThreadingHTTPServer(("127.0.0.1", 0), WritesPromptReport) as endpoint:
        threading.Thread(target=endpoint.serve_forever, daemon=True).start()
        env["ANTHROPIC_BASE_URL"] = f"http://127.0.0.1:{endpoint.server_port}"
        done = subprocess.run([str(REVIEW), "main~1", "--reviewers", "read,tests", "--model", "haiku", "--effort", "low"],
                              cwd=repo, env=env, capture_output=True, text=True, timeout=90)
        endpoint.shutdown()

    span = f"{short(repo, 'main~1')}..{short(repo, 'HEAD')}"
    expected = real_home / ".local" / "state" / "mx" / "reviews" / str(repo).replace("/", "-") / span
    assert done.returncode == 0, done.stderr + done.stdout
    assert done.stdout.split() == [str(expected / "read.md"), str(expected / "tests.md")]
    assert (expected / "read.md").read_text() == "# Report\n"
    assert (expected / "tests.md").read_text() == "# Report\n"


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
