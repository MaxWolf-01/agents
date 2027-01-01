"""drain/read-public: what it lists, does once and keeps, with the web and the model stood in for.
Run: make test, or pytest on this file."""

import fcntl
import http.client
import io
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
from pathlib import Path
from types import SimpleNamespace

import pytest
from check import bin_module

ROOT = Path(__file__).resolve().parent.parent
public = bin_module("read-public", where=ROOT / "drain")
API, RAW = "https://api.github.com", "https://raw.githubusercontent.com/max"
REPO = {"name": "tool", "fork": False, "archived": False, "pushed_at": "2999-01-01T00:00:00Z", "default_branch": "main", "size": 9,
        "private": False, "owner": {"login": "max"}}
FEED = """<rss xmlns:dc="http://purl.org/dc/elements/1.1/"><channel><link>https://b.example</link>
<item><title>Old</title><link>http://b.example/old</link><pubDate>Mon, 06 Jan 2020 10:00:00 GMT</pubDate></item>
<item><title>Kites &amp; wind</title><link> https://b.example/kites </link><dc:date>2999-01-01</dc:date></item>
<item><title>No link</title></item></channel></rss>"""
ATOM = """<feed xmlns="http://www.w3.org/2005/Atom"><entry><title type="html">Atoms</title><updated>2021-01-01T00:00:00Z</updated>
<link rel="edit" href="https://a.example/edit"/><link href="https://a.example/atoms"/></entry></feed>"""


def blob(path: str, sha: str = "1", size: int = 5000, mode: str = "100644") -> dict:
    return {"path": path, "type": "blob", "sha": sha, "size": size, "mode": mode}


@pytest.fixture
def desk(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys):
    """`web` answers a URL with a text or raises what it holds, `signed` keeps the URLs asked for with `login`, `telemetry` is why private code
    may not be sent, `asked` keeps what the model was given, `one` and `left` call a job."""
    desk = SimpleNamespace(web={}, fetched=[], signed=[], login={"Authorization": "Bearer key"}, telemetry="", asked=[], systems=[], budget="agy/gemini", drew_on=[], answers=iter(()), home=tmp_path, monkeypatch=monkeypatch)

    def fetch(url: str, headers: dict | None = None) -> bytes:
        desk.fetched.append(url)
        if "Authorization" in (headers or {}):
            desk.signed.append(url)
        if "/git/blobs/" in url and "raw" not in (headers or {}).get("Accept", ""):
            return json.dumps({"encoding": "base64"}).encode()
        missing = [] if "/git/matching-refs/" in url else public.Failed(f"{url}: HTTP 404")
        said = desk.web.get(url) or desk.web.get(url.partition("?")[0], missing)
        if isinstance(said, Exception):
            raise said
        return said if isinstance(said, bytes) else (said if isinstance(said, str) else json.dumps(said)).encode()

    def ask(system: str, text: str, kind: str, budget: str) -> str:
        desk.asked.append(text), desk.systems.append(system), desk.drew_on.append(budget)
        said = next(desk.answers, "It adds nothing.")
        if isinstance(said, Exception):
            raise said
        return said

    def run(job: str, **which: bool) -> list[dict]:
        public.main(public.Args(job, desk.budget, **which))
        return [json.loads(line) for line in capsys.readouterr().out.splitlines()]

    def ends(job: str, **which: bool) -> int | str:
        with pytest.raises(SystemExit) as e:
            run(job, **which)
        desk.printed = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
        return e.value.code

    for name, value in {"DIR": tmp_path, "OWNER": "max", "fetch": fetch, "ask": ask, "login": lambda: desk.login, "telemetry": lambda: desk.telemetry}.items():
        monkeypatch.setattr(public, name, value)
    monkeypatch.delenv("DRAIN_ASIDE", raising=False)
    desk.one, desk.left, desk.ends = lambda job: run(job, one=True), lambda job: run(job, left=True)[0], ends
    desk.results = lambda job: [p.read_text() for p in (tmp_path / "results" / job).glob("*")]
    return desk


def older(desk, job: str, days: float) -> None:
    """Has the job's list and results be `days` older."""
    for path in [*(desk.home / f"read-public/{job}").glob("p*.json"), *(desk.home / "results" / job).glob("*")]:
        at = path.stat().st_mtime - days * 86400
        os.utime(path, (at, at))


def repos(desk, *files: dict, **repo: object) -> None:
    desk.web |= {f"{API}/user/repos": [REPO | {"name": "asleep", "private": True, "archived": True}], f"{API}/users/max/repos": [REPO | repo], f"{API}/repos/max/tool/git/trees/main": {"tree": list(files)}}
    desk.web |= {f"{RAW}/tool/main/{f['path']}": f"text of {f['path']}" for f in files}


def test_a_review_is_kept_with_what_stood_the_second_run_and_the_largest_file_goes_first(desk) -> None:
    repos(desk, blob("small.py"), blob("bin/large", size=9000, mode="100755"))
    assert desk.left("reviews") == {"new": 0, "backfill": 2}
    desk.answers = iter(["1. It crashes. 2. It leaks.", "It crashes.\n\nRefuted: it does not leak."])
    said = desk.one("reviews")
    assert said == [{"title": "tool bin/large"}, {"item": "tool:bin/large", "title": "tool bin/large"}]
    assert desk.systems == [public.FIND, public.HOLD]
    assert "text of bin/large" in desk.asked[1] and "It leaks." in desk.asked[1]
    (kept,) = desk.results("reviews")
    assert kept.startswith('---\nitem: "tool:bin/large"\n') and kept.endswith("---\n\nIt crashes.\n\nRefuted: it does not leak.\n")
    assert desk.left("reviews") == {"new": 0, "backfill": 1}


def test_a_result_is_made_on_the_budget_it_was_asked_for_and_names_that_ones_model(desk) -> None:
    repos(desk, blob("small.py"))
    desk.budget, desk.answers = "agy/3p", iter(["1. It crashes.", "It crashes."])
    desk.one("reviews")
    assert desk.drew_on == ["agy/3p", "agy/3p"]
    assert '\nmodel: "agy/claude-opus-5-5 high"\n' in desk.results("reviews")[0]


def test_on_a_teams_plan_no_private_repo_is_listed_counted_or_read_and_github_is_asked_without_a_login(desk) -> None:
    repos(desk, blob("a.py"))
    private(desk, "skilltree")
    assert desk.left("reviews") == {"new": 0, "backfill": 2}, "on a budget of max's own it counts"
    desk.signed.clear(), desk.fetched.clear()
    desk.budget, desk.telemetry = "claude/helferline", "not asked for"
    assert desk.left("reviews") == {"new": 0, "backfill": 1}
    assert desk.fetched == [], "GitHub answers an address without a login 60 times an hour, so the budgets share the public list"
    assert desk.one("reviews")[-1]["item"] == "tool:a.py" and set(desk.drew_on) == {"claude/helferline"}
    assert desk.ends("reviews", one=True) == 3
    (desk.home / "read-public/reviews/public.json").unlink()
    desk.left("reviews")
    assert desk.signed == [] and not [url for url in desk.fetched if "skilltree" in url or "/user/" in url]
    assert not [text for text in desk.asked if "private text" in text]


@pytest.mark.parametrize(("minted", "why"), [(True, None), (False, "no token minted for it")])
def test_a_run_on_a_claude_account_is_signed_in_by_its_token_alone_or_waits(monkeypatch: pytest.MonkeyPatch, minted: bool, why: str | None) -> None:
    spender, runs = public.command_module("quota-spender"), []

    def token(account: str) -> str:
        if not minted:
            raise spender.UsageUnread("no token minted for it")
        return f"{account}-token"

    def run(command, env, **_):
        runs.append((command, env))
        return SimpleNamespace(returncode=0, stdout="an answer", stderr="")

    monkeypatch.setattr(spender, "account_token", token)
    monkeypatch.setattr(public.subprocess, "run", run)
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "max's own")
    if why:
        with pytest.raises(public.Offline, match=why):
            public.ask("the prompt", "the text", "check", "claude/helferline")
        assert runs == []
        return
    public.ask("the prompt", "the text", "check", "claude/helferline")
    [(command, env)] = runs
    assert (env["CLAUDE_CODE_OAUTH_TOKEN"], env["CLAUDE_ACCOUNT"], env["CLAUDE_ACCOUNT_SWITCH"]) == ("helferline-token", "helferline", "keep")
    assert "claude-opus-5-6" in command and "helferline-token" not in " ".join(map(str, command)), "a command line is read by anybody on the machine"


def test_a_file_without_a_defect_takes_one_run(desk) -> None:
    repos(desk, blob("small.py"))
    desk.answers = iter(["No defects found."])
    desk.one("reviews")
    assert len(desk.asked) == 1 and desk.ends("reviews", one=True) == 3


def test_a_file_that_changed_is_read_again_after_30_days_and_is_new(desk) -> None:
    repos(desk, blob("a.py"), blob("b.py"))
    desk.one("reviews"), desk.one("reviews")
    repos(desk, blob("a.py", sha="2"), blob("b.py"))
    older(desk, "reviews", 1)
    assert desk.left("reviews") == {"new": 0, "backfill": 0}
    older(desk, "reviews", 31)
    assert desk.left("reviews") == {"new": 1, "backfill": 0}


def private(desk, *names: str, text: str = "private text", **repo: object) -> None:
    """Has GitHub hold these private repos, each with one file, for whoever is signed in."""
    desk.web[f"{API}/user/repos"] = [REPO | {"name": name, "private": True} | repo for name in names]
    for name in names:
        desk.web |= {f"{API}/repos/max/{name}/git/trees/main": {"tree": [blob("main.py", sha=f"sha-{name}", size=9000)]},
                     f"{API}/repos/max/{name}/git/blobs/sha-{name}": text}


def listed(desk) -> list[str]:
    return [i["id"] for which in ("public", "private") for i in json.loads((desk.home / f"read-public/reviews/{which}.json").read_text())]


def test_a_private_repo_of_his_is_reviewed_and_the_login_goes_to_it_alone(desk) -> None:
    repos(desk, blob("a.py"))
    private(desk, "skilltree")
    assert desk.left("reviews") == {"new": 0, "backfill": 2}
    assert desk.one("reviews")[1]["item"] == "skilltree:main.py" and "private text" in desk.asked[0]
    desk.one("reviews")
    assert "text of a.py" in desk.asked[-1]
    assert list(dict.fromkeys(url.partition("?")[0] for url in desk.signed)) == [
        f"{API}/user/repos", f"{API}/repos/max/skilltree/git/matching-refs/heads/dev", f"{API}/repos/max/skilltree/git/trees/main", f"{API}/repos/max/skilltree/git/blobs/sha-skilltree"]


@pytest.mark.parametrize(("branches", "read"), [(["dev", "dev-old"], "src/page.svelte"), (["dev-old"], "main.py")])
def test_a_repo_is_read_from_dev_where_it_has_that_branch(desk, branches: list[str], read: str) -> None:
    repos(desk)
    private(desk, "skilltree")
    desk.web |= {f"{API}/repos/max/skilltree/git/matching-refs/heads/dev": [{"ref": f"refs/heads/{name}"} for name in branches],
                 f"{API}/repos/max/skilltree/git/trees/dev": {"tree": [blob("src/page.svelte")]}}
    desk.left("reviews")
    assert listed(desk) == [f"skilltree:{read}"]


def test_skilltree_goes_before_a_file_that_just_changed(desk) -> None:
    repos(desk, blob("a.py"))
    private(desk, "skilltree")
    desk.left("reviews")
    older(desk, "reviews", 1)
    desk.web[f"{API}/repos/max/tool/git/trees/main"] = {"tree": [blob("a.py", sha="2")]}
    assert desk.left("reviews") == {"new": 1, "backfill": 1}
    assert desk.one("reviews")[1]["item"] == "skilltree:main.py"


def test_a_public_file_of_dev_is_fetched_from_dev(desk) -> None:
    repos(desk)
    desk.web |= {f"{API}/repos/max/tool/git/matching-refs/heads/dev": [{"ref": "refs/heads/dev"}], f"{API}/repos/max/tool/git/trees/dev": {"tree": [blob("a.py")]},
                 f"{RAW}/tool/dev/a.py": "text on dev"}
    desk.one("reviews")
    assert "text on dev" in desk.asked[0]


@pytest.mark.parametrize("error", [public.Offline, public.Failed])
def test_a_repo_whose_branches_cannot_be_asked_for_is_not_read_from_another(desk, error: type[Exception]) -> None:
    repos(desk, blob("a.py"))
    desk.left("reviews")
    older(desk, "reviews", 1)
    repos(desk, blob("b.py"))
    desk.web[f"{API}/repos/max/tool/git/matching-refs/heads/dev"] = error("no answer")
    if error is public.Offline:
        desk.left("reviews")
    else:
        assert "no list" in desk.ends("reviews", left=True)
    assert listed(desk) == ["tool:a.py"]


def test_a_repo_left_out_since_the_last_list_sends_nothing(desk, monkeypatch: pytest.MonkeyPatch) -> None:
    repos(desk, blob("a.py"))
    desk.left("reviews")
    monkeypatch.setattr(public, "LEFT_OUT", re.compile("tool"))
    assert desk.left("reviews") == {"new": 0, "backfill": 0}


def test_no_repo_that_is_left_out_is_ever_listed_private_or_public(desk) -> None:
    out = ["secrets", "knowledge-base", "quartz-knowledge-base", "jarvis-vault", "agent-repos", "helferline-workspace", "Helferline", "funke-intranet"]
    repos(desk, blob("a.py"))
    private(desk, "skilltree", *out)
    desk.web[f"{API}/users/max/repos"] += [REPO | {"name": name} for name in out]
    desk.left("reviews")
    assert listed(desk) == ["tool:a.py", "skilltree:main.py"]
    assert not [url for url in desk.fetched if any(f"/{name}/" in url for name in out)]


def test_a_repo_of_another_owner_that_his_login_reaches_is_not_listed(desk) -> None:
    repos(desk, blob("a.py"))
    private(desk, "backend", owner={"login": "employer"})
    desk.left("reviews")
    assert listed(desk) == ["tool:a.py"]


def test_private_repos_past_the_first_page_are_listed(desk) -> None:
    repos(desk, blob("a.py"))
    private(desk, "skilltree")
    page = f"{API}/user/repos?visibility=private&per_page=100&page="
    desk.web |= {page + "1": [REPO | {"name": f"old{n}", "private": True, "archived": True} for n in range(100)],
                 page + "2": desk.web[f"{API}/user/repos"]}
    desk.left("reviews")
    assert listed(desk) == ["tool:a.py", "skilltree:main.py"]


def test_private_code_waits_while_telemetry_is_on_and_the_count_says_why(desk) -> None:
    repos(desk, blob("a.py"))
    private(desk, "skilltree")
    desk.telemetry = "telemetry is on"
    assert desk.left("reviews") == {"new": 0, "backfill": 1, "waiting": ["private repos are left out: telemetry is on"]}
    assert desk.one("reviews")[1]["item"] == "tool:a.py"
    assert desk.ends("reviews", one=True) == 3 and not [text for text in desk.asked if "private text" in text]
    desk.telemetry = ""
    os.utime(desk.home / "read-public/reviews/telemetry.json", (time.time() - 7200,) * 2)
    assert desk.one("reviews")[1]["item"] == "skilltree:main.py"


def test_telemetry_is_asked_for_anew_as_a_private_file_is_sent(desk) -> None:
    repos(desk, blob("a.py"))
    private(desk, "skilltree")
    assert desk.left("reviews") == {"new": 0, "backfill": 2}
    desk.telemetry = "telemetry is on"
    os.utime(desk.home / "read-public/reviews/telemetry.json", (time.time() - 120,) * 2)
    assert desk.one("reviews")[-1]["item"] == "tool:a.py"
    assert desk.left("reviews") == {"new": 0, "backfill": 0, "waiting": ["private repos are left out: telemetry is on"]}


def test_without_a_login_the_public_repos_are_reviewed_and_the_count_says_so(desk) -> None:
    repos(desk, blob("a.py"))
    desk.login = {}
    assert desk.left("reviews") == {"new": 0, "backfill": 1, "waiting": ["private repos are left out: gh has no login here"]}


@pytest.mark.parametrize(("answer", "why"), [(public.Failed("HTTP 401"), "GitHub refused gh's login: HTTP 401"), ([], "GitHub shows gh's login no private repo of max's")])
def test_a_login_that_reaches_no_private_repo_leaves_the_public_ones_reviewed_and_the_count_says_so(desk, answer, why: str) -> None:
    repos(desk, blob("a.py"))
    desk.web[f"{API}/user/repos?visibility=private&per_page=100&page=1"] = desk.web[f"{API}/user/repos"] = answer
    assert desk.left("reviews") == {"new": 0, "backfill": 1, "waiting": [f"private repos are left out: {why}"]}


def test_private_code_that_comes_to_a_standing_list_is_not_new_and_skilltree_goes_first(desk) -> None:
    repos(desk, blob("large.py", size=90_000))
    desk.login = {}
    desk.left("reviews")
    older(desk, "reviews", 1)
    desk.login = {"Authorization": "Bearer key"}
    private(desk, "jarvis", "skilltree")
    assert desk.left("reviews") == {"new": 0, "backfill": 3}
    assert [desk.one("reviews")[1]["item"] for _ in range(3)] == ["skilltree:main.py", "tool:large.py", "jarvis:main.py"]


@pytest.mark.parametrize(("secret", "says"), [
    ("ghp_" + "aB3dE5gH7j" * 4, "github_token on line 2"),
    ("-----BEGIN PRIVATE KEY-----\nMIIEvQIBADANBgkq\nhkiG9w0BAQEFAASC\n-----END PRIVATE KEY-----", "private_key on line 2"),
    ('-----BEGIN PRIVATE KEY-----\\n"\n  "MIIEvQIBADANBgkqhk\\n"\n  "-----END PRIVATE KEY-----', "private_key on line 2"),
    ('DB_PASSWORD = "Tr0ub4dor&3"', "password on line 2"), ("password: 'correct-horse-battery-staple'", "password on line 2"),
    ("postgres://max:Tr0ub4dor3xyz@db.example/app", "password_in_url on line 2")])
def test_a_file_that_holds_a_secret_is_not_sent_and_its_result_says_where(desk, secret: str, says: str) -> None:
    repos(desk, blob("a.py", size=7000), blob("b.py"))
    text = f'import os\nheld = """{secret}"""\n'
    desk.web[f"{RAW}/tool/main/a.py"] = text
    private(desk, "skilltree", text=text)
    assert desk.one("reviews")[-1]["item"] == "tool:b.py", "the next one is read"
    assert desk.asked and not [text for text in desk.asked if secret in text]
    held = [said for said in desk.results("reviews") if says in said]
    assert len(held) == 2 and not [said for said in held if secret in said]
    assert desk.ends("reviews", one=True) == 3


def test_code_that_only_speaks_of_secrets_is_sent(desk) -> None:
    text = 'PASSWORD = "changeme"\nurl = f"postgres://{user}:{password}@db"\nif "-----BEGIN PRIVATE KEY-----" in text: pass\ntoken = os.environ["TOKEN"]\n'
    repos(desk, blob("a.py"))
    desk.web[f"{RAW}/tool/main/a.py"] = text
    desk.one("reviews")
    assert text in desk.asked[0]


@pytest.mark.parametrize(("answer", "says"), [(True, "Google may train"), (False, ""), ("no agy here", "could not be read: no agy here")])
def test_private_code_is_free_to_go_only_where_telemetry_reads_off(monkeypatch: pytest.MonkeyPatch, answer: bool | str, says: str) -> None:
    monkeypatch.setattr(sys, "path", [str(ROOT / "mx/adapters"), *sys.path])
    import base_harness

    def telemetry() -> bool:
        if isinstance(answer, str):
            raise base_harness.Unread(answer)
        return answer

    monkeypatch.setattr(base_harness.ADAPTERS["agy"], "telemetry", telemetry)
    said = public.telemetry()
    assert says in said and bool(said) == bool(says)


@pytest.mark.parametrize(("token", "header"), [("key\n", {"Authorization": "Bearer key"}), ("", {}), (None, {})])
def test_the_login_is_the_one_gh_holds(monkeypatch: pytest.MonkeyPatch, token: str | None, header: dict) -> None:
    def run(command, **_):
        if token is None:
            raise FileNotFoundError("gh")
        assert command == ["gh", "auth", "token", "--hostname", "github.com"], "a token of another host's stays here"
        return SimpleNamespace(stdout=token)

    monkeypatch.setattr(public.subprocess, "run", run)
    assert public.login() == header


@pytest.mark.parametrize("repo", [{"fork": True}, {"archived": True}, {"pushed_at": "2020-01-01T00:00:00Z"}, {"size": 0}])
def test_a_repo_that_is_not_his_work_of_now_is_not_read(desk, repo: dict) -> None:
    repos(desk, blob("a.py"), **repo)
    assert desk.left("reviews") == {"new": 0, "backfill": 0}


def test_only_source_a_person_wrote_is_reviewed(desk) -> None:
    read = [blob("src/a.ts"), blob("bin/tool", mode="100755")]
    repos(desk, *read, blob("notes.md"), blob("LICENSE"), blob("tests/check.py"), blob("src/a.test.ts"), blob("vendor/x.js"), blob("tiny.py", size=10),
          blob("huge.py", size=10**6), blob("link.py", mode="120000"), {"path": "src", "type": "tree", "sha": "1", "mode": "040000"})
    desk.left("reviews")
    assert listed(desk) == ["tool:src/a.ts", "tool:bin/tool"]


def feeds(desk, monkeypatch: pytest.MonkeyPatch) -> None:
    desk.web |= {f"{RAW}/dotfiles/HEAD/nix/home/newsboat.nix": '{ url = "https://b.example/rss"; }\n{ url = "https://a.example/atom"; }\n{ url = "https://gone.example/"; }\n(feed "https://c.example/x.rss")',
                 "https://b.example/rss": FEED, "https://a.example/atom": ATOM}
    text = "Kites fly in wind. " * 40
    monkeypatch.setitem(sys.modules, "trafilatura", SimpleNamespace(extract=lambda page, **_: text if b"kites" in page else ""))


def test_the_newest_post_goes_first_and_a_quote_that_is_not_in_it_is_marked(desk, monkeypatch: pytest.MonkeyPatch) -> None:
    feeds(desk, monkeypatch)
    desk.web["https://b.example/kites"] = "a page of kites"
    assert desk.left("posts") == {"new": 1, "backfill": 2}, "the feed that is gone holds up no other"
    desk.answers = iter(['It adds one thing.\n> "Kites fly … in Wind"\n> Kites sink.'])
    assert desk.one("posts")[1] == {"item": "https://b.example/kites", "title": "Kites & wind"}
    assert desk.results("posts")[0].endswith('> "Kites fly … in Wind"\n> Kites sink. (not in the text)\n')


def test_a_page_with_no_text_fails_naming_its_item_and_one_set_aside_is_passed_over(desk, monkeypatch: pytest.MonkeyPatch) -> None:
    feeds(desk, monkeypatch)
    desk.web["https://b.example/kites"] = "enable JavaScript"
    assert "only 0 characters" in desk.ends("posts", one=True)
    assert desk.printed[-1]["item"] == "https://b.example/kites" and desk.results("posts") == [] == desk.asked
    monkeypatch.setenv("DRAIN_ASIDE", '["https://b.example/kites"]')
    assert desk.left("posts") == {"new": 0, "backfill": 2}


def test_a_pdf_that_cannot_be_parsed_names_its_paper(desk, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(file):
        raise EOFError("Stream has ended")

    monkeypatch.setenv("SCHOLAR_INBOX__REST_API_KEY", "secret")
    monkeypatch.setitem(sys.modules, "pypdf", SimpleNamespace(PdfReader=broken))
    desk.web |= {"https://api.scholar-inbox.com/v1/digest": {"papers": [{"title": "On kites", "digest_date": "2026-12-25", "ranking_score": 0.2, "arxiv_id": "2612.1"}]},
                 "https://arxiv.org/pdf/2612.1": b"<html>"}
    assert "Stream has ended" in desk.ends("papers", one=True) and desk.printed[-1]["item"] == "2612.1"


def test_a_connection_that_is_gone_is_no_items_fault(desk, monkeypatch: pytest.MonkeyPatch) -> None:
    desk.web[f"{RAW}/dotfiles/HEAD/nix/home/newsboat.nix"] = public.Offline("gone")
    assert desk.ends("posts", left=True) == 4
    feeds(desk, monkeypatch)
    desk.left("posts")
    older(desk, "posts", 1)
    desk.web = {"https://b.example/kites": public.Offline("gone")} | dict.fromkeys([f"{RAW}/dotfiles/HEAD/nix/home/newsboat.nix"], public.Offline("gone"))
    assert desk.left("posts") == {"new": 1, "backfill": 2}, "the last list stands"
    assert desk.ends("posts", one=True) == 4 and [list(p) for p in desk.printed] == [["title"]]


def test_a_list_that_is_refused_is_named_and_the_last_one_stands_where_there_is_one(desk) -> None:
    assert "no list: https://api.github.com/users/max/repos" in desk.ends("reviews", left=True)
    repos(desk, blob("a.py"))
    desk.left("reviews")
    before = len(desk.fetched)
    desk.left("reviews")
    assert len(desk.fetched) == before, "a list counts for an hour"
    older(desk, "reviews", 1)
    desk.web = {f"{API}/users/max/repos": public.Offline("wait")}
    assert desk.left("reviews") == {"new": 0, "backfill": 1}
    asked = len(desk.fetched)
    assert desk.left("reviews") == {"new": 0, "backfill": 1}
    assert len(desk.fetched) == asked > before, "and so does the last one after a refusal"
    older(desk, "reviews", 1)
    desk.web = {}
    assert "no list" in desk.ends("reviews", left=True), "one that is gone for good is named"


def test_an_item_another_call_holds_is_passed_over(desk) -> None:
    repos(desk, blob("a.py", size=9000), blob("b.py"))
    desk.left("reviews")
    claims = desk.home / "read-public/reviews/claims"
    claims.mkdir()
    with (claims / public.file_name("tool:a.py")).open("w") as claim:
        fcntl.flock(claim, fcntl.LOCK_EX)
        assert desk.one("reviews")[1]["item"] == "tool:b.py"
        assert desk.ends("reviews", one=True) == 3
    assert desk.one("reviews")[1]["item"] == "tool:a.py"


def test_a_model_run_that_fails_keeps_nothing(desk) -> None:
    repos(desk, blob("a.py"))
    desk.answers = iter(["1. It crashes.", public.Failed("signed out")])
    assert "signed out" in desk.ends("reviews", one=True) and desk.printed[-1]["item"] == "tool:a.py" and desk.results("reviews") == []


def test_the_papers_of_the_digest_are_read_page_by_page_and_the_key_goes_to_it_alone(desk, monkeypatch: pytest.MonkeyPatch) -> None:
    assert "needs $SCHOLAR_INBOX__REST_API_KEY" in desk.ends("papers", left=True)
    monkeypatch.setenv("SCHOLAR_INBOX__REST_API_KEY", "secret")
    today, before = (time.strftime("%Y-%m-%d", time.gmtime(time.time() - days * 86400)) for days in (0, 2))
    paper = {"title": "On kites", "digest_date": today, "ranking_score": 0.2, "arxiv_id": "2612.1"}
    desk.web["https://api.scholar-inbox.com/v1/digest"] = {"papers": [paper, paper | {"arxiv_id": "2612.2", "ranking_score": 0.9, "digest_date": before}, paper | {"arxiv_id": None}]}
    desk.web["https://arxiv.org/pdf/2612.2"] = b"%PDF"
    seen, fetch = {}, public.fetch
    monkeypatch.setattr(public, "fetch", lambda url, headers=None: (seen.__setitem__(url.split("/")[2], headers), fetch(url, headers))[1])
    monkeypatch.setitem(sys.modules, "pypdf", SimpleNamespace(PdfReader=lambda file: SimpleNamespace(
        pages=[SimpleNamespace(extract_text=lambda: "wind " * 1000)] * 2)))
    assert desk.left("papers") == {"new": 2, "backfill": 0}
    assert desk.one("papers")[1]["item"] == "2612.2", "the one the digest ranks higher, though it is older"
    assert "[page 2]" in desk.asked[0] and "secret" not in desk.asked[0]
    assert seen == {"api.scholar-inbox.com": {"X-API-Key": "secret"}, "arxiv.org": None}


def http_error(code: int, **headers: str) -> urllib.error.HTTPError:
    return urllib.error.HTTPError("https://x", code, "", {k.replace("_", "-"): v for k, v in headers.items()}, None)


@pytest.mark.parametrize(("answer", "other", "why"), [
    (http_error(404), None, public.Failed), (http_error(429), None, public.Offline), (http_error(403), None, public.Failed),
    (http_error(403, X_RateLimit_Remaining="0"), None, public.Offline),
    (http_error(503), None, public.Failed), (urllib.error.URLError("no such host"), None, public.Failed),
    (urllib.error.URLError("no such host"), http_error(500), public.Failed),
    (urllib.error.URLError("no route"), urllib.error.URLError("no route"), public.Offline),
    (http.client.IncompleteRead(b"half", 9), None, public.Failed)])
def test_a_host_that_is_gone_is_the_items_fault_and_a_line_that_is_down_is_not(monkeypatch: pytest.MonkeyPatch, answer, other, why: type) -> None:
    def urlopen(request, timeout):
        if said := other if request.full_url == "https://example.com/" else answer:
            raise said
        return io.BytesIO(b"")

    monkeypatch.setattr(public.urllib.request, "urlopen", urlopen)
    with pytest.raises(why):
        public.fetch("http://x/page")


def test_a_link_as_feeds_write_them_is_fetched(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(public.urllib.request, "urlopen", lambda request, timeout: io.BytesIO(request.full_url.encode()))
    assert public.fetch("http://b.example/ka\u00efte s?a=1&b=%20") == b"https://b.example/ka%C3%AFte%20s?a=1&b=%20"


@pytest.mark.parametrize(("budget", "model"), [("agy/gemini", "gemini-4-neon"), ("agy/3p", "agy/claude-opus-5-5")])
@pytest.mark.parametrize(("code", "said", "web", "why"), [(0, "an answer", True, None), (1, "", True, public.Failed), (0, " ", True, public.Failed),
                                                          (1, "", False, public.Offline)])
def test_the_model_gets_the_text_and_no_tool_and_a_run_that_failed_gives_no_answer(monkeypatch: pytest.MonkeyPatch, code, said, web, why, budget, model) -> None:
    def run(command, input, env, **_):
        assert env == dict(os.environ), "it runs on the sign-in this machine has"
        assert input == "the text" and {"--bare", model} <= set(command)
        assert command[command.index("--system-prompt") + 1] == "the prompt" and command[command.index("--kind") + 1] == "check"
        return SimpleNamespace(returncode=code, stdout=said, stderr="")

    monkeypatch.setattr(public.subprocess, "run", run)
    monkeypatch.setattr(public, "online", lambda: web)
    if why is None:
        assert public.ask("the prompt", "the text", "check", budget) == said
    else:
        with pytest.raises(why):
            public.ask("the prompt", "the text", "check", budget)


@pytest.mark.full_path
@pytest.mark.starts_process
def test_by_its_path_it_counts_what_the_web_has_for_it(tmp_path: Path) -> None:
    done = subprocess.run([ROOT / "drain/read-public", "reviews", "--left", "--budget", "agy/gemini"], env={**os.environ, "DRAIN_DIR": str(tmp_path)},
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["backfill"] > 0
