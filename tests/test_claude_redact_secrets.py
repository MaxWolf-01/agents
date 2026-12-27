"""What bin/claude-redact-secrets finds in a transcript, and what it leaves of the file.

What max relies on: a credential in a line is replaced whole, and nothing around it changes; what only looks like one stays;
a run without --apply writes nothing; and no report prints a secret whole. The formats below are the vendors' own, written out
here rather than taken from the rules.
"""

import hashlib
import json
import os
import string
import subprocess
import time
from datetime import datetime
from pathlib import Path

import pytest
from check import ROOT_BIN, bin_module, checked
from hypothesis import assume, given
from hypothesis import strategies as st

redactor = bin_module("claude-redact-secrets", where=ROOT_BIN)

DIGITS, UPPER, ALNUM, HEX = string.digits, string.ascii_uppercase, string.ascii_letters + string.digits, "0123456789abcdef"
URLSAFE = ALNUM + "_-"


def chars(alphabet: str, n: int) -> st.SearchStrategy[str]:
    return st.text(alphabet, min_size=n, max_size=n)


def joined(*parts: str | st.SearchStrategy[str]) -> st.SearchStrategy[str]:
    return st.tuples(*(st.just(p) if isinstance(p, str) else p for p in parts)).map("".join)


FORMATS = {
    "github_pat": joined("github_pat_", chars(ALNUM, 22), "_", chars(ALNUM, 59)),
    "github_token": joined(st.sampled_from(["ghp_", "gho_", "ghu_", "ghs_", "ghr_"]), chars(ALNUM, 36)),
    "anthropic": joined("sk-ant-", st.sampled_from(["api03-", "oat01-", "sid01-"]), chars(URLSAFE, 93), "AA"),
    "openai": joined("sk-", st.sampled_from(["", "proj-", "svcacct-", "admin-"]), chars(ALNUM, 48)),
    "google_api": joined("AIzaSy", chars(URLSAFE, 32), chars(ALNUM, 1)),
    "openrouter": joined("sk-or-v1-", chars(HEX, 64)),
    "aws_access_key": joined(st.sampled_from(["AKIA", "ASIA"]), chars(UPPER + DIGITS, 16)),
    "slack_token": joined(st.sampled_from(["xoxb-", "xoxp-"]), chars(DIGITS, 12), "-", chars(DIGITS, 12), "-", chars(ALNUM, 24)),
    "slack_webhook": joined("https://hooks.slack.com/services/T", chars(UPPER, 8), "/B", chars(UPPER, 10), "/", chars(ALNUM, 24)),
    "gitlab_pat": joined("glpat-", chars(ALNUM, 20)),
    "huggingface": joined("hf_", chars(string.ascii_letters, 34)),
    "pypi_token": joined("pypi-AgEIcHlwaS5vcmc", chars(URLSAFE, 100), chars(ALNUM, 1)),
    "npm_token": joined("npm_", chars(ALNUM, 36)),
    "stripe": joined(st.sampled_from(["sk_live_", "sk_test_", "rk_live_", "rk_test_"]), chars(ALNUM, 24)),
    "sendgrid": joined("SG.", chars(URLSAFE, 22), ".", chars(ALNUM, 43)),
    "tailscale": joined(st.sampled_from(["tskey-auth-", "tskey-api-"]), chars(ALNUM, 12), "CNTRL-", chars(ALNUM, 32)),
    "jwt": joined("eyJ", chars(URLSAFE, 33), ".eyJ", chars(URLSAFE, 60), ".", chars(URLSAFE, 42), chars(ALNUM, 1)),
    "private_key": joined("-----BEGIN ", st.sampled_from(["", "RSA ", "OPENSSH "]), "PRIVATE KEY-----\\n",
                          chars(ALNUM + "+/", 64), "\\n", chars(ALNUM + "+/", 30), "==\\n-----END PRIVATE KEY-----"),
}
AROUND = [("", ""), ("the key is ", " , rotate it"), ("https://x-access-token:", "@host/repo"), ('{"text":"', '"}'), ("(", ")"),
          ("KEY_FILE='", "'"), ("$ cat token\\n", "\\n$ "), ("a\\t", "\\r\\n"), ('\\u001b[32m', "\\u001b[0m"), ('\\u001b[m', ""), ('KEY_FILE=\\"', '\\"')]
"""What stands before and after a credential in a line, the escapes among them that JSON writes a line break, a tab, a colour and a quote with."""


def transcript(root: Path, text: str, days_old: float = 30, name: str = "projects/-home-x/s.jsonl") -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    then = time.time() - days_old * 86400
    os.utime(path, (then, then))
    return path


class Unwritten:
    """The log of a run whose file is what counts."""
    run = "k7m4qz"
    replaces = staticmethod(lambda *_: None)


def marker(kind: str, secret: str, run: str = Unwritten.run) -> str:
    return f"<REDACTED:{kind}:{hashlib.sha256(secret.encode()).hexdigest()[:8]}:{run}>"


def scan(line: str) -> list:
    return redactor.scan_line(line, Path("s.jsonl"), 1, redactor.RULES)


def found(line: str) -> list[tuple[str, str]]:
    return [(f.kind, f.secret) for f in scan(line)]


def run(capsys: pytest.CaptureFixture, root: Path, **args) -> str:
    redactor.main(redactor.Args(root=root, log_dir=logs(root), **args))
    return capsys.readouterr().out


@pytest.fixture(autouse=True)
def at_a_commit(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    if not request.node.get_closest_marker("starts_process"):
        monkeypatch.setattr(redactor, "commit", lambda: "c" * 40)


def logs(root: Path) -> Path:
    return root.with_name(f"{root.name}-logs")


def logged(root: Path) -> list[dict]:
    """The lines of the one run's log, its first the run."""
    (log,) = logs(root).iterdir()
    entries = [json.loads(line) for line in log.read_text().splitlines()]
    assert log.name.endswith(f"-{entries[0]['run']}.jsonl")
    return entries


# --- what is found in a line


@pytest.mark.parametrize("kind", FORMATS)
def test_a_vendors_credential_is_found_whole_wherever_it_stands_in_a_line(kind: str):
    @checked(12)
    @given(FORMATS[kind], st.sampled_from(AROUND))
    def holds(secret: str, around: tuple[str, str]) -> None:
        assert found(secret.join(around)) == [(kind, secret)]

    holds()


@pytest.mark.parametrize("before", [r"C:\\", r"a\\n", r"a\\t"], ids=["a backslash", "a line break of quoted JSON", "a tab of quoted JSON"])
def test_a_credential_after_an_escaped_backslash_is_found_whole(before: str):
    secret = "npm_" + "aB3dE5" * 6
    assert found(f'{{"text":"{before}{secret}"}}') == [("npm_token", secret)]


def test_a_discord_bot_token_is_found_where_the_line_speaks_of_discord():
    token = ".".join(("MTA1NjQ4OTk2NzQyMzE2MjQ4", "GhT9xQ", "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6"))  # whole, it stops a push: GitHub takes it for real
    assert found(f"discord login {token}") == [("discord_bot", token)]
    assert found(f"login {token}") == []


@pytest.mark.parametrize("rule", [r for r in redactor.RULES if r.kind != "discord_bot"], ids=lambda r: r.kind)
def test_whatever_a_rules_pattern_matches_holds_one_of_its_markers(rule):
    """A pattern matching a line none of its markers is in would never be tried on that line. Discord's markers ask for more
    than its pattern, on purpose."""

    @checked(5)
    @given(st.from_regex(rule.pattern, fullmatch=True))
    def holds(text: str) -> None:
        assert rule.possible_in(text.lower())

    holds()


# no character twice, or a drawn value could be as repetitive as the words the rule leaves alone
generated_value = st.lists(st.sampled_from(ALNUM + "-_+/"), min_size=20, max_size=60, unique=True).map("".join).filter(
    lambda v: v[0].isalnum() and v[-1].isalnum() and any(c.isdigit() for c in v) and any(c.islower() for c in v)
    and not v.lower().startswith(("your", "my", "sk-")))


@checked(60)
@given(st.sampled_from(["API_KEY", "GITHUB_TOKEN", "client_secret", "DB_PASSWORD", "MY_PAT", "apikey", "aws_access_key", "Credentials"]),
       st.sampled_from(["=", ": ", " = ", ":", "='", '="', "=`", '=\\"', '": "', '":"', '\\": \\"', '\\\\\\": \\\\\\"']), generated_value)
def test_a_generated_value_given_to_a_credentials_name_is_found_whole(name: str, gives: str, value: str):
    assert found(f"export {name}{gives}{value}") == [("env_assignment", value)]


@pytest.mark.parametrize("line", [
    "LOG_KEY=timestamp_field", "SORT_KEY=created-at-desc-v", "token = opts.getApiKey2", "credentials: Record<string2,Abc>", "api_key=std::getEnv12Value",
    "PASSWORD=$DB_PASSWORD_2A", "API_KEY=~/keys/Prod2key", "API_KEY=./keys/Prod2key1", "API_KEY=/run/secrets/Prod2key", "API_KEY=%PROD_Key_2_ABC%",
    "TOKEN=your_Token_here_123", "SECRET=my_Secret_value_123", "PASSWORD=123456789012345", "PASSWORD=aA1aA1aA1aA1aA1", "PASSWORD=aA1bB2aA1bB2aA1bB2", "SORT_KEY=9876-5432-1048:31",
    "credentials: ResolveProviderCredentials",
    "TOKEN=xxxxxxxxxxxxxxxx", "the token count is 128000 of 200000", "password: short1A",
], ids=str)
def test_what_only_looks_like_a_credential_stays(line: str):
    assert found(line) == []


@pytest.mark.parametrize("value", ["abcdef123456", "ABCDEF123456", (ALNUM * 4)[:200]])
def test_two_classes_of_character_with_a_digit_make_a_value_a_credential(value: str):
    assert found(f"token={value}") == [("env_assignment", value)]


@checked(20)
@given(st.text(ALNUM + "+/", min_size=30, max_size=80), FORMATS["aws_access_key"], st.text(ALNUM + "+/", min_size=30, max_size=80))
def test_a_run_of_base64_that_happens_to_hold_a_credentials_shape_stays(before: str, key: str, after: str):
    assert found(f'{{"data":"{before}/{key}+{after}"}}') == found(f'"{key}/{after}"') == []
    assert found(f'{{"data":"{key}/{after}","text":"use {key}"}}') == [("aws_access_key", key)]


def test_a_word_that_only_begins_or_ends_as_a_credential_does_stays():
    assert found("id AKIAA1B2C3D4E5F6G7H8J9K0") == []
    assert found("see task-2026-12-01-the-redactor-reads-a-ticket-name and bask-aB3dE5fG7hJ9kL2mN4pQaB3dE5fG7hJ9kL2mN4pQ") == []


def test_one_credential_is_reported_once_under_its_vendors_name():
    """An assignment to a NAME_KEY matches the shape rule too."""
    key = "sk-ant-api03-" + "aB3-" * 20
    assert [(f.kind, f.env_var) for f in scan(f"ANTHROPIC_API_KEY={key} next")] == [("anthropic", "ANTHROPIC_API_KEY")]


def test_every_credential_of_a_line_is_found_past_a_placeholder_and_one_two_rules_match():
    key = "sk-ant-api03-" + "aB3-" * 20
    assert [(f.kind, f.env_var) for f in scan(f"API_KEY=changeme_please ANTHROPIC_API_KEY={key} DB_PASSWORD=aB3dE5fG7hJ9kL2m AKIA_KEY=none")] == [
        ("anthropic", "ANTHROPIC_API_KEY"), ("env_assignment", "DB_PASSWORD")]


@pytest.mark.parametrize(("before", "name"), [
    ("GITHUB_TOKEN=", "GITHUB_TOKEN"), ("export GITHUB_TOKEN = '", "GITHUB_TOKEN"), ('githubToken: "', "githubToken"), ("gh_auth: Bearer ", "gh_auth"),
    ("AUTH=token ", "AUTH"), ("ok\\nGITHUB_TOKEN=", "GITHUB_TOKEN"), ('{"github_token": "', "github_token"), ('{\\"githubToken\\":\\"', "githubToken"),
    ("here is my key: ", None), ("see ", None), ("GITHUB_TOKEN= or rather ", None),
])
def test_the_variable_a_credential_was_given_to_is_named_and_prose_is_not(before: str, name: str | None):
    (finding,) = scan(f"{before}ghp_{'aB3dE5' * 6}")
    assert finding.env_var == name


# --- what is left of a file


@pytest.mark.parametrize("kind", ["github_token", "jwt", "private_key", "slack_webhook"])
def test_applying_replaces_the_credential_and_nothing_else_and_a_second_run_finds_nothing(tmp_path: Path, kind: str):
    line = st.text(st.characters(codec="utf-8", exclude_characters="\0\r", exclude_categories=["Cs"]), max_size=20)

    @checked(12)
    @given(FORMATS[kind], line, line, st.sampled_from(AROUND))
    def holds(secret: str, first: str, last: str, around: tuple[str, str]) -> None:
        text = f"{first}\n{secret.join(around)}\n{last}"
        assume(len(found(first)) == len(found(last)) == 0)
        path = transcript(tmp_path, text)
        assert [(f.kind, f.secret, f.path) for f in redactor.process(path, redactor.RULES, Unwritten)] == [(kind, secret, path)]
        assert path.read_text() == f"{first}\n{marker(kind, secret).join(around)}\n{last}"
        assert redactor.process(path, redactor.RULES, Unwritten) == []

    holds()


KEY = "ghp_" + "aB3dE5" * 6
OTHER = "npm_" + "Zy9Xw8" * 6


def test_every_copy_of_a_found_credential_goes_the_ones_no_rule_matched_too(tmp_path: Path):
    path = transcript(tmp_path, f"token {KEY}\nword{KEY}word\n")
    redactor.process(path, redactor.RULES, Unwritten)
    assert KEY not in path.read_text()


def test_a_credential_that_holds_another_is_replaced_and_logged_as_itself(tmp_path: Path, capsys: pytest.CaptureFixture):
    inner = "aB3dE5fG7hJ9kL2m"
    path = transcript(tmp_path, f"SECRET={inner}\nPASSWORD={inner}Xy8Zw\n")
    run(capsys, tmp_path, apply=True)
    of_run, *replaced = logged(tmp_path)
    marks = [marker("env_assignment", secret, of_run["run"]) for secret in (inner, inner + "Xy8Zw")]
    assert path.read_text() == f"SECRET={marks[0]}\nPASSWORD={marks[1]}\n"
    assert {entry["hash"]: entry["lines"] for entry in replaced} == {marks[0].split(":")[2]: [1], marks[1].split(":")[2]: [2]}


def test_applying_keeps_the_files_age_and_mode_and_every_byte_that_is_no_utf8(tmp_path: Path):
    path = transcript(tmp_path, "")
    path.write_bytes(b"caf\xe9 " + KEY.encode() + b"\n")
    path.chmod(0o640)
    os.utime(path, (1_600_000_000, 1_500_000_000))
    redactor.process(path, redactor.RULES, Unwritten)
    assert path.read_bytes() == b"caf\xe9 " + marker("github_token", KEY).encode() + b"\n"
    assert (path.stat().st_mode & 0o777, path.stat().st_mtime) == (0o640, 1_500_000_000)
    assert [p.name for p in path.parent.iterdir()] == [path.name]


def test_without_apply_a_file_is_read_and_never_written(tmp_path: Path, capsys: pytest.CaptureFixture):
    path = transcript(tmp_path, f"token {KEY}\n")
    before = path.stat()
    said = run(capsys, tmp_path)
    assert "would redact 1 occurrences of 1 distinct secrets across 1 files" in said and "nothing written" in said and f"{path}:1" not in said
    assert (path.read_text(), path.stat().st_mtime_ns, path.stat().st_ino) == (f"token {KEY}\n", before.st_mtime_ns, before.st_ino)
    assert not logs(tmp_path).exists()
    applied = run(capsys, tmp_path, apply=True)
    assert "\nredacted 1 occurrences" in applied and "nothing written" not in applied
    assert path.read_text() == f"token {marker('github_token', KEY, logged(tmp_path)[0]['run'])}\n"


def test_a_binary_file_and_one_that_cannot_be_read_are_passed_over(tmp_path: Path):
    binary = transcript(tmp_path, f"\0\1 {KEY}")
    assert redactor.process(binary, redactor.RULES, Unwritten) == []
    assert binary.read_text() == f"\0\1 {KEY}"
    assert redactor.process(tmp_path / "gone.jsonl", redactor.RULES, Unwritten) == []


# --- which files, and the report


def test_only_transcripts_past_the_age_are_scanned_and_the_newer_are_counted(tmp_path: Path):
    old = transcript(tmp_path, "", 11)
    deep = transcript(tmp_path, "", 11, "projects/-home-x/sub/agent-1.jsonl")
    history = transcript(tmp_path, "", 11, "history.jsonl")
    transcript(tmp_path, "", 9, "projects/-home-x/new.jsonl")
    other = transcript(tmp_path, "", 11, "projects/-home-x/notes.md")
    for left_out in (".credentials.json", "plugins/a.jsonl", "projects/node_modules/b.jsonl", "statsig/c", ".git/d"):
        transcript(tmp_path, "", 11, left_out)
    (tmp_path / "link").symlink_to(old)
    assert redactor.collect_files(tmp_path, "transcripts", 10) == ([old, deep, history], 1, 0)
    files, newer, _ = redactor.collect_files(tmp_path, "all", 10)
    assert (set(files), newer) == ({old, deep, history, other}, 1)
    assert len(redactor.collect_files(tmp_path, "transcripts", 0)[0]) == 4


def test_a_session_that_runs_keeps_its_transcripts_as_they_are(tmp_path: Path, capsys: pytest.CaptureFixture):
    of = {"runs": os.getpid(), "ended": 2**22 + 1}  # past the largest pid Linux gives
    for session, pid in of.items():
        transcript(tmp_path, json.dumps({"pid": pid, "sessionId": session}), name=f"sessions/{session}.json")
    names = ("projects/a/{}.jsonl", "projects/a/{}/subagents/agent-1.jsonl", "todos/{0}-agent-{0}.json")
    texts = {session: [transcript(tmp_path, KEY, name=name.format(session)) for name in names] for session in of}
    history = transcript(tmp_path, KEY, name="history.jsonl")
    said = run(capsys, tmp_path, apply=True, scope="all")
    assert "4 as a running session's" in said
    assert [p.read_text() for p in (*texts["runs"], history)] == [KEY] * 4
    assert [p.read_text() for p in texts["ended"]] == [marker("github_token", KEY, logged(tmp_path)[0]["run"])] * 3
    transcript(tmp_path, '{"pid": 1', name="sessions/half.json")
    with pytest.raises(SystemExit, match="half.json cannot be read"):
        run(capsys, tmp_path, apply=True, scope="all")


def test_the_log_says_which_lines_of_which_file_a_run_replaced_and_holds_no_credential(tmp_path: Path, capsys: pytest.CaptureFixture):
    blob = "A" * 30
    first = transcript(tmp_path, f"GH_TOKEN={KEY}\nnothing\n{blob}{KEY}{blob} and {KEY}\n", name="projects/a/1.jsonl")
    second = transcript(tmp_path, f"\n{KEY}:{OTHER}\n", name="projects/a/2.jsonl")  # one in the place of the other's name
    began = datetime.now().astimezone().replace(microsecond=0)
    transcript(tmp_path, "nothing\n", name="projects/a/3.jsonl")
    assert "logged in" in run(capsys, tmp_path, apply=True)
    of_run, *replaced = logged(tmp_path)
    assert of_run["options"]["apply"] is True and of_run["commit"] == "c" * 40
    assert began <= datetime.fromisoformat(of_run["ts"]) <= datetime.now().astimezone()
    short = lambda secret: hashlib.sha256(secret.encode()).hexdigest()[:8]
    assert replaced == [
        {"file": str(first), "kind": "github_token", "hash": short(KEY), "lines": [1, 3]},
        {"file": str(second), "kind": "github_token", "hash": short(KEY), "lines": [2]},
        {"file": str(second), "kind": "npm_token", "hash": short(OTHER), "lines": [2]}]
    assert first.read_text().count(marker("github_token", KEY, of_run["run"])) == 3
    log = "".join(p.read_text() for p in logs(tmp_path).iterdir())
    assert KEY not in log and OTHER not in log


@pytest.mark.full_path
@pytest.mark.starts_process
def test_the_commit_is_this_scripts_and_says_whether_the_script_was_changed_since(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    script = tmp_path / "redact"
    script.write_text("x")
    git = lambda *args: subprocess.run(["git", "-C", tmp_path, "-c", "user.name=t", "-c", "user.email=t@t", *args], capture_output=True, text=True, check=True).stdout.strip()
    monkeypatch.setattr(redactor, "__file__", str(script))
    git("init", "-q")
    git("add", ".")
    git("commit", "-qm", "x")
    (tmp_path / "another").write_text("no matter")
    assert redactor.commit() == git("rev-parse", "HEAD")
    script.write_text("y")
    assert redactor.commit() == git("rev-parse", "HEAD") + "-dirty"


def test_a_file_is_logged_before_it_is_replaced(tmp_path: Path, capsys: pytest.CaptureFixture, monkeypatch: pytest.MonkeyPatch):
    path = transcript(tmp_path, KEY)

    def full(*_):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(redactor.os, "replace", full)
    with pytest.raises(OSError):
        run(capsys, tmp_path, apply=True)
    assert path.read_text() == KEY and [entry["file"] for entry in logged(tmp_path)[1:]] == [str(path)]


def test_no_report_prints_a_credential_whole(tmp_path: Path, capsys: pytest.CaptureFixture):
    first = transcript(tmp_path, f"GH_TOKEN={KEY}\nand {KEY}\n", name="projects/a/1.jsonl")
    second = transcript(tmp_path, f"\n{OTHER} and {KEY}\n", name="projects/a/2.jsonl")
    said = run(capsys, tmp_path, verbose=True)
    assert "4 occurrences of 2 distinct secrets across 2 files" in said and "scanned 2 files" in said
    assert "ghp_aB3dE5aB3dE5…" in said and "3x in 2 files  env: GH_TOKEN" in said and "1x in 1 files\n" in said
    assert [f"{first}:1", f"{first}:2", f"{second}:2"] == [line.strip() for line in said.splitlines() if ".jsonl:" in line][:3]
    as_json = run(capsys, tmp_path, json=True, prefix_chars=6)
    assert KEY not in said + as_json and OTHER not in said + as_json
    assert json.loads(as_json) == [
        {"kind": "github_token", "digest": hashlib.sha256(KEY.encode()).hexdigest()[:8], "prefix": "ghp_aB", "env_var": "GH_TOKEN",
         "occurrences": 3, "files": [str(first), str(second)]},
        {"kind": "npm_token", "digest": hashlib.sha256(OTHER.encode()).hexdigest()[:8], "prefix": "npm_Zy", "env_var": None,
         "occurrences": 1, "files": [str(second)]}]


def test_the_kinds_asked_for_are_the_ones_redacted(tmp_path: Path, capsys: pytest.CaptureFixture):
    text = f"{KEY} {OTHER}\nDB_PASSWORD=aB3dE5fG7hJ9kL2m\n"
    path = transcript(tmp_path, text)
    assert "2 distinct" in run(capsys, tmp_path, include_heuristic=False)
    run(capsys, tmp_path, only=["npm_token"], apply=True)
    assert path.read_text() == text.replace(OTHER, marker("npm_token", OTHER, logged(tmp_path)[0]["run"]))
    with pytest.raises(SystemExit, match=r"unknown rule kind\(s\): npn\n"):
        run(capsys, tmp_path, only=["npn"])
    with pytest.raises(SystemExit, match="no such directory"):
        run(capsys, tmp_path / "gone")


def test_a_tree_without_secrets_says_so(tmp_path: Path, capsys: pytest.CaptureFixture):
    transcript(tmp_path, "nothing here\n")
    assert run(capsys, tmp_path).splitlines()[-1] == "no secrets found"
