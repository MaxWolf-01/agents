"""What `install` puts into a home, called as functions, and the command itself, beside a stand-in claude and agy that keep the
plugins they are told to install and a repo that stands in for GitHub. Run: pytest test_install.py
"""

import json
import os
import shlex
import shutil
import subprocess
from pathlib import Path

import pytest

import forked
import unfinished_service
from base_harness import ADAPTERS, mx_installed, plugin_updates
from installing import Failed

INSTALL = Path(__file__).resolve().parent / "install"
REPO = INSTALL.parents[2]
GITHUB = "https://github.com/MaxWolf-01/agents.git"

# Claude Code's plugin commands as 2.1.354 answers them: a plugin comes from the marketplace as it was last fetched,
# `update` refuses one that is not there, and `list` names built-in and projects' plugins beside the user's. Its state
# is ~/.claude.json, or in CLAUDE_CONFIG_DIR where that is set.
CLAUDE = """#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
pinned = os.environ.get("CLAUDE_CONFIG_DIR")
home = Path(pinned or Path.home() / ".claude")
(home if pinned else Path.home()).mkdir(parents=True, exist_ok=True)
state = (home if pinned else Path.home()) / ".claude.json"
state.exists() or state.touch()
at, fetched, args = home / "plugins/installed_plugins.json", home / "plugins/marketplace", sys.argv[2:]
has = json.loads(at.read_text()) if at.is_file() else {}
if " ".join(args) in os.environ.get("CLAUDE_FAILS", "").split(","):
    sys.exit("claude: refused")
if args[0] == "list":
    others = [{"id": "x@builtin", "scope": "user", "version": "?"}, {"id": "theirs@project", "scope": "project", "version": "1"}]
    print(json.dumps([{"id": i, "scope": "user", "version": v, "installPath": f"{home}/plugins/{v}"} for i, v in has.items()] + others))
    sys.exit()
print("claude says", *args)
if args[:2] == ["marketplace", "add"]:
    fetched.parent.mkdir(parents=True, exist_ok=True)
    fetched.touch()
elif args[0] == "marketplace":
    fetched.write_text(os.environ["PUBLISHED"])
else:
    if (args[1] in has) != (args[0] == "update") or not fetched.is_file():
        sys.exit(f"claude: cannot {' '.join(args)}")
    version = fetched.read_text() if args[1].startswith("mx@") else "2"
    if has.get(args[1]) != version:
        at.write_text(json.dumps(has | {args[1]: version}))
"""
AGY = """#!/bin/sh
[ "$1 $2" = "plugin install" ] || exit 2
echo "agy says $*"
[ -z "${AGY_DOES_NOTHING:-}" ] || exit 0
mkdir -p "$HOME/.gemini/config/plugins/mx"
cp -r "$3/." "$HOME/.gemini/config/plugins/mx"
"""
# Notes what it is asked, and refuses what SYSTEMCTL_FAILS says.
SYSTEMCTL = """#!/bin/sh
echo "$*" >> "$HOME/systemctl.log"
[ "$2" != "${SYSTEMCTL_FAILS:-}" ]
"""


MANIFESTS = {".claude": "mx/.claude-plugin/plugin.json", ".gemini": "mx/.antigravity-plugin/plugin.json"}
MX = "mx@MaxWolf-01"


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A home that has the checkout and nothing else, on a PATH that holds no program."""
    at = tmp_path / "home"
    (at / "repos/github/MaxWolf-01").mkdir(parents=True)
    (at / "repos/github/MaxWolf-01/agents").symlink_to(REPO)
    (tmp_path / "bin").mkdir()
    for variable in [name for name in os.environ if name.startswith(("CLAUDE", "XDG_STATE"))]:
        monkeypatch.delenv(variable)
    monkeypatch.setenv("HOME", str(at))
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    return at


def program(at: Path, text: str = "") -> None:
    at.write_text(text)
    at.chmod(0o755)


def leads_to(link: Path) -> Path:
    """The file of this repo that a link in the home leads to."""
    return link.resolve(strict=True).relative_to(REPO)


def files(home: Path) -> dict[str, tuple]:
    """Every file and link of the home's, with what tells one written again from one left alone, less the
    marketplace as Claude Code last fetched it, which it writes at each fetch."""
    return {str(p.relative_to(home)): (p.lstat().st_ino, p.lstat().st_mtime_ns, os.readlink(p) if p.is_symlink() else "")
            for p in home.rglob("*") if p.name != "marketplace" and (p.is_symlink() or p.is_file())}


# ---- what is put in place ----------------------------------------------------

CORE = "@~/repos/github/MaxWolf-01/agents/claude/CLAUDE.md"
Claude, Agy, Pi = (ADAPTERS[name].Install for name in ("claude", "agy", "pi"))


def imports(home: Path, profile: str = ".claude") -> list[str]:
    return (home / profile / "CLAUDE.md").read_text().splitlines()


def test_a_fresh_home_gets_claude_codes_instructions_and_settings(home: Path) -> None:
    assert Claude().place() == home / ".claude"
    assert imports(home) == [CORE]
    for name in ("settings.json", "commands", "mcp.json", "output-styles/max.md"):
        assert leads_to(home / ".claude" / name) == Path("claude") / name


def test_a_fresh_home_gets_agys_instructions_and_status_line(home: Path) -> None:
    Agy().place()
    placed = {"AGENTS.md": "AGENTS.md", "rules/mx-answering.md": "answering.md", "rules/mx-permissions.md": "permissions.md", "rules/mx-tools.md": "tools.md"}
    assert {at: leads_to(home / ".gemini/config" / at) for at in placed} == {at: Path("agy") / name for at, name in placed.items()}
    script = json.loads((home / ".gemini/antigravity-cli/settings.json").read_text())["statusLine"]["command"]
    assert leads_to(home / script.removeprefix("~/")) == Path("agy/statusline.sh")


def test_a_fresh_home_gets_pis_instructions_and_its_extensions(home: Path) -> None:
    assert Pi().run() == {} and ADAPTERS["pi"].mx_in(home / ".pi/agent") is None
    assert leads_to(home / ".pi/agent/AGENTS.md") == Path("base-harness/AGENTS.md")
    assert leads_to(home / ".pi/agent/APPEND_SYSTEM.md") == Path("base-harness/PERMISSIONS.md")
    assert leads_to(home / ".pi/agent/extensions/mx-job.ts") == Path("mx/adapters/pi/job.ts")
    assert leads_to(home / ".pi/agent/extensions/mx-session.ts") == Path("mx/adapters/pi/session.ts")


def test_what_is_in_place_is_not_written_again(home: Path) -> None:
    (home / "private.md").touch()
    (home / "skills/mine").mkdir(parents=True)

    def place() -> dict[str, tuple]:
        Claude(also=(Path("~/private.md"),), skills=(Path("~/skills"),)).place()
        Claude(profile="work").place()
        Agy(also=(Path("~/private.md"),)).place()
        Pi(also=(Path("~/private.md"),)).run()
        return files(home)

    assert place() == place()


def test_a_profile_imports_what_it_imported_before_and_files_of_its_own(home: Path, capsys: pytest.CaptureFixture) -> None:
    (home / "private.md").touch()
    (home / ".claude").mkdir()
    old = home / "old.md"
    old.write_text("linked here before\n")
    (home / ".claude/CLAUDE.md").symlink_to(old)
    Claude(also=(Path("~/private.md"),)).place()
    assert "no longer links to ~/old.md" in capsys.readouterr().err
    Claude().place()
    assert imports(home) == [CORE, "@~/private.md"]
    assert old.read_text() == "linked here before\n"
    Claude(profile="work").place()
    assert imports(home, ".claude-work") == [CORE]
    assert not (home / ".claude-work/mcp.json").exists()


def test_a_profile_imports_a_file_whose_name_holds_a_space(home: Path) -> None:
    """Claude Code ends an import at a space with no backslash before it."""
    (home / "a second.md").touch()
    for _ in range(2):
        Claude(also=(home / "a second.md",)).place()
    assert imports(home) == [CORE, r"@~/a\ second.md"]


def hooked(home: Path) -> dict:
    return json.loads((home / ".gemini/config/hooks.json").read_text())


def test_agy_runs_a_hook_for_each_file_given_beside_the_users_own(home: Path) -> None:
    own = {"mine": {"Stop": [{"command": "true"}]}}
    (home / ".gemini/config").mkdir(parents=True)
    (home / ".gemini/config/hooks.json").write_text(json.dumps(own))
    for name in ("one.md", "a second.md"):
        (home / name).touch()
        Agy(also=(home / name,)).place()
    Agy().place()
    assert hooked(home).keys() == {"mine", "also ~/one.md", "also ~/a second.md"} and hooked(home)["mine"] == own["mine"]
    for event in ("SessionStart", "PreInvocation"):  # the second for a compaction
        [run] = hooked(home)["also ~/a second.md"][event]
        assert shlex.split(run["command"])[-1] == str(home / "a second.md")


@pytest.mark.full_path
@pytest.mark.starts_process
def test_agys_hook_gives_the_file_to_the_session_and_not_to_its_subagent(home: Path, uv_directories: dict[str, str], monkeypatch: pytest.MonkeyPatch) -> None:
    (home / "private.md").write_text("the lamp is Ada's\n")
    Agy(also=(home / "private.md",)).place()
    monkeypatch.setenv("PATH", ":".join({str(Path(at).parent) for at in TOOLS.values()} | {str(Path(UV).parent)}))
    [run] = hooked(home)["also ~/private.md"]["SessionStart"]

    def said(conversation: str) -> str:
        event = {"hookEventName": "SessionStart", "conversationId": conversation, "rootConversationId": "session", "transcriptPath": "", "cwd": str(home)}
        return subprocess.run(["sh", "-c", run["command"]], input=json.dumps(event), env=os.environ | uv_directories, capture_output=True, text=True, check=True).stdout

    assert "the lamp is Ada's" in said("session")
    assert said("a subagent") == ""


def test_agy_hooks_that_are_not_json_are_left_as_they_are(home: Path) -> None:
    (home / "private.md").touch()
    at = home / ".gemini/config/hooks.json"
    at.parent.mkdir(parents=True)
    at.write_text("{broken")
    with pytest.raises(Failed, match="hooks.json is not JSON"):
        Agy(also=(home / "private.md",)).place()
    assert at.read_text() == "{broken"


def test_pi_lists_each_file_given_for_its_extension(home: Path) -> None:
    for name in ("one.md", "two.md"):
        (home / name).touch()
        Pi(also=(home / name,)).run()
    Pi().run()
    assert (home / ".pi/agent/mx-also.txt").read_text() == "~/one.md\n~/two.md\n"
    assert leads_to(home / ".pi/agent/extensions/mx-also.ts") == Path("mx/adapters/pi/pi_also.ts")


def test_each_skill_of_a_directory_is_linked_into_the_profile(home: Path) -> None:
    (home / "skills/mine").mkdir(parents=True)
    (home / "skills/README.md").touch()
    (home / "skills/.git").mkdir()  # linked, it would make the profile's own skills directory that repo
    Claude(skills=(Path("~/skills"),)).place()
    linked = home / ".claude/skills"
    assert [p.name for p in linked.iterdir()] == ["mine"]
    assert (linked / "mine").readlink() == home / "skills/mine"


@pytest.mark.parametrize("install, option", [(Claude, "also"), (Claude, "skills"), (Agy, "also"), (Pi, "also")])
def test_a_path_that_is_not_there_changes_nothing(home: Path, install: type, option: str) -> None:
    before = files(home)
    with pytest.raises(Failed, match="~/typo"):
        install(**{option: (Path("~/typo"),)}).run()
    assert files(home) == before


def test_a_file_of_the_users_own_is_kept_where_a_link_takes_its_place(home: Path) -> None:
    (home / ".claude").mkdir()
    (home / ".claude/settings.json").write_text('{"theme": "mine"}')
    Claude().place()
    kept = list((home / ".local/state/mx/replaced").glob("*/settings.json"))
    assert [p.read_text() for p in kept] == ['{"theme": "mine"}']


@pytest.mark.parametrize("line", [None, True, {"command": "theirs.sh", "padding": 1}])
def test_agys_other_settings_stay(line: object) -> None:
    theirs = {"toolPermission": "always-proceed"} | ({"statusLine": line} if line else {})
    settings = json.loads(ADAPTERS["agy"].with_status_line(json.dumps(theirs), "~/ours.sh"))
    assert settings == {"toolPermission": "always-proceed", "statusLine": {"command": "~/ours.sh"} | ({"padding": 1} if isinstance(line, dict) else {})}


def test_agy_settings_that_draw_the_line_already_stay_as_agy_wrote_them() -> None:
    written = '{"statusLine":{"command":"~/ours.sh","padding":1}}'
    assert ADAPTERS["agy"].with_status_line(written, "~/ours.sh") == written


def test_agys_settings_keep_the_permissions_of_their_file(home: Path) -> None:
    at = home / ".gemini/antigravity-cli/settings.json"
    at.parent.mkdir(parents=True)
    at.write_text("{}")
    at.chmod(0o640)
    Agy().place()
    assert "statusLine" in at.read_text() and at.stat().st_mode & 0o777 == 0o640


def test_agys_settings_kept_elsewhere_stay_a_link_where_they_draw_the_line(home: Path) -> None:
    at = home / ".gemini/antigravity-cli/settings.json"
    Agy().place()
    at.symlink_to(at.rename(home / "kept.json"))
    Agy().place()
    assert at.readlink() == home / "kept.json"


@pytest.mark.parametrize("text", ["{broken", ""])
def test_agy_settings_that_are_not_json_are_left_as_they_are(home: Path, text: str) -> None:
    at = home / ".gemini/antigravity-cli/settings.json"
    at.parent.mkdir(parents=True)
    at.write_text(text)
    with pytest.raises(Failed, match="settings.json is not JSON"):
        Agy().place()
    assert at.read_text() == text


def test_a_machine_without_the_checkout_says_how_to_get_it(home: Path) -> None:
    (home / "repos/github/MaxWolf-01/agents").unlink()
    with pytest.raises(Failed, match="git clone"):
        Pi().run()


# ---- the plugins -------------------------------------------------------------


def test_the_plugin_goes_where_a_base_harness_is_on_path_or_has_plugins(home: Path) -> None:
    (home / ".gemini").mkdir()  # Gemini CLI's too
    (home / ".claude-old").mkdir()
    assert plugin_updates() == {}
    for name in ("claude", "agy"):
        program(home.parent / "bin" / name)
    assert list(plugin_updates()) == [home / ".claude", home / ".gemini"]
    assert list(plugin_updates(("agy",))) == [home / ".gemini"]
    for name in ("claude", "agy"):
        (home.parent / "bin" / name).unlink()
    (home / ".gemini/config/plugins/mx").mkdir(parents=True)
    for profile in (".claude", ".claude-work"):
        (home / profile / "plugins").mkdir(parents=True)
        (home / profile / "plugins/installed_plugins.json").touch()
    assert list(plugin_updates()) == [home / ".claude", home / ".claude-work", home / ".gemini"]


def test_every_plugin_enabled_or_there_is_brought_up_to_date() -> None:
    settings = {"extraKnownMarketplaces": {"a": {"source": {"source": "github", "repo": "a/a"}}, "b": {"source": {"source": "git", "url": "https://b"}}},
                "enabledPlugins": {"on@a": True, "had@a": True, "off@b": False}}
    assert ADAPTERS["claude"].plugin_steps(settings, {"had@a", "theirs@c"}) == [
        ("marketplace", "add", "a/a"), ("marketplace", "add", "https://b"), ("marketplace", "update"),
        ("update", "had@a"), ("install", "on@a"), ("update", "theirs@c")]


class Machine:
    """A home with the stand-in base harnesses on PATH, and the mx published on the stand-in for GitHub."""

    def __init__(self, home: Path):
        self.home, self.github, self.bin = home, home.parent / "github.git", home.parent / "bin"
        for tool, at in TOOLS.items():
            (self.bin / tool).symlink_to(at)
        program(self.bin / "claude", CLAUDE)
        program(self.bin / "agy", AGY)
        (self.github / "refs").mkdir(parents=True)
        (self.github / "objects").mkdir()
        (self.github / "HEAD").write_text("ref: refs/heads/master\n")

    def publish(self, version: str, *manifests: str) -> None:
        """One commit that holds nothing but the manifests, all of them unless named."""
        text = json.dumps({"name": "mx", "version": version})
        held = "".join(f"M 644 inline {at}\ndata {len(text)}\n{text}\n" for at in manifests or MANIFESTS.values())
        subprocess.run([TOOLS["git"], "--git-dir", self.github, "fast-import", "--quiet", "--force"], check=True, text=True,
                       input=f"commit refs/heads/master\ncommitter x <x> 0 +0000\ndata 0\n{held}\n")

    def has(self, version: str) -> None:
        """Both base harnesses, and a profile of Claude Code's, have the mx of that version."""
        for profile in (".claude", ".claude-work"):
            (self.home / profile / "plugins").mkdir(parents=True)
            (self.home / profile / "plugins/installed_plugins.json").write_text(json.dumps({MX: version}))
        at = self.home / ".gemini/config/plugins" / MANIFESTS[".gemini"]
        at.parent.mkdir(parents=True)
        at.write_text(json.dumps({"version": version}))

    def install(self, *arguments: str, claudes: str = "1.0.2", **env: str) -> subprocess.CompletedProcess:
        """`claudes` is the version of mx Claude Code's marketplace has."""
        env |= {"PUBLISHED": claudes, "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": f"url.{self.github}.insteadOf", "GIT_CONFIG_VALUE_0": GITHUB}
        return forked.run([INSTALL, *arguments], env=os.environ | env)

    def plugins(self, home: str) -> dict[str, str]:
        return json.loads((self.home / home / "plugins/installed_plugins.json").read_text())

    def versions(self) -> list[str]:
        gemini = json.loads((self.home / ".gemini/config/plugins" / MANIFESTS[".gemini"]).read_text())["version"]
        return [self.plugins(".claude")[MX], self.plugins(".claude-work")[MX], gemini]


UV = shutil.which("uv")
TOOLS = {tool: shutil.which(tool) for tool in ("git", "python3", "env", "sh", "cp", "mkdir")}


@pytest.fixture
def machine(home: Path) -> Machine:
    return Machine(home)


@pytest.mark.starts_process
def test_the_default_profile_gets_everything_and_never_takes_the_callers_config_dir(machine: Machine) -> None:
    done = machine.install("claude", CLAUDE_CONFIG_DIR=str(machine.home / "elsewhere"))
    assert (done.returncode, done.stdout) == (0, "ok      ~/.claude  mx 1.0.2\n"), done.stderr
    assert imports(machine.home) == [CORE] and machine.plugins(".claude")[MX] == "1.0.2"
    assert not (machine.home / "elsewhere").exists()
    assert not (machine.home / ".claude/.claude.json").exists()


@pytest.mark.starts_process
def test_agy_gets_everything(machine: Machine) -> None:
    machine.publish("1.0.1")
    done = machine.install("agy")
    assert (done.returncode, done.stdout) == (0, "ok      ~/.gemini  mx 1.0.1\n"), done.stderr
    assert (machine.home / ".gemini/config/AGENTS.md").exists() and (machine.home / ".gemini/config/plugins" / MANIFESTS[".gemini"]).exists()


@pytest.mark.starts_process
def test_a_release_reaches_every_home_that_has_the_plugin_and_no_release_writes_nothing(machine: Machine) -> None:
    machine.has("1.0.1")
    (machine.home / ".claude-old").mkdir()
    machine.publish("1.0.1")
    assert machine.install("plugin", claudes="1.0.1").returncode == 0
    before = files(machine.home)
    assert machine.install("plugin", claudes="1.0.1").returncode == 0
    assert files(machine.home) == before
    machine.publish("1.0.2")
    done = machine.install("plugin", "--json")
    assert json.loads(done.stdout) == {"installed": {".claude": "1.0.2", ".claude-work": "1.0.2", ".gemini": "1.0.2"}, "failed": {}}
    assert machine.versions() == ["1.0.2"] * 3


@pytest.mark.starts_process
def test_a_home_whose_update_fails_is_named_and_the_others_are_updated(machine: Machine) -> None:
    machine.has("1.0.1")
    machine.publish("1.0.2")
    done = machine.install("plugin", CLAUDE_FAILS=f"update {MX}")
    assert done.returncode == 1 and "failed  ~/.claude  " in done.stdout and "ok      ~/.gemini  mx 1.0.2\n" in done.stdout
    assert machine.versions() == ["1.0.1", "1.0.1", "1.0.2"]


@pytest.mark.starts_process
def test_a_home_whose_base_harness_is_off_path_fails(machine: Machine) -> None:
    machine.has("1.0.1")
    (machine.bin / "claude").unlink()
    done = machine.install("plugin", "claude", "--json")
    assert done.returncode == 1 and json.loads(done.stdout)["failed"] == dict.fromkeys((".claude", ".claude-work"), "claude is not on PATH")


@pytest.mark.starts_process
def test_a_machine_with_no_base_harness_is_an_error(machine: Machine) -> None:
    (machine.bin / "claude").unlink()
    (machine.bin / "agy").unlink()
    done = machine.install("plugin")
    assert (done.returncode, done.stdout) == (1, "") and "on PATH" in done.stderr


@pytest.mark.starts_process
def test_a_plugin_whose_update_fails_stops_no_other(machine: Machine) -> None:
    plugins = machine.home / ".claude-work/plugins"
    plugins.mkdir(parents=True)
    (plugins / "installed_plugins.json").write_text(json.dumps({"a-first@x": "1", "z-last@x": "1"}))
    done = machine.install("claude", "--profile", "work", CLAUDE_FAILS="update a-first@x")
    assert done.returncode == 1 and "a-first@x" in done.stderr and "theirs@project" not in done.stderr
    assert machine.plugins(".claude-work").items() >= {"a-first@x": "1", MX: "1.0.2", "z-last@x": "2"}.items()


@pytest.mark.starts_process
def test_a_published_mx_agy_cannot_load_is_an_error(machine: Machine) -> None:
    machine.publish("1.0.1", MANIFESTS[".claude"])
    done = machine.install("plugin", "agy")
    assert done.returncode == 1 and "has no .antigravity-plugin/plugin.json" in done.stdout


@pytest.mark.starts_process
def test_an_agy_that_leaves_the_old_plugin_is_an_error(machine: Machine) -> None:
    machine.has("1.0.1")
    machine.publish("1.0.2")
    done = machine.install("plugin", "agy", "--json", AGY_DOES_NOTHING="1")
    assert done.returncode == 1 and "left mx 1.0.1" in json.loads(done.stdout)["failed"][".gemini"]


# ---- the service -------------------------------------------------------------


def with_unfinished(plugin: Path) -> Path:
    (plugin / "bin").mkdir(parents=True)
    program(plugin / "bin/unfinished")
    return plugin


def test_the_service_runs_the_newest_mx_that_has_unfinished(tmp_path: Path) -> None:
    old, new, none = with_unfinished(tmp_path / "old"), with_unfinished(tmp_path / "new"), tmp_path / "none"
    assert unfinished_service.newest([("1.9.3", old), ("1.10.0", new), ("2.0.0", none)]) == ("1.10.0", new)
    assert unfinished_service.newest([("2.0.0", none)]) is None


def test_the_service_moves_with_the_mx_and_starts_anew(home: Path) -> None:
    program(home.parent / "bin/systemctl")
    asked = []
    for version in ("1.0.2", "1.0.3"):
        plugin = with_unfinished(home / version)
        assert unfinished_service.put_in_place([(version, plugin)], ask=lambda *command: asked.append(command[2:])) == {}
        assert f"ExecStart={plugin}/bin/unfinished watch\n" in unit(home)
    assert asked == [("daemon-reload",), ("enable", "--quiet", "unfinished-work.service"), ("restart", "unfinished-work.service")] * 2


def test_a_version_put_in_place_leaves_the_service_the_open_sessions_pages_to_draw(home: Path) -> None:
    program(home.parent / "bin/systemctl")
    plugin, asked = with_unfinished(home / "an mx"), []
    redraws = plugin / "skills/session-page/redraw_pages.py"
    redraws.parent.mkdir(parents=True)
    redraws.touch()
    unfinished_service.put_in_place([("1.0.2", plugin)], ask=lambda *command: asked.append(command))
    [(_, _, name, _, go)] = [command for command in asked if command[0] == plugin / "bin/unfinished"]
    assert "1.0.2" in name and shlex.split(go) == [str(redraws)]


def unit(home: Path) -> str:
    return (home / ".config/systemd/user/unfinished-work.service").read_text()


def test_the_service_follows_an_mx_that_claude_code_put_beside_its_own(home: Path, capsys: pytest.CaptureFixture) -> None:
    old, new, elsewhere = with_unfinished(home / "cache/1.0.9"), with_unfinished(home / "cache/1.0.10"), with_unfinished(home / "checkout/1.0.11")
    unfinished_service.follow("1.0.10", new)
    assert not (home / ".config").exists(), "only `install` puts it in place"
    program(home.parent / "bin/systemctl")
    unfinished_service.put_in_place([("1.0.9", old)], ask=lambda *_: None)

    def refused(*command: str) -> None:
        raise Failed("exited 1")
    for version, plugin in (("1.0.9", old), ("1.0.11", elsewhere)):
        unfinished_service.follow(version, plugin, ask=refused)
    assert f"ExecStart={old}/bin/" in unit(home) and "exited 1" not in capsys.readouterr().err
    unfinished_service.follow("1.0.10", new, ask=refused)
    assert f"ExecStart={new}/bin/" in unit(home) and "exited 1" in capsys.readouterr().err


def test_a_user_whose_services_end_with_the_login_is_told(home: Path, capsys: pytest.CaptureFixture) -> None:
    program(home.parent / "bin/systemctl")
    plugin = with_unfinished(home / "mx")
    for there in (home / "no", home):
        unfinished_service.put_in_place([("1.0.9", plugin)], ask=lambda *_: None, lingers=there)
    assert capsys.readouterr().err.count("enable-linger") == 1


def test_a_service_that_does_not_start_is_a_failure_by_its_name(home: Path) -> None:
    program(home.parent / "bin/systemctl")

    def refused(*command: str) -> None:
        raise Failed("exited 1")
    assert unfinished_service.put_in_place([("1.0.2", with_unfinished(home / "mx"))], ask=refused) == {"unfinished-work.service": "exited 1"}


def test_a_machine_that_cannot_have_the_service_is_told_why(home: Path, capsys: pytest.CaptureFixture) -> None:
    assert unfinished_service.put_in_place([("1.0.2", with_unfinished(home / "mx"))]) == {} and "no systemd here" in capsys.readouterr().err
    program(home.parent / "bin/systemctl")
    assert unfinished_service.put_in_place([("1.0.2", home / "older")]) == {} and "the mx here keeps no unfinished work" in capsys.readouterr().err
    assert not (home / ".config/systemd").exists()


def test_a_home_whose_base_harness_is_gone_keeps_no_other_mx_from_being_found(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def gone(home: Path) -> None:
        raise Failed("claude is not on PATH")
    monkeypatch.setattr(ADAPTERS["claude"], "mx_in", gone)
    (home / ".claude/plugins").mkdir(parents=True)
    (home / ".claude/plugins/installed_plugins.json").touch()
    manifest = home / ".gemini/config/plugins" / MANIFESTS[".gemini"]
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps({"version": "1.0.2"}))
    assert mx_installed() == [("1.0.2", home / ".gemini/config/plugins/mx")]


@pytest.mark.full_path
@pytest.mark.starts_process
def test_an_update_brings_the_service_along(machine: Machine) -> None:
    program(machine.bin / "systemctl", SYSTEMCTL)
    plugin = with_unfinished(machine.home / ".claude/plugins/1.0.2")
    done = machine.install("plugin", "claude", "--json", SYSTEMCTL_FAILS="restart")
    assert f"ExecStart={plugin}/bin/unfinished watch\n" in (machine.home / ".config/systemd/user/unfinished-work.service").read_text()
    assert (machine.home / "systemctl.log").read_text().splitlines()[-1] == "--user restart unfinished-work.service"
    assert done.returncode == 1 and json.loads(done.stdout) == {
        "installed": {".claude": "1.0.2"}, "failed": {"unfinished-work.service": "`systemctl --user restart unfinished-work.service` exited 1"}}
