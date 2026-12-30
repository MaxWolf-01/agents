"""drain/retros: which retros it counts and runs, here and on another machine, with the retro stood in for.
Run: make test, or pytest on this file."""

import fcntl
import json
import os
import shutil
import signal
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from check import bin_module, uv_homes

ROOT = Path(__file__).resolve().parent.parent
retros = bin_module("retros", where=ROOT / "drain")
BROKEN = object()  # a repo whose check fails
STAMP = "2026-10-19T01:30:00Z 2026-10-19T000000Z "


@pytest.fixture
def host(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys):
    """A machine with the workflow retro and the repo retros of dotfiles and yapit. `due` holds why each is due, or what
    its check fails with; `ends` how its run ends; `ran` and `logged` what was started, and `job` answers `job call`."""
    host = SimpleNamespace(due={}, ends={}, ran=[], logged=[], calls=[], job=None, home=tmp_path)
    (tmp_path / "list").write_text(f"# the repos\n~/.dotfiles   # one\n\n{tmp_path}/yapit\n")

    def run(command: list[str], **_: object) -> SimpleNamespace:
        if command[0] == str(retros.JOB):
            host.calls.append(command)
            code, out, err = host.job
            return SimpleNamespace(returncode=code, stdout=out, stderr=err)
        if command[0] == "run-log":
            host.logged.append(command[1:])
            return SimpleNamespace(returncode=0)
        assert command[2:] == ["--after-merges", "10", "--check"]
        said = host.due.get(Path(command[1]).name)
        if said is BROKEN:
            return SimpleNamespace(returncode=1, stdout="", stderr=f"no trunk in {command[1]}\n")
        why = {"due": bool(said), "starts": bool(said) and "held" not in said, "why": said or "4 of 10 merges"}
        return SimpleNamespace(returncode=0, stdout=json.dumps(why) + "\n", stderr="")

    class Popen:
        def __init__(self, command: list[str], env: dict, **_: object):
            host.ran.append((command[1:], env))
            self.returncode, self.said = host.ends.get(Path(command[1]).name, (0, f"{STAMP}committed 1a2b3c4\n"))

        def communicate(self) -> tuple[str, None]:
            return self.said, None

    monkeypatch.setattr(retros, "subprocess", SimpleNamespace(run=run, Popen=Popen, PIPE=-1, STDOUT=-2, DEVNULL=-3))
    monkeypatch.setattr(retros, "signal", SimpleNamespace(signal=lambda *_: None, SIGTERM=signal.SIGTERM))
    monkeypatch.setattr(retros, "LOCK", tmp_path / "data/lock")
    monkeypatch.setattr(retros, "REPO", tmp_path / "agents")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("DRAIN_ASIDE", raising=False)

    def call(**which: object) -> tuple[object, list[dict]]:
        code: object = 0
        try:
            retros.main(retros.Args(tmp_path / "list", Path("run-log"), "claude/personal", **which))
        except SystemExit as e:
            code = e.code
        return code, [json.loads(line) for line in capsys.readouterr().out.splitlines()]

    host.call = call
    return host


def test_each_due_retro_is_counted_with_why_and_one_whose_check_fails_is_named(host) -> None:
    host.due = {"agents": "the 14-day backstop", "yapit": "12 merges", ".dotfiles": BROKEN}
    assert host.call(left=True) == (0, [{"new": 2, "backfill": 0, "waiting": [
        "the workflow retro: the 14-day backstop", f"whether the retro of dotfiles is due is not known: no trunk in {host.home}/.dotfiles",
        "the retro of yapit: 12 merges"]}])
    host.due = {"yapit": "due (12 merges), but held until Friday"}
    assert host.call(left=True) == (0, [{"new": 0, "backfill": 0, "waiting": ["the retro of yapit: due (12 merges), but held until Friday"]}])


def test_one_runs_the_first_that_is_due_on_the_users_own_login_and_logs_its_page(host) -> None:
    host.due = {"agents": BROKEN, ".dotfiles": "12 merges", "yapit": "11 merges"}
    assert host.call(one=True, unprompted=[Path("/w")]) == (0, [{"item": "dotfiles", "title": "the retro of dotfiles"}] * 2)
    [(command, env)] = host.ran
    assert command == [f"{host.home}/.dotfiles", "--after-merges", "10", "--unprompted", "/w"]
    assert env["CLAUDE_ACCOUNT_SWITCH"] == "ignore" and env["PATH"].startswith(f"{host.home}/.nix-profile/bin:")
    assert host.logged == [["repo-retro-dotfiles", "ok", "--reason", "committed 1a2b3c4", "--page", f"{host.home}/.dotfiles/agent/retro/report.html"]]


def test_a_retro_that_fails_is_a_failed_item_with_its_last_words(host) -> None:
    host.due, host.ends = {"agents": "12 merges"}, {"agents": (1, f"{STAMP}started: x\n{STAMP}failed: lens-pass exited 1\n\n")}
    assert host.call(one=True) == (1, [{"item": "agents", "title": "the workflow retro"},
                                       {"item": "agents", "title": "the workflow retro", "error": "failed: lens-pass exited 1"}])
    assert host.logged == [["workflow-retro", "fail", "--reason", "failed: lens-pass exited 1"]]
    host.ends = {"agents": (1, "no earlier run of this retro: pass --since\n")}
    assert host.call(one=True)[1][-1]["error"] == "no earlier run of this retro: pass --since"
    host.ends = {"agents": (137, "")}
    assert host.call(one=True)[1][-1]["error"] == "the retro exited 137 and printed nothing"


def test_nothing_is_left_where_none_is_due_or_the_due_one_is_set_aside(host, monkeypatch: pytest.MonkeyPatch) -> None:
    assert host.call(one=True) == (3, []) and host.call(left=True)[1][0]["new"] == 0
    host.due = {"yapit": "12 merges"}
    monkeypatch.setenv("DRAIN_ASIDE", '["yapit"]')
    assert host.call(one=True) == (3, []) and host.call(left=True)[1][0]["new"] == 0
    monkeypatch.setenv("DRAIN_ASIDE", "[]")
    host.ends = {"yapit": (3, f"{STAMP}skipped: held\n")}  # another started it since
    assert host.call(one=True)[0] == 3 and host.logged == []


def test_one_retro_runs_at_a_time(host) -> None:
    host.due = {"yapit": "12 merges"}
    host.call(left=True)
    with retros.LOCK.open() as other:
        fcntl.flock(other, fcntl.LOCK_EX)
        assert host.call(one=True) == (3, []) and host.ran == []
        assert host.call(left=True) == (0, [{"new": 0, "backfill": 0, "waiting": ["a retro runs, and one runs at a time", "the retro of yapit: 12 merges"]}])


def test_a_call_is_a_count_or_a_run(host) -> None:
    assert host.call()[0] == host.call(left=True, one=True)[0] == "retros: --left or --one"


@pytest.mark.parametrize(("job", "code", "printed"), [
    ((0, 'started\n{"item": "a", "title": "t"}\n{"item": "a", "title": "t"}\n', ""), 0, [{"item": "a", "title": "t"}]),
    ((1, '{"item": "a", "title": "t", "error": "it broke"}\n', "job: x"), "it broke", [{"item": "a", "title": "t", "error": "it broke"}]),
    ((4, '{"item": "a", "title": "t"}\n', "job: died"), "it ended without a word, as there went down", [{"item": "a", "title": "t"}]),
    ((3, "", ""), 3, []),
    ((64, "", "job: retros is still running"), 3, []),
    ((69, "", "job: there is out of reach"), 3, []),
])
def test_how_a_retro_on_another_machine_ended(host, monkeypatch: pytest.MonkeyPatch, job: tuple, code: object, printed: list) -> None:
    monkeypatch.setattr(Path, "home", lambda: ROOT.parent)
    host.job = job
    assert host.call(one=True, on="there", unprompted=[Path("/w")]) == (code, printed)
    assert host.ran == []
    [command] = host.calls
    assert command[command.index("env") + 1:] == ["DRAIN_ASIDE=[]", f"{ROOT.name}/drain/retros", "--one", "--budget", "claude/personal",
                                                  "--repos", f"{host.home}/list", "--run-log", "run-log", "--unprompted", "/w"]


def test_a_count_on_another_machine_is_its_own_or_says_that_it_does_not_answer(host, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Path, "home", lambda: ROOT.parent)
    count = {"new": 1, "backfill": 0, "waiting": ["the workflow retro: due"]}
    host.job = (0, json.dumps(count), "")
    assert host.call(left=True, on="there") == (0, [count])
    host.job = (69, "", "job: there is out of reach")
    assert host.call(left=True, on="there") == (4, [])
    host.job = (64, "", "job: no machine 'there'")
    assert host.call(left=True, on="there") == ("retros: job: no machine 'there'", [])
    host.job = (0, "job retros-left is still running after 100s", "")
    assert host.call(left=True, on="there") == ("retros: no count from there", [])


def test_a_repo_outside_the_home_directory_has_no_place_on_another_machine(host) -> None:
    assert "is not under the home directory" in str(host.call(left=True, on="there")[0])


@pytest.fixture
def machines(tmp_path: Path):
    """Two homes with this repo in each, `ssh` from the one to the other, and a retro there that says when it is under way and goes on until `go` is written, or a stop."""
    here, away = tmp_path / "here", tmp_path / "away"
    for home in (here, away):
        (home / "tmux").mkdir(parents=True)
        (home / ".local/bin").mkdir(parents=True)
    shutil.copytree(ROOT / "drain", here / "agents/drain")
    shutil.copytree(ROOT / "mx", here / "agents/mx", ignore=shutil.ignore_patterns("node_modules", "__pycache__"))
    (away / "agents").symlink_to(here / "agents")
    for name in ("go", "under-way"):
        os.mkfifo(tmp_path / name)
    retro = here / "agents/mx/bin/retro"
    retro.unlink()
    retro.write_text(f"""#!/usr/bin/env bash
yapit=$([ "$(basename "$1")" = yapit ] && echo true || echo false)
case " $* " in *" --check "*) echo '{{"due": '$yapit', "starts": '$yapit', "why": "12 merges"}}'; exit ;; esac

trap 'echo "{STAMP}stopped: SIGTERM"; exit 143' TERM
echo x > {tmp_path}/under-way
cat {tmp_path}/go > /dev/null & wait $!
echo "{STAMP}committed 1a2b3c4"
""")
    retro.chmod(0o755)
    (tmp_path / "list").write_text(f"{tmp_path}/yapit\n")
    base = {**os.environ, **uv_homes(), "MACHINES_FILE": str(tmp_path / "machines.json"), "RUN_LOG_DIR": str(tmp_path / "runs"), "SHELL": "/bin/sh"}
    for name in ("TMUX", "TMUX_PANE", "JOB_TMUX_SOCKET", "JOB_STATE_DIR", "XDG_DATA_HOME", "DRAIN_ASIDE"):
        base.pop(name, None)
    env = lambda home, at: {**base, "HOME": str(home), "TMUX_TMPDIR": str(home / "tmux"), "MX_MACHINE": at}
    (tmp_path / "machines.json").write_text(json.dumps([{"name": "away.invalid", "workers": [{"user": "max"}]}, {"name": "here.invalid", "workers": [{"user": "max"}]}]))
    (away / ".local/bin/job").symlink_to(here / "agents/mx/bin/job")
    (tmp_path / "bin").mkdir()
    ssh = tmp_path / "bin/ssh"
    # What it starts there is in a session of its own, so a signal to the group of what asked ends the line and not the other end.
    ssh.write_text(f"#!{sys.executable}\nimport os, subprocess, sys\nenv = {env(away, 'max@away.invalid')!r}\n"
                   f"if os.path.exists({str(tmp_path / 'down')!r}): sys.exit(255)\n"
                   f"sys.exit(subprocess.run(['sh', '-c', sys.argv[-1]], cwd={str(away)!r}, env=env, start_new_session=True).returncode)\n")
    ssh.chmod(0o755)
    mine = env(here, "max@here.invalid") | {"PATH": f"{tmp_path}/bin:{os.environ['PATH']}"}
    subprocess.run(["tmux", "-f", "/dev/null", "new-session", "-d", "-s", "server", "sleep", "infinity"], env=env(away, ""), check=True)

    def start(which: str) -> subprocess.Popen:
        return subprocess.Popen([here / "agents/drain/retros", "--on", "away.invalid", "--repos", tmp_path / "list", "--run-log", ROOT / "tests/fake-run-log",
                                 which, "--budget", "claude/personal"], env=mine, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)

    yield SimpleNamespace(start=start, home=tmp_path, logged=lambda: [json.loads(line) for line in (tmp_path / "runs/repo-retro-yapit.jsonl").read_text().splitlines()])
    subprocess.run(["tmux", "kill-server"], env=env(away, ""), check=True)


@pytest.mark.full_path
@pytest.mark.starts_process
def test_a_retro_runs_on_another_machine_and_a_stop_here_ends_it_there(machines, awaited) -> None:
    count, _ = (left := machines.start("--left")).communicate(timeout=120)
    assert (left.returncode, json.loads(count)) == (0, {"new": 1, "backfill": 0, "waiting": ["the retro of yapit: 12 merges"]})

    one = machines.start("--one")
    (machines.home / "under-way").read_text()
    assert json.loads(machines.start("--left").communicate(timeout=120)[0])["waiting"][0] == "a retro runs, and one runs at a time"
    assert machines.start("--one").wait(120) == 3
    (machines.home / "go").write_text("")
    said, error = one.communicate(timeout=120)
    assert (one.returncode, json.loads(said)) == (0, {"item": "yapit", "title": "the retro of yapit"}), error
    assert [(e["outcome"], e["reason"]) for e in machines.logged()] == [("ok", "committed 1a2b3c4")]

    one = machines.start("--one")
    (machines.home / "under-way").read_text()
    os.killpg(one.pid, signal.SIGTERM)  # as the drain stops an item, which has 10 seconds from then on
    one.wait(10)
    awaited("bin/retro")
    awaited("drain/retros")
    assert [(e["outcome"], e["reason"]) for e in machines.logged()][1:] == [("fail", "stopped: SIGTERM")]

    one = machines.start("--one")
    (machines.home / "under-way").read_text()
    subprocess.run(["pkill", "-KILL", "-f", f"^[^ ]*python[^ ]* [^ ]*agents/drain/retros --one --budget claude/personal --repos {machines.home}/list"], check=True)
    assert one.wait(120) not in (0, 3), "its end is not known, which is a failure"
    assert json.loads(machines.start("--left").communicate(timeout=120)[0])["waiting"][0] == "a retro runs, and one runs at a time"
    (machines.home / "go").write_text("")
    awaited("bin/retro")

    (machines.home / "down").touch()
    assert "does not answer" in machines.start("--left").communicate(timeout=120)[1]
