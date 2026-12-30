#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# dependencies = ["tyro", "pyyaml", "markdown-it-py[linkify]"]
# ///
"""Have models sort the user's messages of the month, and draw up from it the part of a retro's page on how they prompt.

A small model says of every message what it does, at which level, in which mood, what became of its steering and whether
they had said it before. A stronger one sorts {sample} of them again, and guesses the steering ones among those from what stood
before them. It then sorts, each into groups it finds itself, the messages in which they were annoyed, those that brought
something, and those that said something again.

It reads `prompting/messages.jsonl` and `prompting/answers.json` in a retro's run directory and writes `prompting.json`, which
the page draws, and `prompting/evidence.md`, the same as the retro's later stages read it.
Each answer is kept in `prompting/readings.jsonl` as it comes, by what was asked, so nothing is asked twice, also not in a
later run: one that was stopped goes on where it was.

A call that brought no answer says nothing of its messages. Once {beside} in a row, or all that were left, brought none, the line
is taken for dead: it waits and tries again, for {give_up} hours in all. A message whose answer cannot be used is asked about {tries} times,
and is unread after that.
Exits 1, saying how many are left, where the line stayed dead or more than {most_unread} % of a step stayed unread.

Examples:

    read_messages.py ~/.local/share/retro/agents/runs/2026-12-26T031500Z
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import tyro

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import prompting  # noqa: E402

MODEL_RUNS = HERE.parent / "model-runs" / "model-runs"
SAMPLE = 150
BESIDE = 10  # model runs at once
TRIES = 3
PAUSES = (60, 120, 300, 600)  # seconds between two looks at a dead line, the last again and again: no event tells of its return
GIVE_UP = 4 * 3600  # seconds waited in all
MOST_UNREAD = 5  # percent; up to FEW of a step may stay unread whatever their share
FEW = 2
GUESSABLE = 200  # characters that stood before a message, under which there is nothing to guess from


@dataclass(frozen=True)
class Step:
    """One question put to a model about many things, some at a time."""
    model: str
    effort: str
    system: str
    field: str
    """Where the answer holds its list: an entry per thing asked about, by its number `n`, or all of them in order."""
    batch: int
    usable: Callable[[object], bool]
    timeout: int = 240

    def key(self, shown: str) -> str:
        return hashlib.sha256("\0".join((self.model, self.effort, self.system, shown)).encode()).hexdigest()[:20]


def sorts(got: object) -> bool:
    return (isinstance(got, dict) and isinstance(got.get("does"), list) and bool(got["does"]) and all(one in prompting.DOES for one in got["does"])
            and got.get("level") in prompting.LEVELS and got.get("mood") in prompting.MOODS and got.get("steer") in prompting.STEERS
            and isinstance(got.get("again"), bool))


SORT_SYSTEM = """You sort messages a user typed or dictated to their coding agents. Each comes with the end of the agent's text before it and what followed. Judge the user's message. Swearing by itself is not anger.
For each give:
does: the one or two things the message mainly does, of: answers (settles a question they were asked), go (waves through, says continue or merge, adds nothing), starts (sets off a new piece of work), clarify (asks what the agent meant), asks (wants facts, evidence or more detail), idea (gives a direction or an idea of what to build or how), taste (judges quality, look or wording), corrects (says something is wrong, false or not what they asked), supplies (gives a fact, file or output the agent lacked).
level: intent (what it is for, what they want to reach), design (the shape or approach), detail (one concrete thing: a name, a line, a value, a command), none.
mood: pleased, neutral, annoyed, angry.
steer: if the message pushes the work in some direction, what became of it as far as the following shows: better (the agent changed course and it held or they were content), same (nothing changed, or the agent was doing it already), worse (it led astray or was taken back), unclear; none if it does not steer.
again: true if they say something they visibly said before, or a rule the agent already had.
Answer with JSON: {"m": [{"n": 1, "does": ["..."], "level": "...", "mood": "...", "steer": "...", "again": false}, ...]}, one entry per message, in order."""
SORT = Step("claude-sonnet-5-6", "low", SORT_SYSTEM, "m", 15, sorts)
AGAIN = Step("claude-opus-5-6", "medium", SORT_SYSTEM, "m", 15, sorts)
GUESS = Step("claude-opus-5-6", "low", """Each entry is the end of what a coding agent wrote to the user, an expert who directs many agents, wants things simple, fast and well built, and dislikes text. Write what the user says next, in one or two sentences of substance: their decision, objection, idea or question.
Answer with JSON: {"guess": ["...", ...]}, one per entry, in order.""", "guess", 10, lambda got: isinstance(got, str) and bool(got.strip()))
COMPARE = Step("claude-opus-5-6", "low", """For each entry compare a guess with what the user really said. same: acting on the guess would have given them what they asked for. part: some of it. no: something else.
Answer with JSON: {"v": ["same"|"part"|"no", ...]}, one per entry, in order.""", "v", 10, lambda got: got in prompting.GUESSED)

ASKED = {
    "annoyed": "These are the messages of a month in which the user was annoyed or angry with their coding agents. What set them off? Sort each into one cause, of causes you find yourself, 4 to 7 of them, each about what the agent did.",
    "supplies": "In these messages the user gave their coding agents a fact, a file, a screenshot or an output they lacked. Sort each by what it was and whether an agent with a shell, a browser, their files and their other sessions could have got it itself: 4 to 7 groups you find yourself, each name saying whether it was fetchable, and `fetchable` saying it too.",
    "again": "In these messages the user said something they had said before, or a rule their agents already had. What did they have to repeat? 4 to 7 groups you find yourself.",
}


def grouping(key: str, held: int) -> Step:
    """The step that sorts `held` messages, asked about as one thing."""
    return Step("claude-opus-5-6", "medium", ASKED[key] + """ Plain words, a group's name at most 9 words, few groups where there are few messages. The user reads the names, so a name calls them "you": "your laptop", "misread you", "what you saw", and never "the user", they, them or their.
A message that on reading is no case of this goes to `no_case`: never make a group of such messages, whatever they share.
Answer with JSON: {"sorted": [{"groups": [{"name": "...", "ids": [...], "best": <the id of the clearest short example>, "fetchable": false}], "no_case": [...]}]}. Every message is once in one group or in `no_case`.""",
                "sorted", 1, lambda got: groups_right(got, held), timeout=600)


IN_THE_THIRD_PERSON = re.compile(r"\b(he|him|his|the user(?! interface))\b", re.I)  # the page speaks to its reader; they may be the agents


def groups_right(got: object, held: int) -> bool:
    """Whether no message is in two places and next to none of the `held` in no place, and each group has a name
    that speaks to the user rather than of them, and an example of its own."""
    try:
        placed = [i for g in got["groups"] for i in g["ids"]] + got["no_case"]  # type: ignore[index]
        return (len(placed) == len(set(placed)) and set(placed) <= set(range(held)) and (held - len(placed)) * 100 <= MOST_UNREAD * held
                and all(g["name"].strip() and not IN_THE_THIRD_PERSON.search(g["name"]) and g["best"] in g["ids"] for g in got["groups"]))  # type: ignore[index]
    except (KeyError, TypeError, AttributeError):
        return False


# ── asking ───────────────────────────────────────────────────────────────────

Ask = Callable[[Step, str, str], str | None]
"""What the model answers to a prompt under a step's system prompt, asked for the reason given (`model-runs run --because`); None
where the call brought no answer."""


class Reading:
    """The answers so far, and the asking for those still missing. Several steps may ask at once."""

    def __init__(self, kept: Path, ask: Ask, sleep: Callable[[float], None] = time.sleep) -> None:
        self.kept, self.ask, self.sleep = kept, ask, sleep
        self.lock = threading.Lock()
        self.pool = ThreadPoolExecutor(BESIDE)
        self.got: dict[str, object] = {}
        self.silent = 0  # calls in a row that brought no answer
        written = kept.read_text() if kept.is_file() else ""
        if written and not written.endswith("\n"):  # the line a killed run was writing
            with kept.open("a") as f:
                f.write("\n")
        for line in written.splitlines():
            try:
                one = json.loads(line)
            except ValueError:
                continue
            self.got[one["key"]] = one["got"]

    def answers(self, step: Step, shown: Sequence[str]) -> list[object | None]:
        """What the model said of each of `shown`, None of one that stayed unread; exits where too many did."""
        keys = [step.key(one) for one in shown]
        tries = dict.fromkeys(keys, 0)
        why = dict.fromkeys(keys, "first")  # what became of the last call on each, as `model-runs run --because` names it
        text = dict(zip(keys, shown))
        waited = 0.0
        pause = iter(PAUSES)
        while todo := [k for k in text if k not in self.got and tries[k] < TRIES]:
            batches = [todo[i:i + step.batch] for i in range(0, len(todo), step.batch)]
            because = lambda batch: min((why[k] for k in batch), key=("checks", "cut-off", "first").index)
            came = list(self.pool.map(lambda batch: self.batch(step, batch, [text[k] for k in batch], because(batch)), batches))
            for batch, answered in ((b, a) for b, a in zip(batches, came) if a is not None):
                for k in batch:
                    tries[k] += answered
                    why[k] = "checks" if answered else "cut-off"
            if any(came):
                waited, pause = 0.0, iter(PAUSES)
                continue
            if waited >= GIVE_UP:
                sys.exit(f"no answer for {waited / 3600:.0f} hours; {len(todo)} of {len(text)} left")
            seconds = next(pause, PAUSES[-1])
            print(f"no answer to {len(batches)} calls, trying again in {seconds} s", file=sys.stderr, flush=True)
            self.sleep(seconds)
            waited += seconds
            self.silent = 0
        unread = sum(k not in self.got for k in text)
        if unread and (unread == len(text) or unread > max(FEW, MOST_UNREAD * len(text) / 100)):
            sys.exit(f"{unread} of {len(text)} stayed unread after {TRIES} answers each")
        return [self.got.get(k) for k in keys]

    def batch(self, step: Step, keys: list[str], shown: list[str], because: str) -> bool | None:
        """Ask about one batch and keep what can be used; whether an answer came, None where the dead line was not asked."""
        if self.silent >= BESIDE:
            return None
        answer = self.ask(step, "\n\n".join(f"### {n}\n{one}" for n, one in enumerate(shown, 1)), because)
        with self.lock:
            self.silent = 0 if answer is not None else self.silent + 1
            if answer is None:
                return False
            good = {k: got for k, got in zip(keys, entries(answer, step.field, len(keys))) if step.usable(got)}
            self.got |= good
            with self.kept.open("a") as f:
                f.write("".join(json.dumps({"key": k, "got": got}, ensure_ascii=False) + "\n" for k, got in good.items()))
        return True


def entries(answer: str, field: str, asked: int) -> list:
    """What the answer says of each thing asked about, None where it says nothing: by the numbers its entries carry, or
    by their order where there is one for each."""
    try:
        listed = json.loads(re.search(r"\{.*\}", answer, re.S)[0])[field]  # type: ignore[index]
    except (ValueError, TypeError, KeyError):
        return []
    if not isinstance(listed, list):
        return []
    if numbered := {one["n"]: one for one in listed if isinstance(one, dict) and isinstance(one.get("n"), int)}:
        return [numbered.get(n) for n in range(1, asked + 1)]
    return listed if len(listed) == asked else []


STARTING = threading.Lock()  # held while a model run is started, and for good once the reading is stopped


def ask_model(step: Step, prompt: str, because: str) -> str | None:
    with STARTING:
        run = subprocess.Popen([str(MODEL_RUNS), "run", "--site", "retro-read-messages", "--kind", "understand", "--because", because,
                                "--model", step.model, "--effort", step.effort, "--bare",
                                "--apart", "--unsaved", "--timeout", str(step.timeout), "--system-prompt", step.system],
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    answer, said = run.communicate(prompt)
    if run.returncode != 0:
        print(f"no answer: {said.strip()[-300:]}", file=sys.stderr, flush=True)
        return None
    return answer


# ── the reading ──────────────────────────────────────────────────────────────


def shown(m: dict) -> str:
    return f"AGENT BEFORE: …{m['before']}\nUSER: {m['text'][:1800]}\nAFTER:\n{m['after']}"


def sampled(said: Sequence[dict]) -> list[dict]:
    """The messages sorted twice: the same ones from run to run, as long as they are in the month."""
    return sorted(said, key=lambda m: SORT.key(shown(m)))[:SAMPLE]


def guessed(reading: Reading, sample: Sequence[dict], again: Sequence[dict | None]) -> list[tuple[dict, dict]]:
    """An agent's guess at each steering message of the sample, and how near it came."""
    steering = [m for m, got in zip(sample, again) if got and got["steer"] != "none" and len(m["before"]) > GUESSABLE]
    guesses = [(m, guess) for m, guess in zip(steering, reading.answers(GUESS, [m["before"] for m in steering])) if guess]
    hits = reading.answers(COMPARE, [f"GUESS: {guess}\nTHE USER SAID: {m['text'][:1200]}" for m, guess in guesses])
    return [(m, {"guess": guess, "hit": hit}) for (m, guess), hit in zip(guesses, hits) if hit]


def read(run: Path, reading: Reading) -> dict:
    """The part of the page, from what `run` holds."""
    said = [json.loads(line) for line in (run / prompting.MESSAGES).read_text().splitlines()]
    sample = sampled(said)
    with ThreadPoolExecutor(2) as pool:  # neither waits for the other
        first = pool.submit(reading.answers, SORT, [shown(m) for m in said])
        again = reading.answers(AGAIN, [shown(m) for m in sample])
        guesses = guessed(reading, sample, again)
        got = first.result()
    known = [{**m, **one} for m, one in zip(said, got) if one]
    place = {(m["session"], m["at"], m["text"]): i for i, m in enumerate(known)}

    def placed(sorted_again: Sequence[tuple[dict, dict | None]]) -> dict[int, dict]:
        return {i: got for m, got in sorted_again if got and (i := place.get((m["session"], m["at"], m["text"]))) is not None}

    def groups(key: str) -> dict | None:
        held = [m for m in known if prompting.SORTED[key](m)]
        listed = "\n".join(f"[{i}] agent: …{m['before'][-220:]!r} USER: {m['text'][:420]!r}" for i, m in enumerate(held))
        return reading.answers(grouping(key, len(held)), [listed])[0] if held else None

    with ThreadPoolExecutor(len(prompting.SORTED)) as pool:
        found = {key: g for key, g in zip(prompting.SORTED, pool.map(groups, prompting.SORTED)) if g}
    return prompting.month(known, json.loads((run / prompting.ANSWERS).read_text()),
                           placed(list(zip(sample, again))), placed(guesses), found, unread=len(said) - len(known))


def write(run: Path, reading: Reading) -> str:
    """Read, and write what the run goes on with; what it did, in a line."""
    drawn = read(run, reading)
    (run / prompting.HANDED_ON).write_text(prompting.evidence(drawn))
    (run / prompting.CHARTS).write_text(json.dumps(drawn, ensure_ascii=False) + "\n")
    return f"read {drawn['messages']} messages, {drawn['unread']} left unread"


def stop(*_: object) -> None:  # pragma: no cover: ends the process it runs in; test_a_reading_that_is_stopped_ends_its_model_runs holds it
    """End the model runs under way, wait until each has logged its end, and exit."""
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    STARTING.acquire()
    os.killpg(0, signal.SIGTERM)
    try:
        while True:
            os.waitpid(-1, 0)
    except ChildProcessError:
        os._exit(128 + signal.SIGTERM)


def main() -> None:
    def command(run: tyro.conf.Positional[Path]) -> None:
        """
        Args:
            run: The retro's run directory.
        """
        print(write(run, Reading(run / prompting.READINGS, ask_model)))

    if os.getpgrp() == os.getppid():  # uv's, which a stage starts in a group of its own
        signal.signal(signal.SIGTERM, stop)  # pragma: no cover: test_a_reading_that_is_stopped_ends_its_model_runs holds it
    tyro.cli(command, description=__doc__.format(sample=SAMPLE, beside=BESIDE, give_up=GIVE_UP // 3600, tries=TRIES, most_unread=MOST_UNREAD))


if __name__ == "__main__":
    main()
