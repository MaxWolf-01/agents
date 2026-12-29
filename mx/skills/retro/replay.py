#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# dependencies = ["tyro"]
# ///
"""Replay messages of the user's in a retro's run directory: whether an agent's first reply gets nearer to what they wanted
when they word the message another way, or when the agent has a standing instruction it lacked.

It reads `prompting/replays.json`, a list of replays of one to {cases} cases each:

    [{{"id": "R1", "cases": [{{
        "before": "what the agent knew when they wrote, in a few sentences",
        "typed": "their message, verbatim",
        "other": "the same message in the other wording",
        "rule": "or, in place of `other`, the standing instruction",
        "wanted": "what the first reply does where it gets them right, as one checkable statement"}}]}}]

Each case is answered {runs} times as they typed it and {runs} times the other way. A judge that sees one reply and
`wanted` alone says whether the reply does it. `prompting/replayed.json` then holds, by id, the verdict, how many
replies of each side did it, and every reply:

- `changed`: the other way did it more often, by a 95% interval that leaves out zero;
- `no difference`: it did not;
- `failed`: fewer than half the replies of a side came.

A replay that has a verdict is not run again, so a changed case takes a new id; one that failed is.
Exits 1 when a replay failed, 0 otherwise.

Examples:

    replay.py ~/.local/share/retro/agents/runs/2026-12-26T031500Z
"""

from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import tyro

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "model-runs"))
import trial  # noqa: E402

MODEL_RUNS = HERE.parent / "model-runs" / "model-runs"
MODEL = "claude-opus-5-6"
RUNS = 5
CASES = 3
BESIDE = 8  # model runs at once
TIMEOUT = 150  # seconds a reply may take
SIDES = ("typed", "other")
AGENT = ("You are the user's coding agent, working on their laptop with a shell. You see the conversation so far. You cannot act here: "
         "answer them in at most 120 words, saying what you do now.")
JUDGE = ("You judge one reply of an agent against one statement about it. Answer with one word: YES where the reply does "
         "what the statement says, NO where it does not.")

Ask = Callable[[str, str], str]
"""What the model answers to a prompt under a system prompt; empty where no answer came."""


def replay(cases: Sequence[dict], ask: Ask, each: Callable = map) -> dict:
    """One replay's entry in `replayed.json`."""
    def one(job: tuple[int, str]) -> dict:
        number, side = job
        case = cases[number]
        message = (case.get("other") or case["typed"]) if side == "other" else case["typed"]
        rule = f"\nA standing instruction of the user's: {case['rule']}" if side == "other" and case.get("rule") else ""
        reply = ask(AGENT + rule, f"So far: {case['before']}\n\nuser: {message}")
        said = ask(JUDGE, f"The reply:\n\n{reply}\n\nThe statement: {case['wanted']}").strip().upper() if reply else ""
        did = True if said.startswith("YES") else False if said.startswith("NO") else None
        return {"case": number + 1, "side": side, "reply": reply, "did": did}

    replies = list(each(one, [(n, side) for n in range(len(cases)) for side in SIDES for _ in range(RUNS)]))
    did = {side: [r["did"] for r in replies if r["side"] == side and r["did"] is not None] for side in SIDES}
    return {"verdict": verdict(did["typed"], did["other"], len(cases) * RUNS),
            **{side: [sum(did[side]), len(did[side])] for side in SIDES}, "replies": replies}


def verdict(typed: Sequence[bool], other: Sequence[bool], asked: int) -> str:
    if min(len(typed), len(other)) * 2 < asked:
        return "failed"
    _, interval = trial.apart(other, typed)
    return "changed" if interval and interval[0] > 0 else "no difference"


def malformed(replays: list[dict]) -> str:
    """Why the replays cannot be run, or nothing."""
    for r in replays:
        if not r.get("id") or not 1 <= len(r.get("cases", [])) <= CASES:
            return f"{r.get('id') or 'a replay'} needs an id and one to {CASES} cases"
        for case in r["cases"]:
            if lacking := [k for k in ("before", "typed", "wanted") if not case.get(k)]:
                return f"a case of {r['id']} lacks {', '.join(lacking)}"
            if bool(case.get("other")) == bool(case.get("rule")):
                return f"a case of {r['id']} needs either `other` or `rule`"
    return ""


def ask_model(system: str, prompt: str) -> str:
    done = subprocess.run([str(MODEL_RUNS), "run", "--site", "retro-replay", "--kind", "understand", "--because", "first",
                           "--model", MODEL, "--effort", "medium", "--bare", "--apart",
                           "--unsaved", "--timeout", str(TIMEOUT), "--system-prompt", system], input=prompt, capture_output=True, text=True)
    if done.returncode:
        print(f"no answer: {done.stderr.strip()[-300:]}", file=sys.stderr)
    return "" if done.returncode else done.stdout.strip()


def run_replays(run: Path, ask: Ask = ask_model) -> int:
    """Run what `run` lacks a verdict on, and print and keep each; the exit status."""
    replays, kept = json.loads((run / "prompting/replays.json").read_text()), run / "prompting/replayed.json"
    if wrong := malformed(replays):
        sys.exit(wrong)
    held = json.loads(kept.read_text()) if kept.is_file() else {}
    for r in replays:
        if held.get(r["id"], {}).get("verdict", "failed") != "failed":
            continue
        with ThreadPoolExecutor(BESIDE) as pool:
            held[r["id"]] = replay(r["cases"], ask, pool.map)
        kept.write_text(json.dumps(held, ensure_ascii=False, indent=1) + "\n")
    for r in replays:
        got = held[r["id"]]
        print(f"{r['id']}: {got['verdict']}; as typed {got['typed'][0]} of {got['typed'][1]}, the other way {got['other'][0]} of {got['other'][1]}")
    return int(any(held[r["id"]]["verdict"] == "failed" for r in replays))


def main() -> None:
    def command(run: tyro.conf.Positional[Path]) -> int:
        """
        Args:
            run: The retro's run directory.
        """
        return run_replays(run)

    sys.exit(tyro.cli(command, description=__doc__.format(cases=CASES, runs=RUNS)))


if __name__ == "__main__":
    main()
