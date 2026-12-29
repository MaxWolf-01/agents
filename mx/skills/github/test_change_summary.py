# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest", "tyro"]
# ///
"""Checks for `change-summary`: the flags that keep its model call bare, the prose rules it hands
the model, its retry past the cap and each way it fails. Run: uv run test_change_summary.py

The seams are `summarize`, the diff and a model's answers in, the paragraph out; the rule selection, catalogue text in,
rule blocks out; `ask`, over a stand-in `model-runs`; and the `mx/bin` shim, run once with a stand-in `claude` on PATH
that records its arguments, stdin and working directory.
The oracles are `agent/tickets/change-summary-tool.md`'s acceptance criteria and the parent
`pr-body` ticket's P1 and P2: the summary is written from the diff alone, and never exceeds 150
words. The rule selection is held to the awk command CATALOGUE.md's header publishes as its
format contract, with the `artifact` scope put in for `chat`.
"""

import io
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

import change_summary
from base_harness import bare_flags
from change_summary import CATALOGUE, Args, Failure, artifact_rules, ask, summarize

SHIM = Path(__file__).resolve().parents[2] / "bin" / "change-summary"

# What claude prints for an answer under --output-format stream-json, which model-runs reads.
FAKE_CLAUDE = """#!/usr/bin/env bash
printf '%s\\0' "$@" > "$FAKE_DIR/argv"
printf '%s' "${FORCE_PROMPT_CACHING_5M:-}" > "$FAKE_DIR/cache"
printf '%s' "${CLAUDECODE:-}" > "$FAKE_DIR/within"
cat > "$FAKE_DIR/stdin"
pwd > "$FAKE_DIR/cwd"
ls -A > "$FAKE_DIR/ls"
echo '{"type": "result", "subtype": "success", "result": "The greeting now names the world.\\n"}'
"""

DIFF = """diff --git a/greet.py b/greet.py
--- a/greet.py
+++ b/greet.py
@@ -1 +1 @@
-print("hello")
+print("hello, world")
"""


def words(n: int) -> str:
    return " ".join(f"w{i}" for i in range(n))


class Model:
    """Answers with the texts given, in turn, and keeps what it was asked."""

    def __init__(self, *texts: str) -> None:
        self.texts, self.asked = list(texts), []

    def __call__(self, system: str, prompt: str, because: str) -> str:
        self.asked.append((system, prompt, because))
        return self.texts[len(self.asked) - 1]


def awk_selection() -> str:
    """The header's own command, scoped to `artifact`, run on the real catalogue."""
    program = re.search(r"awk '(.+?)' CATALOGUE\.md", CATALOGUE.read_text()).group(1).replace("`chat`", "`artifact`")
    run = subprocess.run(["awk", program, CATALOGUE], capture_output=True, text=True, check=True)
    return run.stdout.rstrip("\n")


@pytest.mark.starts_process
def test_the_tool_asks_a_bare_model_and_prints_its_paragraph(tmp_path: Path) -> None:
    """The shim as a session runs it, on a diff that is not UTF-8, down to the program it starts."""
    fake = tmp_path / "bin" / "claude"
    fake.parent.mkdir()
    fake.write_text(FAKE_CLAUDE)
    fake.chmod(0o755)
    done = subprocess.run([str(SHIM), "--model", "sonnet", "--effort", "low"], input=DIFF.replace("world", "w\xf6rld").encode("latin-1"),
                          capture_output=True, timeout=120, cwd=tmp_path,
                          env={**os.environ, "PATH": f"{fake.parent}:{os.environ['PATH']}", "FAKE_DIR": str(tmp_path), "CLAUDECODE": "1",
                               "MODEL_RUNS_LOG": str(tmp_path / "runs.jsonl"), "XDG_STATE_HOME": str(tmp_path / "state")})
    assert (done.returncode, done.stdout) == (0, b"The greeting now names the world.\n"), done.stderr
    assert "w\ufffdrld" in (tmp_path / "stdin").read_text()
    argv = (tmp_path / "argv").read_text().split("\0")[:-1]
    flag = lambda name: argv[argv.index(name) + 1]
    assert argv[0] == "-p" and (flag("--model"), flag("--effort")) == ("sonnet", "low")
    assert flag("--system-prompt").endswith("# Rules\n\n" + awk_selection())
    bare = bare_flags()
    at = argv.index(bare[0])
    assert argv[at:at + len(bare)] == bare, "the call is not a `model-runs run --bare` one"
    assert (tmp_path / "cache").read_text() == "1", "the call writes its cache at the 5-minute rate"
    assert (tmp_path / "within").read_text() == "", "the call is a session of its own"
    assert (tmp_path / "cwd").read_text().strip() != str(tmp_path) and (tmp_path / "ls").read_text() == "", "no project file is in reach"
    [logged] = [json.loads(line) for line in (tmp_path / "runs.jsonl").read_text().splitlines()]
    assert (logged["site"], logged["kind"], logged["because"], logged["model"], logged["end"]) == ("change-summary", "pass-on", "first", "sonnet", "success"), "the call left no line in the model-runs log"


FIXTURE = """# Tells

## Content

- `3` `both` **A rule.** Its first line.
  Before: "indented continuation". After: "rides with its rule".

- `13` `chat` **A rule for replies.** Dropped.

## Style

- `51` `artifact` **A rule for files only.** Kept.
"""


def test_chat_rules_stay_out_of_the_selection() -> None:
    assert artifact_rules(FIXTURE) == (
        '- `3` `both` **A rule.** Its first line.\n'
        '  Before: "indented continuation". After: "rides with its rule".\n\n'
        '- `51` `artifact` **A rule for files only.** Kept.'
    )


def test_a_catalogue_with_no_artifact_rules_fails() -> None:
    with pytest.raises(Failure):
        artifact_rules(FIXTURE.replace("`both`", "`chat`").replace("`artifact`", "`chat`"))


def test_opus_at_medium_unless_the_environment_says_another(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CHANGE_SUMMARY_MODEL", raising=False)
    monkeypatch.delenv("CHANGE_SUMMARY_EFFORT", raising=False)
    assert Args() == Args(model="opus", effort="medium")
    monkeypatch.setenv("CHANGE_SUMMARY_MODEL", "haiku")
    monkeypatch.setenv("CHANGE_SUMMARY_EFFORT", "low")
    assert Args() == Args(model="haiku", effort="low")


def test_a_paragraph_at_the_cap_is_kept() -> None:
    model = Model(words(150))
    assert summarize(DIFF, model) == words(150)
    assert [prompt for _, prompt, _ in model.asked] == [DIFF]


def test_a_paragraph_past_the_cap_is_asked_for_again() -> None:
    model = Model(words(151), "A shorter paragraph.")
    assert summarize(DIFF, model) == "A shorter paragraph."
    (first, *_), (again, prompt, _) = model.asked
    assert prompt.startswith(DIFF) and "151 words" in prompt and again == first
    assert [because for *_, because in model.asked] == ["first", "checks"]


def test_a_paragraph_still_past_the_cap_after_the_retry_fails_with_it() -> None:
    model = Model(words(200), words(151))
    with pytest.raises(Failure, match=f"ran 151 words.*\n{words(151)}$"):
        summarize(DIFF, model)


def test_an_empty_diff_fails_before_any_model_call(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(b" \n\n")))
    monkeypatch.setattr(sys, "argv", ["change-summary"])
    with pytest.raises(SystemExit, match="^change-summary: no diff on stdin$"):
        change_summary.main()
    assert capsys.readouterr().out == ""


# Each is a `model-runs` that gives no paragraph, and what the failure says of it.
NO_PARAGRAPH = {
    "a call that failed": ('echo "rate limited: $*" >&2; exit 3', "exited 3: rate limited: .*--because checks"),
    "a call that failed and said so on stdout": ("echo credit is out; exit 1", "exited 1: credit is out"),
    "an empty answer": ("echo", "no paragraph"),
    "a call past its timeout": ("exec sleep infinity", "timed out"),
}


@pytest.mark.starts_process
@pytest.mark.parametrize("script, why", NO_PARAGRAPH.values(), ids=NO_PARAGRAPH)
def test_a_model_that_gives_no_paragraph_fails_with_its_reason(tmp_path: Path, script: str, why: str) -> None:
    stand_in = tmp_path / "model-runs"
    stand_in.write_text(f"#!/bin/sh\n{script}\n")
    stand_in.chmod(0o755)
    with pytest.raises(Failure, match=why):
        ask("opus", "medium", "A system prompt.", DIFF, "checks", model_runs=stand_in, timeout=0.5 if "sleep" in script else 60)


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-v"]))
