"""`install` in a home of its own, beside a stand-in claude and agy that keep the plugins they are told to install, and
a clone of a repo that stands in for GitHub. Run: pytest test_install.py
"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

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
    print(json.dumps([{"id": i, "scope": "user", "version": v} for i, v in has.items()] + others))
    sys.exit()
print("claude says", *args)
if args[:2] == ["marketplace", "add"]:
    fetched.parent.mkdir(parents=True, exist_ok=True)
    fetched.touch()
elif args[0] == "marketplace":
    manifest = Path(os.environ["PUBLISHED"]) / "mx/.claude-plugin/plugin.json"
    fetched.write_text(json.loads(manifest.read_text())["version"])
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


class Machine:
    def __init__(self, tmp: Path):
        self.home, self.github, self.bin = tmp / "home", tmp / "github", tmp / "bin"
        checkout = self.home / "repos/github/MaxWolf-01"
        for directory in (checkout, self.bin, self.github):
            directory.mkdir(parents=True)
        (checkout / "agents").symlink_to(REPO)
        for tool in ("git", "python3", "env", "sh", "cp", "mkdir"):
            (self.bin / tool).symlink_to(shutil.which(tool))
        self.program("claude", CLAUDE)
        self.program("agy", AGY)
        self.git("init", "-q")
        self.publish("1.0.1")

    def program(self, name: str, text: str) -> None:
        (self.bin / name).write_text(text)
        (self.bin / name).chmod(0o755)

    def git(self, *arguments: str) -> None:
        subprocess.run(["git", "-C", self.github, "-c", "user.name=x", "-c", "user.email=x", *arguments], check=True)

    def publish(self, version: str) -> None:
        for manifest in (".claude-plugin", ".antigravity-plugin"):
            at = self.github / "mx" / manifest / "plugin.json"
            at.parent.mkdir(parents=True, exist_ok=True)
            at.write_text(json.dumps({"name": "mx", "version": version}))
        self.git("add", ".")
        self.git("commit", "-qm", version)

    def install(self, *arguments: str, **env: str) -> subprocess.CompletedProcess:
        kept = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "XDG_STATE"))}
        kept |= {"HOME": str(self.home), "PATH": str(self.bin), "PUBLISHED": str(self.github), "GIT_CONFIG_COUNT": "1",
                 "GIT_CONFIG_KEY_0": f"url.{self.github}.insteadOf", "GIT_CONFIG_VALUE_0": GITHUB}
        return subprocess.run([sys.executable, INSTALL, *arguments], env=kept | env, capture_output=True, text=True)

    def installs(self, *arguments: str, **env: str) -> str:
        done = self.install(*arguments, **env)
        assert done.returncode == 0, done.stderr
        return done.stdout

    def files(self) -> dict[str, tuple]:
        """Every file and link of the home's, with what tells one written again from one left alone, less the
        marketplace as Claude Code last fetched it, which it writes at each fetch."""
        return {str(p.relative_to(self.home)): (p.lstat().st_ino, p.lstat().st_mtime_ns, os.readlink(p) if p.is_symlink() else "")
                for p in self.home.rglob("*") if p.name != "marketplace" and (p.is_symlink() or p.is_file())}

    def in_repo(self, path: str) -> Path:
        """The file of this repo that a link in the home leads to."""
        return (self.home / path).resolve(strict=True).relative_to(REPO)

    def plugins(self, home: str) -> dict[str, str]:
        return json.loads((self.home / home / "plugins/installed_plugins.json").read_text())

    def plugin(self, home: str) -> str:
        if home == ".gemini":
            return json.loads((self.home / home / "config/plugins/mx/.antigravity-plugin/plugin.json").read_text())["version"]
        return self.plugins(home)["mx@MaxWolf-01"]


@pytest.fixture
def machine(tmp_path: Path) -> Machine:
    return Machine(tmp_path)


def imports(machine: Machine, home: str = ".claude") -> list[str]:
    return (machine.home / home / "CLAUDE.md").read_text().splitlines()


CORE = "@~/repos/github/MaxWolf-01/agents/claude/CLAUDE.md"


def test_a_fresh_home_gets_claude_codes_instructions_settings_and_plugin(machine: Machine) -> None:
    assert machine.installs("claude") == "ok      ~/.claude  mx 1.0.1\n"
    assert imports(machine) == [CORE]
    for name in ("settings.json", "commands", "mcp.json"):
        assert machine.in_repo(f".claude/{name}") == Path("claude") / name
    assert machine.in_repo(".claude/output-styles/max.md") == Path("claude/output-styles/max.md")
    assert machine.plugin(".claude") == "1.0.1"


def test_a_fresh_home_gets_agys_instructions_status_line_and_plugin(machine: Machine) -> None:
    machine.installs("agy")
    assert machine.in_repo(".gemini/config/AGENTS.md") == Path("agy/AGENTS.md")
    assert machine.in_repo(".gemini/config/rules/mx-answering.md") == Path("agy/answering.md")
    assert machine.in_repo(".gemini/config/rules/mx-permissions.md") == Path("agy/permissions.md")
    assert machine.in_repo(".gemini/config/rules/mx-tools.md") == Path("agy/tools.md")
    script = json.loads((machine.home / ".gemini/antigravity-cli/settings.json").read_text())["statusLine"]["command"]
    assert machine.in_repo(script.removeprefix("~/")) == Path("agy/statusline.sh")
    assert machine.plugin(".gemini") == "1.0.1"


def test_a_fresh_home_gets_pis_instructions(machine: Machine) -> None:
    machine.installs("pi")
    assert machine.in_repo(".pi/agent/AGENTS.md") == Path("base-harness/AGENTS.md")
    assert machine.in_repo(".pi/agent/APPEND_SYSTEM.md") == Path("base-harness/PERMISSIONS.md")


def test_a_second_install_writes_nothing(machine: Machine) -> None:
    (machine.home / "private.md").touch()
    (machine.home / "skills/mine").mkdir(parents=True)
    runs = (["claude", "--also", "~/private.md", "--skills", "~/skills"], ["claude", "--profile", "work"], ["agy"], ["pi"], ["plugin"])
    for run in runs:
        machine.installs(*run)
    before = machine.files()
    for run in runs:
        machine.installs(*run)
    assert machine.files() == before


def test_a_release_reaches_every_home_that_has_the_plugin(machine: Machine) -> None:
    for run in (["claude"], ["claude", "--profile", "work"], ["agy"]):
        machine.installs(*run)
    (machine.home / ".claude-old").mkdir()
    machine.publish("1.0.2")
    said = json.loads(machine.installs("plugin", "--json"))
    assert said == {"installed": {".claude": "1.0.2", ".claude-work": "1.0.2", ".gemini": "1.0.2"}, "failed": {}}
    assert [machine.plugin(home) for home in (".claude", ".claude-work", ".gemini")] == ["1.0.2"] * 3


def test_an_update_of_one_base_harness_leaves_the_others(machine: Machine) -> None:
    machine.installs("claude")
    machine.installs("agy")
    machine.publish("1.0.2")
    assert json.loads(machine.installs("plugin", "agy", "--json"))["installed"] == {".gemini": "1.0.2"}
    assert machine.plugin(".claude") == "1.0.1"


def test_a_home_whose_update_fails_is_named_and_the_others_are_updated(machine: Machine) -> None:
    machine.installs("claude")
    machine.installs("agy")
    machine.publish("1.0.2")
    done = machine.install("plugin", "--json", CLAUDE_FAILS="update mx@MaxWolf-01")
    said = json.loads(done.stdout)
    assert (done.returncode, said["installed"], list(said["failed"])) == (1, {".gemini": "1.0.2"}, [".claude"])
    shown = machine.install("plugin", CLAUDE_FAILS="update mx@MaxWolf-01")
    assert shown.returncode == 1 and "failed  ~/.claude  " in shown.stdout


def test_a_home_whose_base_harness_is_off_path_fails_and_one_never_used_is_left_out(machine: Machine) -> None:
    machine.installs("claude")
    (machine.bin / "agy").rename(machine.home / "agy")
    (machine.home / ".gemini").mkdir()
    assert json.loads(machine.installs("plugin", "--json"))["installed"] == {".claude": "1.0.1"}
    (machine.bin / "claude").unlink()
    done = machine.install("plugin", "--json")
    assert done.returncode == 1 and json.loads(done.stdout)["failed"] == {".claude": "claude is not on PATH"}


def test_a_base_harness_on_path_and_never_used_gets_the_plugin(machine: Machine) -> None:
    assert json.loads(machine.installs("plugin", "--json"))["installed"] == {".claude": "1.0.1", ".gemini": "1.0.1"}


def test_a_machine_with_no_base_harness_is_an_error(machine: Machine) -> None:
    (machine.bin / "claude").unlink()
    (machine.bin / "agy").unlink()
    done = machine.install("plugin")
    assert (done.returncode, done.stdout) == (1, "") and "on PATH" in done.stderr


def test_the_default_profile_never_takes_the_callers_config_dir(machine: Machine) -> None:
    machine.installs("claude", CLAUDE_CONFIG_DIR=str(machine.home / "elsewhere"))
    assert machine.plugin(".claude") == "1.0.1"
    assert not (machine.home / "elsewhere").exists()
    assert not (machine.home / ".claude/.claude.json").exists()


def test_a_profile_imports_what_it_imported_before_and_files_of_its_own(machine: Machine) -> None:
    (machine.home / "private.md").touch()
    (machine.home / ".claude").mkdir()
    old = machine.home / "old.md"
    old.write_text("linked here before\n")
    (machine.home / ".claude/CLAUDE.md").symlink_to(old)
    assert "no longer links to ~/old.md" in machine.install("claude", "--also", "~/private.md").stderr
    machine.installs("claude")
    assert imports(machine) == [CORE, "@~/private.md"]
    assert old.read_text() == "linked here before\n"
    machine.installs("claude", "--profile", "work")
    assert imports(machine, ".claude-work") == [CORE]
    assert not (machine.home / ".claude-work/mcp.json").exists()


def test_each_skill_of_a_directory_is_linked_into_the_profile(machine: Machine) -> None:
    (machine.home / "skills/mine").mkdir(parents=True)
    (machine.home / "skills/README.md").touch()
    machine.installs("claude", "--skills", "~/skills")
    linked = machine.home / ".claude/skills"
    assert [p.name for p in linked.iterdir()] == ["mine"]
    assert (linked / "mine").readlink() == machine.home / "skills/mine"


@pytest.mark.parametrize("option", ["--also", "--skills"])
def test_a_path_that_is_not_there_changes_nothing(machine: Machine, option: str) -> None:
    done = machine.install("claude", option, "~/typo")
    assert done.returncode == 1 and "~/typo" in done.stderr
    assert not (machine.home / ".claude").exists()


def test_a_file_of_the_users_own_is_kept_where_a_link_takes_its_place(machine: Machine) -> None:
    (machine.home / ".claude").mkdir()
    (machine.home / ".claude/settings.json").write_text('{"theme": "mine"}')
    machine.installs("claude")
    kept = list((machine.home / ".local/state/mx/replaced").glob("*/settings.json"))
    assert [p.read_text() for p in kept] == ['{"theme": "mine"}']


def test_every_plugin_of_the_users_is_updated_and_one_that_fails_stops_no_other(machine: Machine) -> None:
    plugins = machine.home / ".claude/plugins"
    plugins.mkdir(parents=True)
    (plugins / "installed_plugins.json").write_text(json.dumps({"a-first@x": "1", "z-last@x": "1"}))
    done = machine.install("claude", CLAUDE_FAILS="update a-first@x")
    assert done.returncode == 1 and "a-first@x" in done.stderr and "theirs@project" not in done.stderr
    assert machine.plugins(".claude").items() >= {"a-first@x": "1", "mx@MaxWolf-01": "1.0.1", "z-last@x": "2"}.items()


@pytest.mark.parametrize("line", [None, True, {"command": "theirs.sh", "padding": 1}])
def test_agys_other_settings_stay(machine: Machine, line: object) -> None:
    at = machine.home / ".gemini/antigravity-cli/settings.json"
    at.parent.mkdir(parents=True)
    at.write_text(json.dumps({"toolPermission": "always-proceed"} | ({"statusLine": line} if line else {})))
    at.chmod(0o640)
    machine.installs("agy")
    settings = json.loads(at.read_text())
    assert settings["toolPermission"] == "always-proceed"
    assert settings["statusLine"].pop("command").endswith("agy/statusline.sh")
    assert settings["statusLine"] == ({"padding": 1} if isinstance(line, dict) else {})
    assert at.stat().st_mode & 0o777 == 0o640


def test_agy_settings_that_are_not_json_are_left_as_they_are(machine: Machine) -> None:
    at = machine.home / ".gemini/antigravity-cli/settings.json"
    at.parent.mkdir(parents=True)
    at.write_text("{broken")
    done = machine.install("agy")
    assert done.returncode == 1 and "settings.json is not JSON" in done.stderr
    assert at.read_text() == "{broken"


def test_a_published_mx_agy_cannot_load_is_an_error(machine: Machine) -> None:
    machine.git("rm", "-rq", "mx/.antigravity-plugin")
    machine.git("commit", "-qm", "no manifest")
    done = machine.install("agy")
    assert done.returncode == 1 and "has no .antigravity-plugin/plugin.json" in done.stderr


def test_a_machine_without_the_checkout_says_how_to_get_it(machine: Machine) -> None:
    (machine.home / "repos/github/MaxWolf-01/agents").unlink()
    done = machine.install("pi")
    assert done.returncode == 1 and "git clone" in done.stderr


def test_an_agy_that_leaves_the_old_plugin_is_an_error(machine: Machine) -> None:
    machine.installs("agy")
    machine.publish("1.0.2")
    done = machine.install("plugin", "--json", AGY_DOES_NOTHING="1")
    assert done.returncode == 1 and ".gemini" in json.loads(done.stdout)["failed"]
