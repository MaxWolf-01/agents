"""The light review a turn record's prose gets when the agent writes it, while the turn still runs, or
as the turn ends where the shell wrote it.

A fresh model, MODEL at EFFORT, reads the records the turn wrote against the rules of
../writing-for-humans/CATALOGUE.md tagged `chat` or `both`, the selection that file's header
states, seeing what the page's reader has seen: the earlier records, each after the user's messages
it answered, and the messages this record answers. The records under review are the turn's own and,
where the transcript shows this turn writing it, session.md, whose title heads the page. A turn that
wrote no record and ended on a chat message gets the same review of that message, read after every record.
Tool calls are not on the page, so the reviewer never sees them. Where the session keeps a plan, the
reviewer reads it too, as it stands as the turn ends, and may add one finding where the records contradict it. A second
model call, beside it, checks what the user sees of the turn's record rather than its wording (SEEN_SYSTEM): each
question and to-do card read alone, as the page's dialog shows it, and a change or an explanation told where a render
would show it. The record's shape, as
RULES.md gives it to the agent, is exempt as structure. It answers against a JSON schema; a
finding whose quote is in no record under review is dropped, and at most MOST prose findings go back to the agent;
the check of what the user sees sends back every card it finds wanting, one finding each, since a card it leaves out
goes unreviewed.

Fails open: either reviewer that errors, times out or answers off the schema finds nothing. Every
review is one JSON line in LOG, carrying the session id and the record as it was
reviewed; the hooks log their own decisions there too.
"""

import contextlib
import json
import os
import re
import subprocess
import time
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import UTC, datetime
from typing import TypeVar
from pathlib import Path

from session_page import Session, Turn

HERE = Path(__file__).resolve().parent
CATALOGUE = HERE.parent / "writing-for-humans" / "CATALOGUE.md"
MODEL_RUNS = HERE.parent / "model-runs" / "model-runs"  # every model run goes through it, one line each in its log
MODEL = "claude-opus-5-5"
EFFORT = "low"
# The limit model-runs sets on the model call, and the caller's on model-runs, which leaves it time to write its
# line; both under the write and Stop hooks' timeouts in ../../hooks/hooks.json, so a slow reviewer fails open
REVIEWER_TIMEOUT_S = 45
WRAPPER_TIMEOUT_S = 55
MOST = 3  # prose findings handed back per record, besides at most one on the plan
PLAN = "plan"  # the rule id of a finding on the plan
CARD, SHOW = "card", "show"  # the rule ids of the findings on what the user sees
T = TypeVar("T")  # a review's answer, as `outcome` passes it through
REVIEWED = ("feedback", "clean", "failed")  # the log's decisions a model call was made for
LOG = Path.home() / "logs" / "session-page" / "log.jsonl"  # the review's decisions and the hooks', one JSON line each

RULES = HERE / "RULES.md"  # its turn-record section is the shape the reviewer exempts
SHAPE = "## The turn record"

SYSTEM = """You review the prose of the records a coding agent writes as a turn ends, which its user reads rendered on a web page. Review it against the rules below, as a careful human editor would.

The input is the session as the page's reader has read it: each earlier turn as the user's messages inside <user> tags and the agent's record inside <turn> tags, then the user's messages this record answers, then the record under review inside <record> tags. Where the agent rewrote the session's own record this turn (session.md: the session's title as its H1), it comes first, in <record> tags of its own. Review the text inside <record> tags and nothing else; the rest is what the reader already knows. Where the turn wrote no record and ended on a chat message, that message is the record under review: the page shows it as the turn's reply.

Report at most three findings, the ones that cost the reader most. Each quotes a short excerpt of one record verbatim, names the rule it breaks by id, and says in a few words what is wrong. When in doubt, leave it out; no findings is a good answer.

# The plan

Where the input ends with the session's plan inside <plan> tags (the agent's steps, one a line: `wait`, `doing`, `next` or `done`, then the step, then fields such as `waits Q3` or `settles A2`), you may add one more finding, rule `plan`, where the records and the user's messages contradict the plan: a step still `doing`, `next` or `wait` that a record says is done, shipped or dropped; a step waiting on a question or to-do that has been answered; a question or to-do a record puts to the user that no open step names, while the plan has open steps; or work a record says is under way that no step names. Quote the plan's line, or the record's where the plan lacks a step, and say what the plan should say. A plan that is terse, or silent on something minor, is no finding.

# The record's shape

The structure the shape below requires is not prose, so never flag it; code, file paths, commands, identifiers and tables are not prose either. The agent writing the record was given its shape in these words:

{shape}

# Rules

{rules}"""

SCHEMA = {
    "type": "object",
    "properties": {
        "findings": {
            "type": "array",
            "maxItems": MOST + 1,
            "items": {
                "type": "object",
                "properties": {"rule": {"type": "string"}, "quote": {"type": "string"}, "note": {"type": "string"}},
                "required": ["rule", "quote", "note"],
            },
        }
    },
    "required": ["findings"],
}


SEEN_SYSTEM = """You check what the user of a coding agent sees of a turn record the agent wrote, which they read rendered on a web page. Two checks, and nothing about wording: a separate review reads the prose.

The input is the session's earlier records inside <turn> tags, then the record under review inside <record> tags, then each question and to-do of that record again inside its own <card> tags. A record that is the chat message a turn ended on has no cards, so only the second check applies to it.

# Cards

A card is a question the user rules on, or a thing they do, exactly as the page shows it: alone, in a dialog opened from the page's task list, often before they read the turn and sometimes instead of it. Read each card as a reader who has seen nothing but that card: not the record, not the earlier turns, not the files the agent read. The card fails where that reader could not rule or act from it without asking:

- it names what it asks about without saying what that is and why it exists: a tool, a page, a rule, a ticket, a tag, a coined term or a comparison that only an earlier turn, the rest of the record or a file explains;
- it names an example, a file, a run or a past case as its evidence without saying what happened in it, so the reader cannot tell what the example shows about the choice;
- an option does not say what taking it changes in what the user sees or uses;
- it leans on something too large for the card (a design, a diff, a comparison of how things look, a run's numbers) and links no artefact that shows it.

Report at most one finding per card: its tag, a quote of the card's line that fails, and what the card must add, in a sentence. A card that reader can rule from is no finding, however short.

# What the record shows

The record fails where it tells the user what a page, the hub, a status line, or the output of a command, a skill or a hook looks like after a change the turn made or landed, and links nothing that shows it, before and after; or where it explains in paragraphs how parts fit or how a flow runs and links no figure. A review page shows the code alone, so it does not count. No finding where the record links a render or a running preview of the change, where an earlier turn linked one of the same change, or where the change is a typo, a rename, or a keybinding stated with what it does. Report at most one finding, check `show`, tag `record`, quoting the record's line that tells it, and say what render to link."""

SEEN_SCHEMA = {
    "type": "object",
    "properties": {
        "findings": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"check": {"enum": ["card", "show"]}, "tag": {"type": "string"},
                               "quote": {"type": "string"}, "note": {"type": "string"}},
                "required": ["check", "tag", "quote", "note"],
            },
        }
    },
    "required": ["findings"],
}

CARD_RULE = ("- `card` **A card the user cannot rule from alone.** The page shows each question and to-do as a card on its "
             "own, often the only part of the turn the user reads; the session page's rules, The turn record, say what a "
             "card carries.")
SHOW_RULE = ("- `show` **Told where a render would show it.** Link the render the change or the explanation needs (`/mx:show`'s "
             "`WHAT-TO-SHOW.md`): the output on the old and the new side by side, or a concept figure. A review page "
             "shows the code alone.")

REPLY = "the turn's last chat message"  # what the review's feedback calls a reply under review

CARD_SECTIONS = ("Questions", "To do")
CARD_ITEM = re.compile(r"- \[([QA]\d+)\]")


def feedback_on(session: Session, turn: Turn) -> str:
    """What the agent is sent back with for `turn`'s record: the reviewer's findings that quote
    it, at most MOST, and the text of each rule they cite; empty where none holds. Logged either
    way."""
    under = {str(path): path.read_text() for path in under_review(session, turn)}
    earlier = [t for t in session.turns if t.number < turn.number]
    return reviewed(session, earlier, turn.messages, under, as_read(session, turn))


def feedback_on_reply(session: Session, reply: str, messages: tuple[str, ...]) -> str:
    """What the agent is sent back with for the chat message a turn that wrote no record ended on, answering
    `messages`: the review a record gets, of the reply read after every record."""
    return reviewed(session, list(session.turns), messages, {REPLY: reply}, {"reply": reply})


def reviewed(session: Session, earlier: list[Turn], messages: tuple[str, ...], under: dict[str, str], read: dict) -> str:
    """The findings on `under`, each text by the name its feedback calls it, its last the turn's own, as the reader
    reads it after the `earlier` records and the `messages` it answers; logged either way, with `read`."""
    names, texts = list(under), list(under.values())
    plan = plan_of(session.directory)
    t0 = time.monotonic()

    def prose_review() -> tuple[str, list]:
        rules = chat_rules(CATALOGUE.read_text())
        prompt = reviewer_input(earlier, messages, texts, plan)
        return rules, review(SYSTEM.format(shape=record_shape(RULES.read_text()), rules=rules), prompt)

    with ThreadPoolExecutor(2) as pool:  # the two model calls run at once, so the write waits for the slower alone
        prose = pool.submit(prose_review)
        seen = pool.submit(review, SEEN_SYSTEM, seen_input([t.path.read_text() for t in earlier], texts[-1]), SEEN_SCHEMA, "turn-seen")
        (rules, answer), why = outcome(prose, ("", []))
        seen_answer, seen_why = outcome(seen, [])
    if why and seen_why:  # fail open: a broken reviewer never holds up the page
        log(session.id, decision="failed", why=f"{why}; {seen_why}", ms=ms_since(t0), **read)
        return ""
    kept = keep(answer, texts, plan) + keep_seen(seen_answer, texts[-1])
    dropped = [f for f in answer if f not in kept] + [f for f in seen_answer if as_rule(f) not in kept]
    # a broken prose review logs as `failed`, as it did before the second call, whatever the card check sent back
    decision = "failed" if why else "feedback" if kept else "clean"
    log(session.id, decision=decision, findings=kept, dropped=dropped, ms=ms_since(t0),
        **({"why": why} if why else {}), **({"seen_why": seen_why} if seen_why else {}), **read)
    return feedback(names, kept, rules_by_id(rules) | {PLAN: plan_rule(session.directory), CARD: CARD_RULE, SHOW: SHOW_RULE}) if kept else ""


def outcome(future: Future[T], failed: T) -> tuple[T, str]:
    """A review's answer and an empty reason, or `failed` and the reason it failed: each review fails open alone."""
    try:
        return future.result(), ""
    except Exception as e:  # noqa: BLE001
        return failed, str(e)


def keep(answer: list, texts: list[str], plan: str) -> list[dict]:
    """The findings handed back: at most MOST on the prose, each quoting a record under review, and at most one on the
    plan, quoting the plan or a record. A finding quoting neither is the reviewer's invention, and dropped."""
    def quotes(f: object, within: list[str]) -> bool:
        return isinstance(f, dict) and bool(q := str(f.get("quote") or "").strip()) and any(q in t for t in within)
    on_plan = lambda f: str(f.get("rule")).strip("` ") == PLAN
    prose = [f for f in answer if quotes(f, texts) and not on_plan(f)][:MOST]
    planned = [f for f in answer if plan and quotes(f, [plan, *texts]) and on_plan(f)][:1]
    return prose + planned


def keep_seen(answer: list, record: str) -> list[dict]:
    """The findings on what the user sees that go back, as prose findings are written: at most one per card, each
    quoting that card, and one on the record, quoting it. A finding quoting neither is the reviewer's invention."""
    cards = dict(cards_of(record))
    kept, seen = [], set()
    for f in answer:
        if not isinstance(f, dict) or not (quote := str(f.get("quote") or "").strip()):
            continue
        check, tag = f.get("check"), str(f.get("tag"))
        if check == CARD:
            key, within = (CARD, tag), cards.get(tag, "")
        elif check == SHOW:
            key, within = (SHOW,), record
        else:
            continue
        if quote in within and key not in seen:
            seen.add(key)
            kept.append(as_rule(f))
    return kept


def as_rule(f: dict) -> dict:
    """A finding on what the user sees, under its check's rule id, a card's tag leading its note."""
    lead = f"{f.get('tag')}: " if f.get("check") == CARD else ""
    return {"rule": f.get("check"), "quote": f.get("quote"), "note": lead + str(f.get("note") or "")}


def cards_of(record: str) -> list[tuple[str, str]]:
    """Each question's and to-do's tag and its lines as the record writes them, the item and every line
    indented under it, which is what its card on the page shows."""
    cards: list[tuple[str, list[str]]] = []
    section = ""
    for line in record.split("\n"):
        if heading := re.match(r"##\s+(.+?)\s*$", line):
            section = heading.group(1)
            continue
        if section not in CARD_SECTIONS:
            continue
        if item := CARD_ITEM.match(line):
            cards.append((item.group(1), [line]))
        elif cards and line.startswith(" "):
            cards[-1][1].append(line)
    return [(tag, "\n".join(lines).rstrip()) for tag, lines in cards]


def seen_input(earlier: list[str], record: str) -> str:
    """What the check of what the user sees reads: the earlier records, the record, and its cards."""
    turns = [f"<turn>\n{text.strip()}\n</turn>" for text in earlier]
    cards = [f'<card tag="{tag}">\n{text}\n</card>' for tag, text in cards_of(record)]
    return "\n\n".join([*turns, f"<record>\n{record.strip()}\n</record>", *cards])


def plan_of(directory: Path) -> str:
    """The session's plan as the turn ends, empty where it keeps none."""
    path = directory / "plan"
    return path.read_text() if path.is_file() else ""


def plan_rule(directory: Path) -> str:
    return (f"- `{PLAN}` **The plan contradicts the session.** Bring {directory / 'plan'} in line with what the "
            "records say: a step done goes `done`, a step whose questions were answered stops waiting, an open question "
            "and work under way each have a step.")


def under_review(session: Session, turn: Turn) -> list[Path]:
    """The records `turn`'s review reads: session.md where the transcript shows it written since
    the turn began, then the turn's own."""
    rewritten = session.described is not None and (session.began is None or session.described > session.began)
    return ([turn.path.parent.parent / "session.md"] if rewritten else []) + [turn.path]


def as_read(session: Session, turn: Turn) -> dict[str, str]:
    """The records under review as a log line carries them: the turn's path and text, and
    session.md's text where it is under review."""
    *rewritten, record = under_review(session, turn)
    return {"record": str(record), "text": record.read_text()} | {"session_record": p.read_text() for p in rewritten}


def reviewed_since(session_id: str, when: datetime | None) -> bool:
    """Whether the log has a review of this session after `when`, which is what holds the review to
    once per turn whichever send-back continued it. A line cut short by a concurrent write is
    skipped."""
    if not LOG.exists():
        return False
    with LOG.open() as f:
        for line in f:
            if session_id not in line:
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            if (entry.get("session_id") == session_id and entry.get("decision") in REVIEWED
                    and (when is None or datetime.fromisoformat(entry["ts"]) > when)):
                return True
    return False


def reviewer_input(earlier: list[Turn], messages: tuple[str, ...], texts: list[str], plan: str) -> str:
    """The session as its page shows it, oldest first: the `earlier` records, then the `messages` the texts under
    review answer, the texts fenced last, each in <record>, and the plan."""
    parts = [user_messages(t.messages) + f"\n<turn>\n{t.path.read_text().strip()}\n</turn>" for t in earlier]
    fenced = "".join(f"\n<record>\n{text.strip()}\n</record>" for text in texts)
    parts.append(user_messages(messages) + fenced + (f"\n\n<plan>\n{plan.strip()}\n</plan>" if plan.strip() else ""))
    return "\n\n".join(p.strip() for p in parts)


def user_messages(messages: tuple[str, ...]) -> str:
    return "\n".join(f"<user>\n{m.strip()}\n</user>" for m in messages)


def review(system: str, prompt: str, schema: dict = SCHEMA, site: str = "turn-review") -> list[dict]:
    """The reviewer's findings on `prompt`, from a bare `claude -p` with `system` in place of Claude
    Code's own system prompt, under which the model answers the text instead of reviewing it."""
    proc = subprocess.run(
        [str(MODEL_RUNS), "run", "--site", site, "--json", "--timeout", str(REVIEWER_TIMEOUT_S), "--bare", "--",
         "claude", "-p", "--model", MODEL, "--effort", EFFORT, "--system-prompt", system, "--json-schema", json.dumps(schema)],
        input=prompt, capture_output=True, text=True, timeout=WRAPPER_TIMEOUT_S,
        # FORCE_PROMPT_CACHING_5M (undocumented in Claude Code 2.1.309) writes the cache at the
        # 5-minute rate, 1.25x input instead of the 1-hour 2x; one call, so nothing reads it later.
        env={**os.environ, "FORCE_PROMPT_CACHING_5M": "1"},
    )
    if proc.returncode != 0:
        ended = f"ran past {REVIEWER_TIMEOUT_S}s" if proc.returncode == 124 else f"exited {proc.returncode}"
        # model-runs prints what a claude that reported no result printed, so its stdout says why
        raise RuntimeError(f"claude {ended}: {(proc.stderr.strip() or proc.stdout.strip())[:300]}")
    final = json.loads(proc.stdout)  # claude's result object, which `model-runs --json` prints
    answer = (final.get("structured_output") or {}).get("findings")
    if not isinstance(answer, list):
        raise RuntimeError(f"no findings in reviewer output: {proc.stdout[:300]}")
    return answer


def chat_rules(catalogue: str) -> str:
    """The catalogue's rule blocks tagged `chat` or `both`, whole, headings dropped.

    An empty selection is a broken catalogue, not a clean record: it would let every record
    through as though a model had read it, so it raises into the fail-open path instead.
    """
    kept, keep = [], False
    for line in catalogue.splitlines():
        if line.startswith("#"):
            keep = False
        if line.startswith("- `"):
            keep = line.split()[2] in ("`chat`", "`both`")
        if keep:
            kept.append(line)
    if not any(line.strip() for line in kept):
        raise RuntimeError(f"no rule tagged `chat` or `both` in {CATALOGUE}")
    return "\n".join(kept).rstrip("\n")


def record_shape(rules: str) -> str:
    """The section of the session page's rules under SHAPE, down to the next heading of its level or
    above; a heading inside a fenced block is the example record's own.

    Rules with no such section, or an empty one, raise into the fail-open path, as a catalogue
    with no chat rules does.
    """
    level = SHAPE.split()[0]
    kept: list[str] | None = None
    fence = False
    for line in rules.splitlines():
        if line.startswith("```"):
            fence = not fence
        heading = not fence and re.match(r"#+ ", line)
        if kept is None:
            if line.strip() == SHAPE:
                kept = []
        elif heading and len(heading.group().strip()) <= len(level):
            break
        else:
            kept.append(line)
    if not kept or not "\n".join(kept).strip():
        raise RuntimeError(f"no {SHAPE!r} section in {RULES}")
    return "\n".join(kept).strip()


def rules_by_id(rules: str) -> dict[str, str]:
    """The selected rule blocks keyed by id, each without its scope tag, which tells a reviewer
    where the rule binds and tells the agent reading the findings nothing."""
    blocks = re.split(r"^(?=- `)", rules, flags=re.M)
    return {
        block.split("`")[1]: re.sub(r"^(- `[^`]+`) `[^`]+`", r"\1", block.strip())
        for block in blocks
        if block.startswith("- `")
    }


def feedback(records: list[str], found: list[dict], rules: dict[str, str]) -> str:
    """Each finding under the id of the rule it cites, then the text of each cited rule, once."""
    ids = [str(f.get("rule")).strip("` ") for f in found]
    flagged = [f'- rule {i}: "{f["quote"]}"' + (f' ({f["note"]})' if f.get("note") else "") for i, f in zip(ids, found)]
    cited = [rules[i] for i in dict.fromkeys(ids) if i in rules]
    return "\n".join([
        f"A review of {' and '.join(records)} against the chat prose rules, the session's plan and what the user sees of it flagged these passages:",
        *flagged,
        *(["", "The rules they cite:", *cited] if cited else []),
        "",
        "Where a finding holds, revise its passage, or do the work it says the passage hands the user; keep a passage where its finding does not hold.",
    ])


def log(session_id: str | None, **entry: object) -> None:
    """Fails open: a log that cannot be written never holds up the turn it describes."""
    with contextlib.suppress(OSError):
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with LOG.open("a") as f:
            f.write(json.dumps({"ts": datetime.now(UTC).isoformat(timespec="seconds"), "session_id": session_id, **entry}) + "\n")


def ms_since(t0: float) -> int:
    return int((time.monotonic() - t0) * 1000)
