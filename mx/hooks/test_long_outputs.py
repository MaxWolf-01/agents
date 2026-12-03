"""long_outputs.py, run as Claude Code runs it after a Bash call: the hook JSON on stdin, the output that replaces the
call's on stdout. The full-path checks at the end drive a real `claude -p` running this checkout's mx plugin, and read
the result text the agent got."""

import json
import os
import shlex
import shutil
import subprocess
from pathlib import Path

import pytest
from long_calls import SOURCED
from plugin_session import claude_p, unspawned

HOOK = Path(__file__).resolve().parent / "long_outputs.py"
CALL_ID = "toolu_01Rhm2YHm8jdrVEHJPmGnoVr"
# `seq 1 3000`: 13,893 characters, each line its own number, so a head and a tail say where they were cut from.
LONG = "".join(f"{n}\n" for n in range(1, 3001))
# `seq 1 2000`: 8,893 characters.
SHORT = "".join(f"{n}\n" for n in range(1, 2001))


def after(command: str, stdout: str, tmp_path: Path, **response) -> dict | None:
    """The tool output the hook gives the agent in place of this call's, or None where it leaves the call's as it is."""
    call = {"hook_event_name": "PostToolUse", "tool_name": "Bash", "tool_use_id": CALL_ID,
            "transcript_path": str(tmp_path / "project" / "a-session.jsonl"), "tool_input": {"command": command},
            "tool_response": {"stdout": stdout, "stderr": "", "interrupted": False, "isImage": False,
                              "noOutputExpected": False} | response}
    ran = subprocess.run([HOOK], input=json.dumps(call), capture_output=True, text=True, timeout=60, check=True)
    return json.loads(ran.stdout)["hookSpecificOutput"]["updatedToolOutput"] if ran.stdout.strip() else None


def test_output_past_10k_comes_back_as_its_head_its_tail_and_the_file_holding_all_of_it(tmp_path: Path) -> None:
    given = after("make test", LONG, tmp_path)
    lines = given["stdout"].splitlines()
    assert lines[0] == "1" and lines[-1] == "3000", "it opens on the output's first line and closes on its last"
    assert len(given["stdout"]) < 5_000
    path = Path(next(line for line in lines if "the whole output is in" in line).split(" is in ")[1].rstrip(" …]"))
    assert path.read_text() == LONG
    assert path.parent == tmp_path / "project" / "a-session" / "tool-results", "beside Claude Code's own saved outputs"
    assert {k: v for k, v in given.items() if k != "stdout"} == {"stderr": "", "interrupted": False, "isImage": False,
                                                                 "noOutputExpected": False}


def test_stderr_counts_toward_the_output_and_is_in_its_file(tmp_path: Path) -> None:
    given = after("make test", SHORT, tmp_path, stderr="make: *** [test] Error 1")
    assert given is None
    given = after("make test", LONG, tmp_path, stderr="make: *** [test] Error 1")
    assert given["stdout"].endswith("3000\nmake: *** [test] Error 1")
    assert given["stderr"] == ""


@pytest.mark.parametrize("command", ["make test", "cat notes.md | head -c 20000"])
def test_output_up_to_10k_lands_inline(command: str, tmp_path: Path) -> None:
    assert after(command, SHORT, tmp_path) is None
    assert after(command, "x" * 10_000, tmp_path) is None
    assert after(command, "x" * 10_001, tmp_path) is not None


@pytest.mark.parametrize("command", ["cat mx/hooks/long_calls.py", "cat 'a file.md'", "sed -n '1,400p' notes.md",
                                     "sed -n 120,\\$p notes.md", "sed -n '$p' notes.md"])
def test_a_call_that_prints_one_file_lands_inline_up_to_30k(command: str, tmp_path: Path) -> None:
    assert after(command, "x" * 30_000, tmp_path) is None


@pytest.mark.parametrize("command", ["cat a.md b.md", "cat notes.md | grep x", "cat notes.md; ls", "cat -A notes.md",
                                     "sed -n '1,400p' a.md b.md", "sed -n 's/a/b/p' notes.md", "sed '1,4d' notes.md",
                                     "cat notes.md > copy.md && cat copy.md", "cat 'unclosed"])
def test_a_call_doing_more_than_printing_one_file_is_cut_at_10k(command: str, tmp_path: Path) -> None:
    assert after(command, LONG, tmp_path) is not None


def test_a_call_long_calls_ran_under_job_is_judged_by_the_command_as_the_agent_wrote_it(tmp_path: Path) -> None:
    def under_job(command: str) -> str:
        return f". {shlex.quote(str(SOURCED))} make-mGnoVr {shlex.quote(command)}"
    assert after(under_job("cat notes.md"), "x" * 20_000, tmp_path) is None
    still_running = LONG + "job make-mGnoVr is still running after 30s: `job log make-mGnoVr` reads its output\n"
    given = after(under_job("make test"), still_running, tmp_path)
    assert given["stdout"].endswith("is still running after 30s: `job log make-mGnoVr` reads its output\n")


def test_output_claude_code_saved_past_30k_comes_back_as_its_head_and_tail_from_that_file(tmp_path: Path) -> None:
    whole = "".join(f"{n}\n" for n in range(1, 8001))
    (tmp_path / "saved.txt").write_text(whole)
    for command in ("make test", "cat notes.md"):
        given = after(command, whole[:30_000], tmp_path, persistedOutputPath=str(tmp_path / "saved.txt"),
                      persistedOutputSize=len(whole))
        assert given["stdout"].splitlines()[-1] == "8000"
        assert f"the whole output is in {tmp_path / 'saved.txt'} …]" in given["stdout"]
        assert "persistedOutputPath" not in given and "persistedOutputSize" not in given


def test_an_image_is_left_as_it_is(tmp_path: Path) -> None:
    assert after("cat plot.png", "x" * 20_000, tmp_path, isImage=True) is None


# --- with a real claude

def result_text(results: list[tuple[int, str]], at: int) -> str:
    content = json.loads(results[at][1])
    return content if isinstance(content, str) else "".join(part.get("text", "") for part in content)


@pytest.mark.full_path
def test_a_real_call_over_10k_returns_head_tail_and_file_and_one_under_it_or_printing_a_file_lands_whole(
        tmp_path: Path) -> None:
    (tmp_path / "numbers.txt").write_text(LONG)
    _, results = claude_p(
        "Run exactly these three Bash commands, each as its own call, and no other command: `seq 1 3000`, "
        "`seq 1 2000`, `cat numbers.txt`. Then reply with one line.", unspawned(dict(os.environ)) | {"MX_SPAWNED": "1"},
        tmp_path)
    assert len(results) == 3, results
    over, under, printed = (result_text(results, at) for at in range(3))
    assert over.startswith("1\n2\n") and over.rstrip().endswith("2999\n3000") and len(over) < 5_000, over
    assert Path(over.split("the whole output is in ")[1].split(" …]")[0]).read_text() == LONG.rstrip("\n"), \
        "the file holds the output as Claude Code took it, its last newline stripped"
    assert under.strip() == SHORT.strip()
    assert printed.strip() == LONG.strip()


@pytest.mark.full_path
@pytest.mark.skipif(not shutil.which("job") or "job call" not in subprocess.run(
    ["job", "--help"], capture_output=True, text=True).stdout, reason="needs a `job` on PATH that has `call`")
def test_a_real_call_that_came_back_through_job_call_is_cut_the_same(tmp_path: Path) -> None:
    env = unspawned(dict(os.environ)) | {"JOB_STATE_DIR": str(tmp_path / "jobs")}
    (tmp_path / "numbers.txt").write_text(LONG)
    lines, results = claude_p(
        "Run exactly these two Bash commands, each as its own call, and no other command: `seq 1 3000`, "
        "`cat numbers.txt`. Then reply with one line.", env, tmp_path)
    assert sum("long_calls_sourced.sh" in line for line in lines) >= 2, "both calls ran under `job call`"
    over, printed = (result_text(results, at) for at in range(2))
    assert over.startswith("1\n2\n") and "the whole output is in " in over and len(over) < 5_000, over
    assert printed.strip() == LONG.strip()
