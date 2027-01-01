#!/usr/bin/env python3
"""A drain's directory with an invented week in it, for a check or a picture of what shows one.

    tests/drained_week.py DIR     writes DIR/state and DIR/jobs, for $DRAIN_DIR and $DRAIN_JOBS
"""

import json
import random
import sys
import time
from itertools import count
from pathlib import Path

HOUR, DAY = 3600, 86400
WEEK = 7 * DAY
TITLES = {
    "videos": ["How a loom reads its cards", "Why bridges hum in the wind", "A lathe from scrap, part 3", "The last paper map of Lisbon", "Tuning a harpsichord by ear", "Soldering without lead", "What a tide table leaves out"],
    "papers": ["Sparse maps of dense places", "Sleep and the pitch of birdsong", "A cheaper way to weigh a cloud", "Two proofs that share a mistake"],
    "reviews": ["The timetable import", "The export to spreadsheets", "The mail queue", "The login page"],
}
SAID = "It holds up, with one doubt.\n\n- A day with a clock change is read as 24 hours.\n- Names with a comma are split in two."
PROMPT = "Use Gemini for the videos and papers, down to 3% by the end of each week. The team needs Helferline, so take no more than a tenth of it. Leave Claude for me."


def write(directory: Path, now: float) -> None:
    """Gemini drained by its limit, Claude about to be wasted, agy Claude used too fast by somebody else, and Helferline calm."""
    dice, runs, lines = random.Random(7), count(1), []
    say = lambda at, kind, who="loop", why="", **fields: lines.append({"at": at, "who": who, "type": kind, "why": why, **fields})
    resets = {"claude/personal": now + 26 * HOUR, "claude/helferline": now + 74 * HOUR, "agy/gemini": now + 62 * HOUR, "agy/3p": now + 100 * HOUR}
    own = {"claude/personal": 41, "claude/helferline": 24, "agy/gemini": 6, "agy/3p": 78}
    used, limits = dict.fromkeys(resets, 0.0), {"until": 0, "by": None, "rate": None, "paused": False, "words": None}
    begins = now - 9 * DAY
    say(begins, "prompt", "max", **{"from": "", "to": PROMPT})
    say(begins + 60, "read_as", "hypervisor", said="Gemini down to 3% each week, for videos and papers. Helferline down to 64%, a tenth more than the team uses. Claude left alone.")
    for budget, until, words in (("agy/gemini", 97, "down to 3% by the end of each week"), ("claude/helferline", 36, "take no more than a tenth of it")):
        say(begins + 60, "limit", "hypervisor", budget=budget, **{"from": limits, "to": {**limits, "until": until, "words": words}})
    at, step = begins + 2 * HOUR, 2 * HOUR
    while at < now - 300:
        for budget, end in resets.items():
            if at + step >= end - WEEK > at:
                used[budget] = 0.0
        for budget, points in own.items():  # by day, and agy Claude in its last two days alone
            awake = 8 <= time.localtime(at).tm_hour < 23
            share = points * step / ((WEEK if budget != "agy/3p" else 4 * DAY) * 15 / 24)
            used[budget] += share * dice.uniform(0.2, 1.8) if awake else 0
        for budget, job, cost, each in (("agy/gemini", "videos", 0.7, 1), ("agy/gemini", "papers", 1.1, 0.4), ("claude/helferline", "reviews", 0.5, 0.25)):
            for _ in range(int(each) if each >= 1 else dice.random() < each):
                if dice.random() < 0.65 and used[budget] < 90:
                    run, item = next(runs), f"{job}-{at:.0f}-{dice.randrange(1000)}"
                    title, failed = dice.choice(TITLES[job]), dice.random() < 0.05
                    say(at + 60, "start", run=run, budget=budget, job=job, entry=None)
                    say(at + 90, "title", run=run, title=title)
                    say(at + step / 2, "end", run=run, outcome="failed" if failed else "done", item=item, title=title, error="the page is behind a login" if failed else None)
                    used[budget] += cost * dice.uniform(0.7, 1.3)
                    if not failed and now - at < 5 * DAY:
                        kept = directory / "state/results" / job / f"{item}.md"
                        kept.parent.mkdir(parents=True, exist_ok=True)
                        kept.write_text(f"item: {json.dumps(item)}\ntitle: {json.dumps(title)}\n---\n{SAID}\n")
        at += step
        say(min(at, now - 60), "reading", read_at=min(at, now - 60), budgets={b: {"used": round(min(u, 100), 1), "resets_at": resets[b] - (WEEK if min(at, now - 60) < resets[b] - WEEK else 0), "five_hour": {"used": 20, "resets_at": now + 2 * HOUR}} for b, u in used.items()})
    for budget, job, new, backfill in (("agy/gemini", "videos", 12, 31), ("agy/gemini", "papers", 4, 0), ("claude/helferline", "reviews", 0, 18)):
        say(now - 120, "left", budget=budget, job=job, new=new, backfill=backfill)
    for run, budget, job, title, ago in ((next(runs), "agy/gemini", "videos", "Where the ferry went in winter", 11), (next(runs), "agy/gemini", "papers", "Counting trees from their shadows", 4)):
        say(now - ago * 60, "start", run=run, budget=budget, job=job, entry=None)
        say(now - ago * 60 + 5, "title", run=run, title=title)
    jobs = directory / "jobs"
    jobs.mkdir(parents=True)
    for name, budgets in {"videos": ["agy/gemini"], "papers": ["agy/gemini"], "reviews": ["claude/helferline"]}.items():
        (jobs / f"{name}.toml").write_text(f'command = "true"\nbudgets = {json.dumps(budgets)}\n')
    (directory / "state").mkdir(exist_ok=True)
    (directory / "state/log.jsonl").write_text("".join(json.dumps(line) + "\n" for line in sorted(lines, key=lambda line: line["at"])))


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1].startswith("-"):
        sys.exit(__doc__.strip())
    write(Path(sys.argv[1]), time.time())
