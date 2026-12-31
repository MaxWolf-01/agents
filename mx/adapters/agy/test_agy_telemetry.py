"""Whether agy's telemetry is on, read off its `/config` screen: a stand-in for tmux draws the screens agy 1.6.2 draws, and
the full-path check opens the real agy on an API key, so with no account. Run: make test, or pytest on this file."""

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

import agy_telemetry
import base_harness

USAGE = (Path(__file__).resolve().parent / "fixtures" / "usage.json").read_text()
BOX = "      ▄▀▀▄        Antigravity CLI 1.6.2\n────\n>{}\n────\n"
CONFIG = BOX.format("") + "Settings\n> Agent Mode                   request review\n  Enable Telemetry             {}\n  Non-Workspace Access         off\n"


class Terminal:
    """tmux with an agy in it that says `values` of the setting, each from its second after `/config` on. The clock runs as it is waited on."""

    def __init__(self, values: dict[float, str], trusts: bool = True) -> None:
        self.values, self.trusts, self.now, self.typed, self.opened, self.told, self.ended = values, trusts, 0.0, "", None, None, False

    def run(self, command: list[str], **_) -> subprocess.CompletedProcess:
        said = command[5:]  # after tmux -f <file> -S <socket>
        match said[0]:
            case "send-keys" if said[-1] == "Enter":
                self.opened = self.now
            case "send-keys":
                self.typed = f" {said[-1]}"
            case "run-shell":
                self.told = self.now
            case "has-session":
                self.ended = self.told is not None and self.now > self.told + 1
        return subprocess.CompletedProcess(command, int(self.ended), self.screen(), "")

    def screen(self) -> str:
        if not self.trusts:
            return "Do you trust this folder?\n"
        if self.opened is None:
            return BOX.format(self.typed)
        return CONFIG.format([value for at, value in self.values.items() if at <= self.now - self.opened][-1])

    def sleep(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture
def reads(own_home: Path, monkeypatch: pytest.MonkeyPatch):
    def reads(terminal: Terminal, usage: str = USAGE) -> bool:
        monkeypatch.setattr(agy_telemetry.shutil, "which", lambda name: name)
        monkeypatch.setattr(agy_telemetry, "reported", lambda: usage)
        monkeypatch.setattr(agy_telemetry, "subprocess", SimpleNamespace(run=terminal.run, SubprocessError=subprocess.SubprocessError))
        monkeypatch.setattr(agy_telemetry, "time", SimpleNamespace(monotonic=lambda: terminal.now, sleep=terminal.sleep))
        try:
            return base_harness.telemetry_on("gemini-4-neon")
        finally:
            assert terminal.ended or terminal.opened is None and terminal.told is None, "the agy it started has ended"

    return reads


@pytest.mark.parametrize(("values", "on"), [
    ({0: "off"}, False), ({0: "off (disabled)"}, False), ({0: "on"}, True),
    ({0: "off", 4: "on"}, True)], ids=["off", "off for a business account", "on", "off until the account's setting is there"])
def test_telemetry_is_what_the_settings_screen_says_once_it_stands(reads, values: dict[float, str], on: bool) -> None:
    assert reads(Terminal(values)) is on


@pytest.mark.parametrize(("terminal", "why"), [
    (Terminal({0: "loading"}), "agy says of Enable Telemetry: loading"),
    (Terminal({0: "off"}, trusts=False), "did not show its input box within 30 s; its last line was: Do you trust this folder?")])
def test_a_screen_that_does_not_say_is_no_answer(reads, terminal: Terminal, why: str) -> None:
    with pytest.raises(base_harness.Unread, match=why.replace("?", r"\?")):
        reads(terminal)


@pytest.mark.parametrize(("usage", "why"), [('{"status": "ERROR"}', "answered ERROR"), ("{}", "a shape mx does not know")])
def test_an_off_of_an_account_that_does_not_answer_is_none(reads, usage: str, why: str) -> None:
    with pytest.raises(base_harness.Unread, match=why):
        reads(Terminal({0: "off"}), usage)


def test_a_tmux_that_gives_no_answer_is_none(reads) -> None:
    terminal = Terminal({0: "off"})
    run = terminal.run

    def hangs(command: list[str], **kwargs) -> subprocess.CompletedProcess:
        if {"new-session", "run-shell", "kill-server"} & set(command):
            raise subprocess.TimeoutExpired(command, 10)
        return run(command, **kwargs)

    terminal.run = hangs
    with pytest.raises(base_harness.Unread, match="could not be opened"):
        reads(terminal)


def test_where_agy_is_missing_or_the_base_harness_has_no_such_setting_there_is_no_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATH", "")
    with pytest.raises(base_harness.Unread, match="agy and tmux not on PATH"):
        base_harness.telemetry_on("gemini-4-neon")
    with pytest.raises(base_harness.Unread, match="cannot read whether claude"):
        base_harness.telemetry_on("opus")


@pytest.mark.full_path
@pytest.mark.starts_process
@pytest.mark.needs("agy")
def test_the_real_agy_without_an_account_gives_no_answer_and_with_one_shows_its_setting_and_keeps_the_users_settings_as_they_were(own_home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    settings = own_home / ".gemini/antigravity-cli"
    (settings / "cache").mkdir(parents=True)
    (settings / "cache/onboarding.json").write_text('{"consumerOnboardingComplete": true, "onboardingComplete": true}')
    (settings / "settings.json").write_text(given := json.dumps({"modelProvider": "gemini"}))
    for name, value in {"GEMINI_API_KEY": "none", "GOOGLE_GEMINI_BASE_URL": "http://127.0.0.1:9"}.items():
        monkeypatch.setenv(name, value)
    with pytest.raises(base_harness.Unread):
        base_harness.telemetry_on("gemini-4-neon")
    monkeypatch.setattr(agy_telemetry, "reported", lambda: USAGE)
    assert base_harness.telemetry_on("gemini-4-neon") is False
    assert (settings / "settings.json").read_text() == given
