"""A job waits on max from its asks to his answers: the mark in its meta, which the hub draws, and its notification are
up between the two and at no other time.

A stand-in `notify` records what it is told, a stand-in `ssh` holds the terminal raw, and a stand-in `sudo` holds
pam_u2f's file open while "the key" waits. Where it matters what ssh forwards, ssh and its server are the real ones.
max is a tmux client attached in a pane, whose keys are typed into its terminal.
"""

import json
import os
import shutil
import signal
import socket
import subprocess
import tempfile
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

JOB = Path(__file__).resolve().parents[2] / "mx/bin/job"
HOST = socket.gethostname()
SSH = Path(shutil.which("ssh") or "ssh").resolve()
SSHD = next((d for d in (SSH.with_name("sshd"), Path("/usr/sbin/sshd")) if d.exists()), None)
HOLDS = 2  # seconds for which a state that nothing should end is watched

pytestmark = [pytest.mark.full_path, pytest.mark.skipif(not (shutil.which("tmux") and shutil.which("perl")), reason="needs tmux and perl")]


def needs_sshd(check: Callable) -> Callable:
    """Outside the namespace (`user_systemd`, pytest.ini): in one, sshd ends the connection as it hands out a terminal."""
    return pytest.mark.user_systemd(pytest.mark.skipif(not SSHD, reason="needs sshd")(check))


def until[T](what: str, look: Callable[[], T], within: float = 15) -> T:
    """The first true answer of `look`. What is looked at tells nobody of a change: a pane, a file another process writes."""
    end = time.monotonic() + within
    while not (seen := look()):
        assert time.monotonic() < end, f"not within {within} s: {what}"
        time.sleep(0.05)
    return seen


def said(given: dict[str, str]) -> list[str]:
    return [given["summary"], f"{given['host']}: {given['command']}"]


class Desk:
    """A tmux server, a job directory and the client max sits at."""

    def __init__(self, at: Path) -> None:
        self.at, self.jobs, self.told = at, at / "jobs", at / "notified"
        self.servers: list[subprocess.Popen] = []
        bin = at / "bin"
        for d in (bin, self.jobs, at / "tmux"):
            d.mkdir()
        self.told.touch()
        (at / "touch-file").touch()
        perl = shutil.which("perl")
        for name, script in {
            "notify": f'open my $f, ">>", "{self.told}"; print $f join("\\0", @ARGV), "\\n";',
            # sudo <go> <command>...: the key is touched, or gives up, once <go> is there.
            "sudo": f'my $go = "{at}/" . shift; $0 = "sudo @ARGV"; open my $f, "<", $ENV{{JOB_TOUCH_FILE}} or die;'
                    " select undef, undef, undef, 0.05 until -e $go; close $f; exec @ARGV;",
            # ssh <host> <go>: ends once <go> is there.
            "ssh": f'system "stty raw -echo < /dev/tty"; select undef, undef, undef, 0.05 until -e "{at}/$ARGV[1]"; system "stty sane < /dev/tty";',
        }.items():
            (bin / name).write_text(f"#!{perl}\n{script}\n")
            (bin / name).chmod(0o755)
        strange = ("TMUX", "TMUX_PANE", "JOB_TMUX_SOCKET", "MX_ORIGIN_SESSION")
        self.env = {k: v for k, v in os.environ.items() if k not in strange} | {
            "PATH": f"{bin}:{os.environ['PATH']}", "TMUX_TMPDIR": str(at / "tmux"), "JOB_STATE_DIR": str(self.jobs),
            "JOB_TOUCH_FILE": str(at / "touch-file"), "SHELL": shutil.which("bash") or ""}
        self.tmux("new-session", "-d", "-s", "home")
        self.server = self.tmux("display-message", "-p", "#{pid}")
        self.tmux("new-session", "-d", "-s", "max", "-x", "120", "-y", "30", "env -u TMUX tmux attach -t home")
        self.client = self.tmux("display-message", "-p", "-t", "=max:", "#{pane_tty}")
        until("a client attaches", lambda: self.client in self.tmux("list-clients", "-F", "#{client_name}").splitlines())

    def ran(self, *command: str) -> subprocess.CompletedProcess:
        return subprocess.run(command, env=self.env, capture_output=True, text=True, timeout=60, check=False)

    def tmux(self, *args: str) -> str:
        return self.ran("tmux", *args).stdout.strip()

    def job(self, *args: str) -> subprocess.CompletedProcess:
        return self.ran(str(JOB), *args)

    def run(self, name: str, script: str, *flags: str) -> None:
        """A --tty job of a bash script, in which `when <go>` waits for a file; max has its session open."""
        when = f'when() {{ until [ -e "{self.at}/$1" ]; do sleep 0.05; done; }}; '
        assert self.job("run", name, "--tty", *flags, "--", "bash", "-c", when + script).returncode == 0
        self.looks(f"job-{name}")

    def serve(self, remote: str) -> str:
        """An ssh server of this user's own, as host pc, and a forwarded agent's socket; gives the ssh -t command that runs
        the script <remote> there. ssh asks whether to trust the host where `known` is not there."""
        for key in ("host", "user"):
            subprocess.run([SSH.with_name("ssh-keygen"), "-q", "-t", "ed25519", "-N", "", "-f", self.at / key], check=True)
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            self.port = port = free.getsockname()[1]
        (self.at / "sshd").write_text(f"ListenAddress 127.0.0.1:{port}\nHostKey {self.at}/host\nAuthorizedKeysFile {self.at}/user.pub\nStrictModes no\nPidFile none\n")
        (self.at / "ssh").write_text(
            f"Host pc\nHostName 127.0.0.1\nPort {port}\nIdentityFile {self.at}/user\nIdentitiesOnly yes\n"
            f"UserKnownHostsFile {self.at}/known\nStrictHostKeyChecking ask\nForwardAgent $FORWARDED\nLogLevel ERROR\n")
        (self.at / "known").write_text(f"[127.0.0.1]:{port} {(self.at / 'host.pub').read_text()}")
        (self.at / "remote").write_text(f'when() {{ until [ -e "{self.at}/$1" ]; do sleep 0.05; done; }}; {remote}')
        serving = [[SSHD, "-D", "-f", self.at / "sshd"], *([SSH.with_name("ssh-agent"), "-D", "-a", self.at / agent] for agent in ("agent", "everyday"))]
        self.servers = [subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) for command in serving]
        until("the agents serve", lambda: (self.at / "agent").exists() and (self.at / "everyday").exists())
        return f"{SSH} -F {self.at}/ssh -t pc bash {self.at}/remote"

    def looks(self, session: str) -> None:
        self.tmux("switch-client", "-c", self.client, "-t", f"={session}")

    def types(self, *keys: str) -> None:
        for key in keys:  # one at a time: a tmux before 3.8 takes a burst for a paste, which passes its key tables by
            self.tmux("send-keys", "-t", "=max:", key)
            time.sleep(0.05)

    def go(self, name: str) -> None:
        (self.at / name).touch()

    def meta(self, name: str, key: str) -> str:
        return next(line.removeprefix(f"{key}=") for line in (self.jobs / name / "meta").read_text().splitlines() if line.startswith(f"{key}="))

    def waits(self, name: str) -> bool:
        return bool(self.meta(name, "waits"))

    def logged(self, name: str, text: str) -> None:
        until(f"{name} says {text!r}", lambda: text in (self.jobs / name / "log").read_text())

    def told_of(self) -> list[tuple[str, str, dict[str, str]]]:
        """Each call of `notify` so far: its verb, its key and what it was given, the last word as `summary`."""
        calls = []
        for line in self.told.read_text().splitlines():
            verb, key, *rest = line.split("\0")
            given, words = {}, iter(rest)
            for word in words:
                given |= {word[2:]: "yes"} if word in ("--touch", "--start") else {word[2:]: next(words)} if word.startswith("--") else {"summary": word}
            calls.append((verb, key, given))
        return calls

    def raised(self) -> list[list[str]]:
        """What the user is told by each ask so far: its summary, and where which command asks."""
        return [said(given) for verb, _, given in self.told_of() if verb == "raise"]

    def up(self) -> dict[str, str] | None:
        """What the one ask that is up was given."""
        up = {}
        for verb, key, given in self.told_of():
            up.pop(key, None)
            if verb == "raise":
                up[key] = given
        assert len(up) <= 1, up
        return next(iter(up.values()), None)

    def shown(self) -> list[str] | None:
        """What the user is told by the one ask that is up."""
        return said(up) if (up := self.up()) else None

    def begins(self, name: str, why: str) -> None:
        try:
            until(f"{name} waits: {why}", lambda: self.waits(name) and self.shown())
        except AssertionError as late:
            # A command stopped (T) with no `waits` is an ask the runner lost, and not a slow host.
            sid = os.getsid(int(self.meta(name, "pid")))
            processes = self.ran("ps", "-s", str(sid), "-o", "pid,ppid,pgid,stat,args").stdout
            raise AssertionError(f"{late}\n{(self.jobs / name / 'meta').read_text()}\n{processes}") from None

    def ends(self, name: str, why: str) -> None:
        until(f"{name} waits no more: {why}", lambda: not self.waits(name) and not self.shown())

    def stays(self, name: str, waiting: bool) -> None:
        before = self.told.read_text()
        time.sleep(HOLDS)
        assert (self.waits(name), bool(self.shown())) == (waiting, waiting)
        assert self.told.read_text() == before


@pytest.fixture
def desk(awaited: Callable[..., None]) -> Iterator[Desk]:
    at = Path(tempfile.mkdtemp(prefix="asks."))  # tmp_path is too deep for tmux's socket
    desk = Desk(at)
    yield desk
    for server in desk.servers:
        server.terminate()
        server.wait()
    for name in desk.jobs.iterdir():
        desk.job("rm", name.name)
    os.kill(int(desk.server), 15)  # by its pid: a host may refuse a bare kill-server
    awaited(within=20)
    shutil.rmtree(at)


@pytest.mark.starts_process
def test_a_job_waits_only_from_each_ask_to_its_answer(desk: Desk) -> None:
    desk.tmux("bind-key", "-n", "M-x", "set-option", "-g", "@bound", "yes")
    desk.run("build", 'echo building; when ask; read -r -s -p "password: " a; echo; echo "got ${#a}"; when again; read -r -p "reboot? " b; echo "said $b"; when end')
    desk.logged("build", "building")
    assert (desk.waits("build"), desk.raised()) == (False, [])
    desk.go("ask")
    desk.begins("build", "it asks for a password")
    summary, body = desk.shown()
    assert summary == "job-build waits for you"
    assert body.startswith(f"{HOST}: bash -c ")
    assert [j["waits"] for j in json.loads(desk.job("running", "--json").stdout)] == [desk.meta("build", "waits")]

    desk.looks("home")
    desk.looks("job-build")
    desk.types("M-x", "s", "e", "c")
    assert desk.tmux("show-options", "-gv", "@bound") == "yes", "max's own bindings work in the job's session"
    desk.tmux("copy-mode", "-t", "=job-build:")
    desk.types("Enter")
    desk.tmux("send-keys", "-t", "=job-build:", "-X", "cancel")
    desk.stays("build", waiting=True)

    desk.types("Enter")
    desk.ends("build", "Enter")
    desk.logged("build", "got 3")
    desk.stays("build", waiting=False)
    desk.go("again")
    desk.begins("build", "its second prompt")
    desk.types("y", "Enter")
    desk.ends("build", "Enter")
    desk.logged("build", "said y")
    assert len(desk.raised()) == 2
    desk.go("end")
    assert desk.job("wait", "build", "--deadline", "10").returncode == 0
    assert (desk.jobs / "build/log").read_text().replace("\r", "").splitlines() == ["building", "password: ", "got 3", "reboot? y", "said y"]


@pytest.mark.starts_process
def test_prompts_in_a_row_are_an_ask_each(desk: Desk) -> None:
    desk.run("plain", 'read -r -p "first " a; read -r -p "second " b; echo "$a$b"; read -r -s -p "new: " c; read -r -s -p "retype: " d; echo "$c$d"; when never')
    for nth, (prompt, key) in enumerate((("first", "f"), ("second", "s"), ("new:", "n"), ("retype:", "r")), 1):
        desk.logged("plain", prompt)
        until(f"max is told of {prompt}", lambda nth=nth: len(desk.raised()) == nth)
        desk.begins("plain", prompt)
        desk.types(key, "Enter")
    desk.logged("plain", "nr")
    desk.ends("plain", "the last answer")
    assert len(desk.raised()) == 4


@pytest.mark.starts_process
def test_a_wrong_password_ends_the_ask_until_sudo_asks_again(desk: Desk) -> None:
    desk.run("wrong", 'for n in 1 2; do stty -echo < /dev/tty; read -r -p "[sudo] password: " a; stty echo < /dev/tty; echo; [ "$a" = r ] && break; when refused; echo Sorry; done; echo in; when never')
    desk.begins("wrong", "sudo asks")
    desk.types("w", "Enter")
    desk.ends("wrong", "Enter, though the password is wrong")
    desk.go("refused")
    desk.begins("wrong", "sudo asks again")
    desk.types("r", "Enter")
    desk.ends("wrong", "the right password")
    desk.logged("wrong", "in")


@pytest.mark.starts_process
def test_a_local_sudo_waits_for_a_touch(desk: Desk) -> None:
    desk.job("run", "bystander", "--", "sleep", "300")
    desk.run("apt", 'when ask; sudo touched true; echo in; when again; sudo gave-up true; read -r -s -p "password: " a; echo got; when never')
    assert not desk.waits("apt")
    desk.go("ask")
    desk.begins("apt", "its sudo waits for a touch")
    assert desk.shown() == ["job-apt waits for you", f"{HOST}: sudo true"]
    assert not desk.waits("bystander"), "the touch is not for another job"
    desk.go("touched")
    desk.ends("apt", "the touch")
    assert len(desk.raised()) == 1
    desk.go("again")
    desk.begins("apt", "a touch again")
    desk.go("gave-up")
    desk.logged("apt", "password:")
    desk.stays("apt", waiting=True)
    assert desk.meta("apt", "asks") == "typed"
    desk.types("p", "Enter")
    desk.ends("apt", "Enter")


@pytest.mark.starts_process
def test_an_ask_names_the_job_and_the_session_that_asks(desk: Desk) -> None:
    """A call learns its session only once an ask has it return, so what is up then is told of again, named."""
    who = desk.at / "bin/session-message"
    who.write_text(f'#!/bin/sh\n[ "$1" = address ] || exit 0\nuntil [ -e "{desk.at}/known" ]; do sleep 0.05; done\necho k7m4\necho its-address\n')
    who.chmod(0o755)
    called = desk.job("call", "apt", "--within", "20", "--", "sudo", "touched", "true")
    assert "waits for a touch" in called.stdout
    assert {k: desk.up().get(k) for k in ("job", "tmux", "touch", "session")} == {"job": "apt", "tmux": "job-apt", "touch": "yes", "session": None}
    desk.go("known")
    until("the ask names the session", lambda: (desk.up() or {}).get("session") == "k7m4")
    assert desk.shown() == ["job-apt waits for you", f"{HOST}: sudo true"]
    desk.go("touched")
    desk.ends("apt", "the touch")
    desk.run("typed", "read -r a")
    desk.begins("typed", "it asks")
    assert (desk.up()["session"], "touch" in desk.up()) == ("k7m4", False)


@pytest.mark.starts_process
def test_a_call_that_learns_its_session_at_once_names_it(desk: Desk) -> None:
    who = desk.at / "bin/session-message"
    who.write_text('#!/bin/sh\n[ "$1" = address ] && echo k7m4 && echo its-address\nexit 0\n')
    who.chmod(0o755)
    desk.job("call", "apt", "--within", "20", "--", "sudo", "touched", "true")
    until("the ask names the session", lambda: (desk.up() or {}).get("session") == "k7m4")
    desk.go("touched")
    desk.ends("apt", "the touch")


@pytest.mark.starts_process
def test_an_ask_names_the_session_another_machine_tells_of(desk: Desk) -> None:
    """What `call --on` starts finds no session where it runs, and is told of one once the call has returned."""
    who = desk.at / "bin/session-message"
    who.write_text('#!/bin/sh\n[ "$1" = address ] && [ -n "$MX_ASKED_BY" ] && echo k7m4 && echo its-address\nexit 0\n')
    who.chmod(0o755)
    desk.job("run", "apt", "--", "sudo", "touched", "true")
    desk.begins("apt", "sudo asks for a touch")
    assert "session" not in desk.up()
    desk.ran("env", "MX_ASKED_BY=x", str(JOB), "__tell", "apt")
    assert desk.up().get("session") == "k7m4"
    desk.go("touched")
    desk.ends("apt", "the touch")


@pytest.mark.starts_process
def test_a_session_known_after_the_answer_brings_no_ask_back(desk: Desk) -> None:
    who = desk.at / "bin/session-message"
    who.write_text(f'#!/bin/sh\n[ "$1" = address ] || exit 0\nuntil [ -e "{desk.at}/known" ]; do sleep 0.05; done\necho k7m4\necho its-address\n')
    who.chmod(0o755)
    desk.job("call", "apt", "--within", "20", "--", "sudo", "touched", "sleep", "30")
    desk.go("touched")
    desk.ends("apt", "the touch")
    desk.go("known")
    until("the session is known", lambda: desk.meta("apt", "session") == "k7m4")
    desk.stays("apt", waiting=False)
    assert len(desk.raised()) == 1


@pytest.mark.starts_process
def test_a_call_whose_sudo_waits_for_a_touch_returns_saying_so(desk: Desk) -> None:
    said = desk.job("call", "apt", "--within", "20", "--", "sudo", "never", "true")
    assert (said.returncode, said.stdout.startswith("job apt waits for a touch of the user's security key: ")) == (0, True), said.stdout


@pytest.mark.starts_process
def test_a_deploy_shows_one_notification_at_a_time(desk: Desk) -> None:
    """Its touches are told by `job touch`, as ssh-sk-askpass tells those another host asks for."""
    desk.run("deploy", 'for n in 1 2 3; do ssh pc done-$n; echo "switched $n"; done; read -r -p "reboot? " a; echo "said $a"; when never')
    for n in (1, 2, 3):
        ssh = until(f"ssh {n}", lambda n=n: desk.ran("pgrep", "-f", f"{desk.at}/bin/ssh pc done-{n}$").stdout.strip())
        desk.begins("deploy", "ssh -t takes the terminal")
        assert desk.job("touch", "waits", ssh, "pc").stdout == "deploy\n"
        summary, body = desk.shown()
        assert summary == "job-deploy waits for you"
        assert body.startswith("pc: ") and body.endswith(f"/ssh pc done-{n}")
        if n == 1:
            desk.types("Enter")
            desk.stays("deploy", waiting=True)
        desk.job("touch", "made", "deploy")
        assert not desk.waits("deploy")
        assert not desk.shown()
        if n < 3:
            desk.go(f"done-{n}")
            desk.logged("deploy", f"switched {n}")
    desk.job("touch", "waits", ssh, "pc")
    desk.job("touch", "missed", "deploy")
    assert desk.waits("deploy"), "the host asks for the password next, in an ssh that holds the terminal"
    desk.types("p", "Enter")
    desk.ends("deploy", "Enter")
    desk.go("done-3")
    desk.logged("deploy", "reboot?")
    desk.begins("deploy", "a prompt of its own, its ssh's ended")
    desk.types("y", "Enter")
    desk.ends("deploy", "Enter")


@needs_sshd
@pytest.mark.starts_process
def test_an_ssh_whose_agent_tells_of_its_asks_waits_only_at_those(desk: Desk) -> None:
    """What the agent's askpass tells stands in for a sudo there, and `read` for its password."""
    ssh = desk.serve('echo compiling; when ask; for n in 1 2; do read -r -s -p "password: " a; echo "got $n"; done; when touched; echo switched; when over')
    (desk.at / "agent.tells-job").touch()
    desk.run("deploy", f'export FORWARDED={desk.at}/agent SSH_AUTH_SOCK={desk.at}/everyday; {ssh}; read -r -p "reboot? " a; when never')
    desk.logged("deploy", "compiling")
    desk.stays("deploy", waiting=False)
    assert desk.raised() == []
    pid = desk.ran("pgrep", "-f", f"^{SSH} -F {desk.at}/ssh").stdout.strip()

    assert desk.job("touch", "absent", pid, "pc").stdout == "deploy\n"
    assert (desk.waits("deploy"), desk.shown()[1].startswith("pc: ")) == (True, True)
    desk.go("ask")
    desk.logged("deploy", "password:")
    desk.types("w", "Enter")
    desk.ends("deploy", "Enter, though the password is wrong")
    desk.logged("deploy", "got 1")
    desk.job("touch", "absent", pid, "pc")
    desk.begins("deploy", "sudo asks again")
    desk.types("r", "Enter")
    desk.ends("deploy", "the right password")
    desk.logged("deploy", "got 2")
    desk.stays("deploy", waiting=False)

    desk.job("touch", "waits", pid, "pc")
    assert desk.waits("deploy")
    desk.job("touch", "made", "deploy")
    desk.go("touched")
    desk.logged("deploy", "switched")
    desk.stays("deploy", waiting=False)
    assert len(desk.raised()) == 3
    desk.go("over")
    desk.begins("deploy", "a prompt of its own, its ssh's ended")


@needs_sshd
@pytest.mark.starts_process
@pytest.mark.parametrize("how", ["through a proxy", "with a ControlPath nothing is at"])
def test_such_an_ssh_is_known_however_it_connects(desk: Desk, how: str) -> None:
    ssh = desk.serve(f'[ -e "{desk.at}/second" ] || {{ touch "{desk.at}/second"; exit; }}; echo compiling; when over')
    (desk.at / "agent.tells-job").touch()
    if how == "through a proxy":
        direct = f"{SSH} -F {desk.at}/ssh -o ProxyCommand=none -o ForwardAgent=no -o ForwardAgent=/dev/null"
        ssh = ssh.replace(" -t ", f" -o 'ProxyCommand={direct} -W 127.0.0.1:{desk.port} pc' -t ")
    else:
        ssh = ssh.replace(" -t ", f" -o ControlPath={desk.at}/%n -t ")
    desk.run("deploy", f"export FORWARDED={desk.at}/agent SSH_AUTH_SOCK={desk.at}/everyday; {ssh}; {ssh}; when never")
    desk.logged("deploy", "compiling")
    desk.stays("deploy", waiting=False)
    assert desk.raised() == []


@needs_sshd
@pytest.mark.starts_process
def test_what_such_an_ssh_asks_itself_is_an_ask(desk: Desk) -> None:
    ssh = desk.serve("echo compiling; when over")
    (desk.at / "agent.tells-job").touch()
    (desk.at / "known").unlink()
    subprocess.run([SSH.with_name("ssh-keygen"), "-q", "-p", "-P", "", "-N", "hunter", "-f", desk.at / "user"], check=True, stdout=subprocess.DEVNULL)
    desk.run("deploy", f"export FORWARDED={desk.at}/agent SSH_AUTH_SOCK={desk.at}/everyday; {ssh}")
    desk.begins("deploy", "ssh asks whether to trust the host")
    desk.types("y", "e", "s", "Enter")
    desk.logged("deploy", "Enter passphrase")
    desk.begins("deploy", "ssh asks for its key's passphrase")
    desk.types(*"hunter", "Enter")
    desk.logged("deploy", "compiling")
    desk.ends("deploy", "ssh has its answer")
    desk.stays("deploy", waiting=False)


@needs_sshd
@pytest.mark.starts_process
@pytest.mark.parametrize("why", ["forwards nothing", "its agent tells nobody", "its agent has ended", "shares a connection",
                                 "has no agent of its own", "logs in with no agent"])
def test_an_ssh_of_whose_asks_nothing_tells_waits_from_its_start(desk: Desk, why: str) -> None:
    ssh = desk.serve("echo compiling; when over")
    if why != "its agent tells nobody":
        (desk.at / "agent.tells-job").touch()
    if why == "its agent has ended":
        desk.servers[1].kill()
        desk.servers[1].wait()
    if why == "shares a connection":
        desk.servers.append(subprocess.Popen([SSH, "-F", desk.at / "ssh", "-MNS", desk.at / "shared", "pc"]))
        until("the shared connection is up", (desk.at / "shared").exists)
        ssh = ssh.replace(" -t ", f" -o ControlPath={desk.at}/shared -t ")
    if why == "logs in with no agent":
        ssh = ssh.replace(" -t ", " -o IdentityAgent=none -t ")
    forwarded = "" if why == "forwards nothing" else f"FORWARDED={desk.at}/agent"
    everyday = "" if why == "has no agent of its own" else f"SSH_AUTH_SOCK={desk.at}/everyday"
    desk.run("deploy", f"unset SSH_AUTH_SOCK; export {forwarded} {everyday}; {ssh}; when never")
    desk.logged("deploy", "compiling")
    desk.begins("deploy", why)
    desk.stays("deploy", waiting=True)
    desk.go("over")
    desk.ends("deploy", "its ssh ended")


@pytest.mark.starts_process
def test_a_notification_going_up_as_the_job_ends_goes_with_it(desk: Desk) -> None:
    notify = desk.at / "bin/notify"
    notify.write_text(notify.read_text() + f'close $f; select undef, undef, undef, 0.05 while $ARGV[0] eq "raise" && -e "{desk.at}/busy";\n')
    desk.run("cut", 'trap "exit 3" TERM; read -r -s -p "a " a; read -r -s -p "b " b')
    desk.begins("cut", "its first prompt")
    desk.go("busy")
    desk.types("x", "Enter")
    until("max is being told of the second", lambda: len(desk.raised()) == 2)
    stopped = desk.job("stop", "cut")
    assert (stopped.returncode, (desk.jobs / "cut/status").read_text().split()[0]) == (0, "exit=3")
    assert not desk.shown()


@pytest.mark.starts_process
def test_an_answer_typed_while_the_mark_goes_up_is_one(desk: Desk) -> None:
    notify = desk.at / "bin/notify"
    notify.write_text(notify.read_text() + 'close $f; select undef, undef, undef, 0.05 until $ARGV[0] ne "raise" || -e "' + f'{desk.at}/told";\n')
    desk.run("early", 'read -r -p "first " a; echo "got $a"; when again; read -r -p "second " b; when never')
    until("max is being told", desk.shown)
    desk.types("x", "Enter")
    desk.go("told")
    desk.logged("early", "got x")
    desk.ends("early", "Enter")
    desk.go("again")
    desk.begins("early", "its second prompt")


@pytest.mark.starts_process
def test_a_job_starts_at_once_where_no_touch_can_be_seen(desk: Desk) -> None:
    (desk.at / "touch-file").chmod(0)
    began = time.monotonic()
    assert desk.job("call", "blind", "--", "true").returncode == 0
    assert time.monotonic() - began < 4


@pytest.mark.starts_process
def test_a_stop_after_an_answered_prompt_lasts(desk: Desk) -> None:
    desk.run("stopped", 'read -r -p "go on? " a; echo on; when never')
    desk.begins("stopped", "it asks")
    desk.types("y", "Enter")
    desk.logged("stopped", "on")
    desk.ends("stopped", "Enter")
    time.sleep(1)  # the runner takes the terminal back meanwhile, which nothing tells of
    command = desk.ran("pgrep", "-P", desk.meta("stopped", "pid"), "-f", "go on").stdout.split()[0]
    os.kill(int(command), signal.SIGSTOP)
    time.sleep(0.5)
    assert desk.ran("ps", "-o", "state=", "-p", command).stdout.strip() == "T"
    os.kill(int(command), signal.SIGCONT)


@pytest.mark.starts_process
def test_nothing_of_a_killed_runner_waits_on(desk: Desk) -> None:
    desk.run("killed", "read -r a")
    desk.begins("killed", "it asks")
    runner = desk.meta("killed", "pid")
    session = desk.ran("ps", "-o", "sid=", "-p", runner).stdout.strip()
    own = lambda: desk.ran("pgrep", "-s", session, "-f", "__exec killed$").stdout.split()
    assert set(own()) > {runner}
    os.kill(int(runner), signal.SIGKILL)
    until("the runner's own processes end", lambda: not own())


@pytest.mark.starts_process
def test_an_ssh_that_asks_nothing_leaves_no_mark_behind(desk: Desk) -> None:
    desk.run("quiet", "ssh pc over; echo on; when never")
    desk.begins("quiet", "ssh -t takes the terminal")
    desk.go("over")
    desk.logged("quiet", "on")
    desk.ends("quiet", "its ssh ended, with no Enter")


@pytest.mark.starts_process
def test_a_touch_is_the_nearest_job_s(desk: Desk) -> None:
    desk.job("run", "a-outer", "--", str(JOB), "call", "inner", "--", "sleep", "300")
    asking = until("the inner job's sleep", lambda: (desk.jobs / "inner/meta").exists() and desk.ran("pgrep", "-P", desk.meta("inner", "pid"), "-x", "sleep").stdout.strip())
    assert desk.job("touch", "waits", asking, "pc").stdout == "inner\n"
    assert not desk.waits("a-outer")


@pytest.mark.starts_process
def test_a_touch_is_the_job_s_that_started_what_asks(desk: Desk) -> None:
    desk.job("run", "timer", "--", "sleep", "300")
    asking = until("the job's sleep", lambda: desk.ran("pgrep", "-P", desk.meta("timer", "pid"), "-x", "sleep").stdout.strip())
    outside = desk.job("touch", "waits", str(os.getpid()), "pc")
    assert (outside.returncode, outside.stdout, desk.raised()) == (1, "", [])
    desk.job("touch", "waits", asking, "pc")
    assert desk.shown() == ["job-timer waits for you", "pc: sleep 300"]
    desk.job("touch", "missed", "timer")
    assert not desk.waits("timer"), "it holds no terminal, so no password is asked for"
    assert (desk.job("touch", "absent", asking, "pc").returncode, desk.waits("timer")) == (1, False)


@pytest.mark.starts_process
@pytest.mark.parametrize("start", ["the button", "Enter"])
def test_a_job_that_asks_first_runs_once_max_starts_it(desk: Desk, start: str) -> None:
    desk.run("switch", 'echo built; when asks; sudo touched true; read -r -p "sure? " a; echo "said $a"', "--ask-first")
    desk.begins("switch", "it asks for its start")
    assert (desk.up()["job"], desk.up()["start"], desk.meta("switch", "asks")) == ("switch", "yes", "start")
    assert desk.shown()[1].startswith(f"{HOST}: bash -c ")
    desk.stays("switch", waiting=True)
    assert (desk.jobs / "switch/log").read_text() == "", "nothing of it ran"

    if start == "Enter":
        desk.types("Enter")
    else:
        assert desk.job("start", "switch").returncode == 0
    desk.logged("switch", "built")
    desk.ends("switch", start)
    desk.stays("switch", waiting=False)
    again = desk.job("start", "switch")
    assert (again.returncode, again.stderr) == (64, "job: switch waits for no start\n")

    desk.go("asks")
    desk.begins("switch", "its sudo waits for a touch")
    assert ("start" in desk.up(), "touch" in desk.up()) == (False, True)
    desk.go("touched")
    desk.logged("switch", "sure?")
    desk.begins("switch", "its question")
    desk.types("y", "Enter")
    assert desk.job("wait", "switch", "--deadline", "10").returncode == 0
    assert (desk.jobs / "switch/log").read_text().replace("\r", "").splitlines() == ["built", "sure? y", "said y"]


@pytest.mark.starts_process
@pytest.mark.parametrize("ended, code", [("stop", 143), ("Ctrl-C", 130)])
def test_a_job_ended_before_its_start_never_runs(desk: Desk, ended: str, code: int) -> None:
    desk.run("switch", f"touch {desk.at}/ran", "--ask-first")
    desk.begins("switch", "it asks for its start")
    if ended == "stop":
        desk.job("stop", "switch")
    else:
        desk.types("C-c")
    assert desk.job("wait", "switch", "--deadline", "10").returncode == 1
    assert (desk.jobs / "switch/status").read_text().startswith(f"exit={code} ")
    assert "never ran" in (desk.jobs / "switch/log").read_text()
    desk.ends("switch", ended)
    assert not (desk.at / "ran").exists()


@pytest.mark.starts_process
def test_a_job_stopped_before_it_could_ask_for_its_start_ends(desk: Desk) -> None:
    who = desk.at / "bin/session-message"
    who.write_text(f'#!/bin/sh\n[ "$1" = address ] || exit 0\ntouch {desk.at}/asked\nsleep 3\n')
    who.chmod(0o755)
    # `job run` waits for that answer too.
    with subprocess.Popen([JOB, "run", "switch", "--ask-first", "--", "touch", desk.at / "ran"], env=desk.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL):
        until("who asks is looked up", lambda: (desk.at / "asked").exists())
        assert desk.job("stop", "switch").returncode == 0
    assert (desk.raised(), (desk.at / "ran").exists()) == ([], False)
