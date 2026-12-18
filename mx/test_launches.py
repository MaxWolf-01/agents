"""Every `claude` or `agy` that a file in mx starts unattended states what it inherits from the machine it
runs on. Run: pytest test_launches.py, or `make check`.

A launch that names no `--setting-sources` loads whatever the host has: the user's CLAUDE.md and
output style, their hooks, allowlist and plugins, and on some hosts the claude.ai connectors. So
a new launch nobody wrote a test for fails here, whatever else it does.

The launches are found by reading the files rather than running them: a Python list or tuple that
holds `claude` as its program, a shell statement (or a command in a markdown code span or fence)
that runs `claude` with a flag after it. A launch is print mode when it carries `-p` or `--print`,
or takes arguments this reading cannot see (`*args`, `"${common[@]}"`), and it states what it
inherits when it carries `--setting-sources`, in its own text or in a shell array it expands, or
runs through `model-runs run --bare`, which adds the flags that load nothing. Test files are left
out: their launches run a stub on PATH.

An `agy` is found the same way. Its default permission mode runs a command outside the sandbox without
asking, so it states its permission rules, or runs under model-runs' `--bare` or `--writes`, or skips permissions in a
file whose code, comments aside, says `isolated`: a reading of the file cannot tell more of the host check.
It is taken for unattended when it follows a `--`, as under model-runs, where it carries no print flag, and
elsewhere unless it opens an interactive session (`-i`, or nothing but a conversation to resume).
"""

import ast
import re
from dataclasses import dataclass
from pathlib import Path

MX = Path(__file__).resolve().parent

RULE = """\
Every `claude` mx starts unattended names what it inherits from the machine it runs on with
`--setting-sources`: "" for nothing, `project` for the project's own settings and AGENTS.md or CLAUDE.md.
`--strict-mcp-config` keeps every MCP server out beside it, and the code-review reviewers' launch
(mx/skills/code-review/review) is the whole pattern. A call that wants one answer and no tools runs
through `model-runs run --bare` instead. These state nothing:"""

AGY_RULE = """\
Every `agy` mx starts unattended names its permission rules (`--settings '{"permissions": ...}'`), runs under
`model-runs run --bare` or `--writes <dir>`, or skips permissions where the host's HOST.md says `isolated: true`. These do none:"""

# What a `claude` followed by one of these runs is a command of its own, never a model.
SUBCOMMANDS = {"--version", "-v", "--help", "-h", "plugin", "update", "mcp", "config", "doctor", "install"}
PRINT = {"-p", "--print"}
STATES = "--setting-sources"
AGY_INFO = {"--version", "--help", "-h"}
AGY_INTERACTIVE = {"-i", "--prompt-interactive"}
AGY_RESUMES = {"-c", "--continue", "-r", "--resume", "--conversation"}
AGY_SKIPS = "--dangerously-skip-permissions"
AGY_RULES = re.compile(r"""--settings\b.*["']permissions\\?["']""", re.S)
WORD = re.compile(r"(?<![\w./$-])(claude|agy)(?![\w.-])")
# `model-runs run`'s --bare, ending just before a `claude`; Claude Code has a --bare of its own.
BARE = re.compile(r"model[-_]runs\S*\s+run\b[^;&|]*\s--bare\b[^;&|]*\s--\s*$")
EXPANDED = re.compile(r"\$\{(\w+)\[@\]\}")


@dataclass(frozen=True)
class Launch:
    path: Path
    line: int
    states: bool  # says what it inherits: --setting-sources, `model-runs run --bare`, or what agy_states accepts
    program: str = "claude"

    def __str__(self) -> str:
        return f"  {self.path.relative_to(MX.parent) if self.path.is_relative_to(MX.parent) else self.path}:{self.line}"


def agy_unattended(before: list[str], after: list[str]) -> bool:
    """A word starting with `$` stands for a value the command line takes from elsewhere."""
    if "--" in before:
        return True
    if not after or not after[0].startswith(("-", "$")) or after[0] in AGY_INFO or AGY_INTERACTIVE & set(after):
        return False
    return not (after[0] in AGY_RESUMES and len(after) <= 2)


def agy_states(before: list[str], after: list[str], text: str) -> bool:
    said = " ".join(after)
    if {"--bare", "--writes"} & set(before) or AGY_RULES.search(said):
        return True
    return AGY_SKIPS in said and "isolated" in re.sub(r"#.*", "", text)


def launches(path: Path) -> list[Launch]:
    """The unattended launches of `claude` and `agy` in one file."""
    try:
        text = path.read_text()
    except (UnicodeDecodeError, OSError):
        return []
    shebang = text.split("\n", 1)[0] if text.startswith("#!") else ""
    if path.suffix == ".py" or re.search(r"python|uv run", shebang):
        return python_launches(path, text)
    if path.suffix == ".md":
        return markdown_launches(path, text)
    if path.suffix == ".sh" or re.search(r"\b(ba)?sh\b", shebang):
        return shell_launches(path, text, statements(text))
    return []


def python_launches(path: Path, text: str) -> list[Launch]:
    """Lists and tuples whose program is `claude` or `agy`, as a string or a module-level name bound to one."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []
    aliases = {target.id: node.value.value for node in tree.body if isinstance(node, ast.Assign)
               and isinstance(node.value, ast.Constant) and node.value.value in ("claude", "agy")
               for target in node.targets if isinstance(target, ast.Name)}
    assigned = {target.id: ast.unparse(node.value) for node in ast.walk(tree) if isinstance(node, ast.Assign)
                for target in node.targets if isinstance(target, ast.Name)}

    def word(item: ast.expr) -> str:
        if isinstance(item, ast.Constant):
            return str(item.value)
        return " ".join(["$" + ast.unparse(item), *(assigned.get(n.id, "") for n in ast.walk(item) if isinstance(n, ast.Name))])

    found = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.List, ast.Tuple)):
            continue
        items = node.elts
        named = [item.value if isinstance(item, ast.Constant) else aliases.get(item.id) if isinstance(item, ast.Name) else None
                 for item in items]
        at = next((i for i, name in enumerate(named) if name in ("claude", "agy")), None)
        if at is None:
            continue
        if named[at] == "agy":
            words = [word(item) for item in items]
            if agy_unattended(words[:at], words[at + 1:]):
                found.append(Launch(path, node.lineno, agy_states(words[:at], words[at + 1:], text), "agy"))
            continue
        before = [item.value for item in items[:at] if isinstance(item, ast.Constant)]
        bare = "--bare" in before
        after = [item.value for item in items[at + 1:] if isinstance(item, ast.Constant)]
        if after[:1] and after[0] in SUBCOMMANDS:
            continue
        unseen = any(isinstance(item, ast.Starred) for item in items[at + 1:])
        if unseen or PRINT & set(after):
            found.append(Launch(path, node.lineno, STATES in after or bare))
    return found


def statements(text: str, first: int = 1) -> list[tuple[int, str]]:
    """Shell text as (line, statement) pairs: comments dropped, a backslash-continued line and an
    open parenthesis (an array, a subshell) each joined to the lines after them."""
    found, held, start, depth = [], [], first, 0
    for n, line in enumerate(text.splitlines(), first):
        line = re.sub(r"(^|\s)#.*", "", line)
        if not held:
            start = n
        held.append(line.rstrip("\\"))
        depth = max(0, depth + line.count("(") - line.count(")"))
        if depth == 0 and not line.rstrip().endswith("\\"):
            found.append((start, " ".join(held)))
            held = []
    if held:
        found.append((start, " ".join(held)))
    return found


def shell_launches(path: Path, text: str, commands: list[tuple[int, str]], mention: bool = False) -> list[Launch]:
    """`claude` or `agy` followed by a flag or an array expansion, in the given statements. The arrays a
    statement expands are read from the whole of `text`. `mention` reads a bare `claude -p` as the
    name of the mode, which is what one is in a sentence of prose."""
    arrays = {m.group(1): body for _, body in statements(text)
              if (m := re.match(r"\s*(?:local\s+)?(\w+)=\(", body))}
    assigned = {m.group(1): m.group(2) for _, body in statements(text)
                if (m := re.match(r"\s*(?:local\s+)?(\w+)=(.*)", body, re.S))}
    found = []
    for line, body in commands:
        for m in WORD.finditer(body):
            rest = body[m.end():]
            words = [w.strip("\"'") for w in rest.split()]
            if m.group(1) == "agy":
                before = [] if mention else body[:m.start()].split()
                if mention and len(words) == 1:
                    continue
                after = [w if w.startswith("-") else re.sub(r"\$\{?(\w+)(\[@\])?\}?", lambda v: "$" + assigned.get(v.group(1), ""), w)
                         for w in rest.replace('"$', "$").split()]
                if agy_unattended(before, after):
                    found.append(Launch(path, line, agy_states(body[:m.start()].split(), after, text), "agy"))
                continue
            if not words or words[0] in SUBCOMMANDS or not (words[0].startswith("-") or rest.lstrip().startswith(("\"$", "$"))):
                continue
            if mention and words in (["-p"], ["--print"]):
                continue
            seen = " ".join([rest, *(arrays.get(name, "") for name in EXPANDED.findall(rest))])
            if PRINT & {w.strip("\"'") for w in seen.split()} or EXPANDED.search(rest):
                bare = bool(BARE.search(body[:m.start()]))
                found.append(Launch(path, line, STATES in seen or bare))
    return found


def markdown_launches(path: Path, text: str) -> list[Launch]:
    """Commands in fenced code blocks, and in inline code spans outside them."""
    fenced, prose, block, inside, start = [], [], [], False, 0
    for n, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith("```"):
            if inside:
                fenced.append((start, "\n".join(block)))
            inside, start, block = not inside, n + 1, []
        elif inside:
            block.append(line)
        else:
            prose += [(n, span) for span in re.findall(r"`([^`]+)`", line)]
    commands = [c for first, block in fenced for c in statements(block, first)]
    return shell_launches(path, "", commands) + shell_launches(path, "", prose, mention=True)


def mx_launches() -> list[Launch]:
    files = sorted(p for p in MX.rglob("*") if p.is_file() and "__pycache__" not in p.parts
                   and not p.name.startswith("test_") and p.name != "conftest.py")
    return [launch for path in files for launch in launches(path)]


def test_every_claude_launch_in_mx_states_what_it_inherits() -> None:
    silent = [launch for launch in mx_launches() if launch.program == "claude" and not launch.states]
    assert not silent, "\n".join([RULE, *map(str, silent)])


def test_every_agy_launch_in_mx_is_held_by_rules_by_bare_or_by_its_host() -> None:
    silent = [launch for launch in mx_launches() if launch.program == "agy" and not launch.states]
    assert not silent, "\n".join([AGY_RULE, *map(str, silent)])


def test_the_launches_read_include_every_one_mx_is_known_to_make() -> None:
    """The launches `unattended-launch` lists, and spawn's: a reading that finds none of them
    would pass the check above by finding nothing."""
    read = {launch.path.relative_to(MX).as_posix() for launch in mx_launches()}
    assert read >= {"skills/code-review/review", "skills/dispatch/worker-claude.sh", "skills/dispatch/worker-agy.sh", "skills/tracker/briefing.py",
                    "skills/github/change_summary.py", "skills/session-page/turn_review.py", "skills/retro/retro_run.py",
                    "skills/spawn/spawn"}, read


def write(tmp_path: Path, name: str, text: str) -> Path:
    path = tmp_path / name
    path.write_text(text)
    return path


def test_a_python_launch_states_what_it_inherits_only_in_its_own_list(tmp_path: Path) -> None:
    path = write(tmp_path, "ask.py", '''
import subprocess
COMMAND = "claude"
FLAGS = ["--setting-sources", ""]
subprocess.run(["claude", "-p", "--model", "opus"])
subprocess.run(["model-runs", "--", "claude", "-p", "--setting-sources", "", "--strict-mcp-config"])
subprocess.run(["model-runs", "run", "--bare", "--", "claude", "-p", "--system-prompt", "x"])
subprocess.run(["model-runs", "run", "--", "claude", "-p", "--bare"])
subprocess.run([COMMAND, *args, "--model", "opus"])
subprocess.run(["claude", "--version"])
subprocess.run(["claude", "plugin", "list", "-p"])
print(f"claude -p {x}")
''')
    assert [(l.line, l.states) for l in launches(path)] == [(5, False), (6, True), (7, True), (8, False), (9, False)]


def test_a_shell_launch_states_what_it_inherits_in_its_statement_or_the_arrays_it_expands(tmp_path: Path) -> None:
    path = write(tmp_path, "run.sh", '''#!/usr/bin/env bash
common=(
    -p
    --setting-sources project
)
bare=(-p --model opus)
claude "${common[@]}" --resume "$session"
claude "${bare[@]}" < "$message"
cmd=(bash model-runs run --
     claude -p --model "$model"
     --effort high)
model-runs run --site s --bare -- claude -p --system-prompt "$system"
model-runs run --site s -- claude -p --bare
git clone -q --bare "$src" "$dst" && claude -p "$prompt"
version=$(claude --version 2> /dev/null)
echo "spawn: claude update failed; $name runs on the claude this host has" >&2
# claude -p in a comment
claude --resume "$id"
''')
    assert [(l.line, l.states) for l in launches(path)] == [(7, True), (8, False), (9, False), (12, True), (13, False), (14, False)]


def test_markdown_mentions_are_not_launches_and_its_commands_are(tmp_path: Path) -> None:
    path = write(tmp_path, "CLI.md", '''# A skill

Every `claude -p` the workflow starts goes through model-runs, and `claude --resume <id>` finds it.
Ask it later with `claude -p --resume <id> '<question>'`.

```bash
tmux new-session -d -s fork "env -u CLAUDECODE \\
  claude -p --setting-sources user,project,local --resume <id> '<directive>'"
claude -p --model opus 'bare'
```
''')
    assert [(l.line, l.states) for l in launches(path)] == [(7, True), (9, False), (4, False)]


def test_a_python_agy_launch_names_its_rules_runs_bare_or_skips_them_on_an_isolated_host(tmp_path: Path) -> None:
    text = '''
subprocess.run(["model-runs", "run", "--site", "x", "--", "agy", "--model", m])
subprocess.run(["model-runs", "run", "--site", "x", "--bare", "--", "agy", "--model", m, "--system-prompt", s])
subprocess.run(["agy", "--model", m, "--settings", \'{"permissions": {"deny": ["command(*)"]}}\'])
subprocess.run(["agy", "--model", m, "--settings", \'{"verbosity": "low"}\'])
subprocess.run(["agy", *args])
subprocess.run(["agy", "--dangerously-skip-permissions", "--model", m])
subprocess.run(["agy", "models"])
subprocess.run(["agy", "--conversation", c])
subprocess.run(["agy", "-i", prompt])
BASES = ("agy", "claude")
subprocess.run(["agy", "--conversation", c, "--model", m])
subprocess.run(["model-runs", "run", "--site", "x", "--", "agy", "--conversation", c])
subprocess.run(["model-runs", "run", "--site", "x", "--", "agy"])
'''
    read = [(l.line, l.states) for l in launches(write(tmp_path, "ask.py", text))]
    assert read == [(2, False), (3, True), (4, True), (5, False), (6, False), (7, False),
                    (12, False), (13, False), (14, False)]
    elsewhere = 'subprocess.run(["agy", "--settings", RULES])\nsubprocess.run(["agy", "--dangerously-skip-permissions"])\n'
    unsaid = elsewhere + 'RULES = json.dumps({"verbosity": "low"})\nOTHER = {"permissions": {}}\n# not isolated\n'
    assert [l.states for l in launches(write(tmp_path, "unsaid.py", unsaid))] == [False, False]
    said = elsewhere + 'RULES = json.dumps({"permissions": {"deny": ["command(*)"]}})\nassert isolated(HOST)\n'
    assert [l.states for l in launches(write(tmp_path, "said.py", said))] == [True, True]


def test_a_shell_agy_launch_is_read_as_a_python_one_is(tmp_path: Path) -> None:
    path = write(tmp_path, "run.sh", '''#!/usr/bin/env bash
rules=(--settings \'{"permissions": {"deny": ["command(*)"]}}\')
bash "$model_runs" run --site x -- agy --model "$model"
bash "$model_runs" run --site x -- agy --model "$model" "${rules[@]}"
bash "$model_runs" run --site x --bare -- agy --model "$model" --system-prompt "$s"
agy --dangerously-skip-permissions --model "$model"
settings=\'{"permissions": {"deny": ["command(*)"]}}\'
agy --settings "$settings" --model "$model"
quiet=\'{"verbosity": "low"}\'
agy --settings "$quiet" --model "$model"
agy --settings \'{"verbosity": "low"}\' --model "$model"
agy --resume "$id"
agy models
bash "$model_runs" run --site x -- agy --resume "$id"
bash "$model_runs" run --site x -- agy < "$message"
bash "$model_runs" run --site x --writes "$dir" -- agy --model "$model"
''')
    assert [(l.line, l.states) for l in launches(path)] == [
        (3, False), (4, True), (5, True), (6, False), (8, True), (10, False), (11, False), (14, False), (15, False), (16, True)]
    path = write(tmp_path, "CLI.md", "`agy --effort` sets it; `model-runs run --site x -- agy --model m` does not.\n")
    assert [(l.line, l.states) for l in launches(path)] == [(1, False)]
