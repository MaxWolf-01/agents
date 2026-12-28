"""The gate of an agy run held to a directory and a list of commands (`model-runs run --writes`): its answer to a call, the
call's payload in. That agy's hook reaches it, and that one that fails refuses, is `test_model_runs.py`'s."""

import shlex
from pathlib import Path

import pytest

import base_harness  # noqa: F401, it puts the adapters' own modules on the path
from agy_gate import judge

COMMANDS = ("git status", "git log *", "date", "git grep *", "git diff *", "git branch --list *")


def judged(where: Path, name: str, **args: object) -> dict:
    """The gate's answer to one call of a run that may write in <where>/report and works on <where>/tree."""
    return judge({"cwd": str(where / "tree"), "toolCall": {"name": name, "args": args}},
                 {"writes": str(where / "report"), "cwd": str(where / "tree"), "home": "/home/max", "commands": COMMANDS})


def test_a_gated_run_reads_anything_and_writes_only_under_its_directory(tmp_path: Path) -> None:
    report = tmp_path / "report"
    report.mkdir()
    (report / "link").symlink_to(tmp_path)
    allowed = [("read_file", "/etc/hostname"), ("manage_task", ""), ("write_file", f"{report}/read.md"), ("edit_file", f"{report}/new/read.md")]
    refused = [("write_file", f"{report}-of-another/x"), ("write_file", f"{report}/../x"), ("edit_file", f"{report}/link/x"),
               ("write_file", "x"), ("search_web", "x"), ("invoke_subagent", "x")]
    assert [judged(tmp_path, name, Path=path)["decision"] for name, path in allowed + refused] == ["allow"] * len(allowed) + ["deny"] * len(refused)


@pytest.mark.parametrize("line", ["git status", "git log -1", "date"])
def test_a_gated_run_runs_a_listed_command(line: str) -> None:
    assert judged(Path("/srv"), "run_command", CommandLine=line, BypassSandbox=True)["decision"] == "allow"


@pytest.mark.parametrize("line", [
    "touch x", "git", "git status -s", "git push", "git -c core.pager=x log -1", "X=1 git log -1", "git log", "git log 'x",
    "git log -1 && touch x", "git log -1 > x", "git log -1 | tee x",
    "git log --output=x", "git grep -e -- -Otouch x", "git log --out'put' x", "git grep -Otouch x", "git grep -nOtouch x", "git grep --op=touch x",
    "git diff HEAD --output=x", "git branch --list --no-list x", "git branch --list --no-l -D x"])
def test_a_gated_run_runs_no_other_command(line: str) -> None:
    assert judged(Path("/srv"), "run_command", CommandLine=line, BypassSandbox=True)["decision"] == "deny"


@pytest.mark.parametrize("line, words", [
    (r"git grep -F 'heron $(id) | x'", ["git", "grep", "-F", "heron $(id) | x"]), ("git grep -F '|'", ["git", "grep", "-F", "|"]),
    ("git grep $(touch made)", ["git", "grep", "$(touch", "made)"]), ("git grep heron;touch made", ["git", "grep", "heron;touch", "made"]),
    ("git grep `touch made`", ["git", "grep", "`touch", "made`"]), ("git grep heron\ntouch made", ["git", "grep", "heron", "touch", "made"])])
def test_a_listed_command_runs_in_the_tree_with_the_callers_home_and_its_words_taken_literally(line: str, words: list[str]) -> None:
    """agy runs under an empty home, where git finds none of the caller's config."""
    allowed = judged(Path("/srv/a b"), "run_command", CommandLine=line)["overwrite"]
    assert shlex.split(allowed["CommandLine"]) == ["cd", "/srv/a b/tree", "&&", "HOME=/home/max", *words]
    bare_words = [word for word in shlex.split(allowed["CommandLine"], posix=False) if word[0] != "'"]
    assert not set("$`;|\n") & set("".join(bare_words)), "what a shell would act on is quoted"
    assert allowed["BypassSandbox"] is True, "agy's sandbox does not reach the tree"
