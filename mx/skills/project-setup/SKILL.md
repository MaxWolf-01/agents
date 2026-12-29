---
name: project-setup
description: Set up a project's foundations, new or existing, with the tooling each language uses here. Use when starting a new project, adding tooling (Makefile, linting, flake) to an existing repo, when asking which tooling a Python, ML or TypeScript project uses here (package manager, type checker, CLI library), making a repo dispatchable, when a project has no `agent/` directory yet, or when a project lacks a reproducible install.
---

# Project setup

On a fresh project, build all of it; on an existing repo, build what the user asks for, and ask where unclear. The project's own instructions overrule anything here.

## Core

- **Reproducible install is the one hard requirement.** One documented command takes a clean checkout to a working environment. Everything else here is preference.
- **Make targets are the convention**: `install`, `check`, `test`, and where they apply `test-full-path` (`/mx:testing`), `run`, `format`, `fix`, `release-patch|minor|major`. Agents and humans alike answer "how do I check this project" by reading the Makefile.
  A landing is checked in the repo's dev shell (the flake rule below) on the best machine at that moment; without one, on the machine it is landed from (`mq --help`).
- **`test` runs the whole fast suite**; a quicker part of it (the tests a change reaches, a sample) is a target of its own beside it, so a green `make test` always means the whole suite passed. `make test TESTS="<files>"` runs the fast checks of those test files alone, which is how the retro probes a repo's tests. Its reader is an agent, which pays for every line. A run prints a few lines and writes the rest to a log file it names. A failing run ends with one line per failure, opening with `ERROR` and naming the test and the reason, so a grep for `ERROR` finds every one.
- **A test run is contained**: each test target runs its runner in a PID namespace of its own (`bwrap --unshare-pid --die-with-parent --dev-bind / / --proc /proc`) under a file-size limit (`prlimit --fsize`), so nothing a run starts outlives it, whatever session the process moved to and however the run ends. The run gets an empty runtime directory (`--tmpfs /run/user/<uid>`, where the host has one) and no bus address (`--setenv DBUS_SESSION_BUS_ADDRESS unix:path=/dev/null`): over the user bus, systemd takes a pid of the namespace for the host's process of that number, so a tmux started by a test moves that process into the test's scope and it dies with it. The user's ssh agent and tmux server are out of reach with it, so commit signing is off in the run (`GIT_CONFIG_COUNT`). A check that drives something refusing a caller in another namespace (`systemctl --user`; ssh, whose root-owned config the namespace shows as owned by nobody) is marked and runs outside it, under the limit still.
- **A leftover process fails its test**, naming the process, and is killed: in pytest, an autouse fixture in the root `conftest.py` compares the test process's processes before and after each test. Those are the ones under it and the ones whose environment carries a mark it set in `pytest_configure`, which a process that double-forked or moved session keeps once its parent is gone. A leftover with a SIGKILL already pending is waited for, not failed, since the kernel takes it down after the kill returns.
- **Git + GitHub**: `gh repo create --private` (always private; the user makes a repo public themselves). The repo's `.gitignore` carries only project-specific entries; the global gitignore covers editors, caches and build junk.
- **MITNC-1.1 license** (MIT for everyone except AI labs that keep from the public what their own models may do) on a new repo, unless the user says otherwise: copy [assets/LICENSE-MITNC](assets/LICENSE-MITNC) to `LICENSE` and fill in its copyright line.
  An existing repo keeps its license until the user names it for the change.
  Metadata: `license = "LicenseRef-MITNC-1.1"` with `license-files = ["LICENSE"]` in `pyproject.toml`, `"license": "SEE LICENSE IN LICENSE"` in `package.json`, `license-file = "LICENSE"` in place of `license` in `Cargo.toml`.
  Code taken from another project keeps its own notice, in a section below the license text; code under the GPL or AGPL cannot be combined into a MITNC work.
- **README stub**: what it is, install, usage. No aspirational sections.
- **AGENTS.md** at the root holds the project's instructions, so Claude Code and Codex both load the one file. Claude Code skips it wherever a `CLAUDE.md` or `CLAUDE.local.md` sits at or above the working directory, so an existing repo's `CLAUDE.md` is renamed to it (`git mv`), not kept beside it.
- **Flake rule**: a dependency the language package manager can't deliver (compiler, native lib, Postgres, ffmpeg, CUDA) goes in a devShell flake, so every machine, including NixOS hosts, gets it from one pinned declaration. `nix develop -c <cmd>` runs a command inside it. A project whose needs the language toolchain fully covers gets no flake (uv delivers Python itself; npm delivers neither node nor pnpm, so node projects always get one).

  ```nix
  {
    inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
    outputs = { self, nixpkgs }:
      let pkgs = nixpkgs.legacyPackages.x86_64-linux; in {
        devShells.x86_64-linux.default = pkgs.mkShell {
          packages = [ pkgs.ffmpeg ]; # the non-uv/npm deps, nothing else
        };
      };
  }
  ```

## Stacks

- Python → [PYTHON.md](PYTHON.md)
- Node/TypeScript → [NODE.md](NODE.md)
- Any other stack: apply the core; when a stack recurs across projects, its preferences become a sidecar file here.
