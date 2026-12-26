"""The critic: a model call that reads one question the notes put to the user, before the user does, and names the
answers missing from it. CRITIC.md is its system prompt.

It sees the question, what it rests on and the text of its artefacts, and nothing of the session. Its answers go into
the notes under HEADING (`section`), where the session weighs them before the record is written.
Whether a question gets a critic is a trial (model-runs/trial.py) whose coin its session and tag fix (`tossed`), so that
the answers to questions that had one can be held against the answers to those that had none (critic_report.py).
"""

import re
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "model-runs"))

import model_call  # noqa: E402
import trial  # noqa: E402
from session_page import strip_tags  # noqa: E402

INSTRUCTIONS = Path(__file__).resolve().parent / "CRITIC.md"
EFFORT = "medium"  # what the study ran at: agent/prototypes/which-of-maxs-answers-are-predictable/ANSWER.md, in the agent repo
TIMEOUT_S = 15  # with model_call.GRACE_S, the 20 seconds more a turn may take for it
ANSWERS = 5
ARTEFACT_CHARS = 20_000  # of one artefact

TRIAL, WITH, WITHOUT = "critic", "with", "without"
KINDS = ("design", "permission", "fact")  # of a question, which RULES.md tells apart
HEADING = "## Answers a critic found missing"
ITEM = re.compile(r"- (Q\d+), asked with ((?:\([a-z]\) ?)+)$")
WEIGHED = "- Weighed:"
TO_WEIGH = (
    "A critic that saw only the question and its artefacts named answers missing from it. They are material, and you know the work: "
    "put one in place of a weaker option, ask something else under the same tag, decide it yourself and take the question out, or let "
    f"it stand. The question ends with no more options than it had. After `{WEIGHED[2:]}` say what you took, which options went, in "
    "their words, and why."
)


@dataclass(frozen=True)
class Found:
    """What a critic answered to one question."""

    letters: tuple[str, ...]  # of the options it was asked with
    answers: list[str]


@dataclass(frozen=True)
class Weighed:
    """A question the critic answered, as the notes hold it."""

    options: int  # how many it was asked with
    account: str  # what the session took, what it dropped and why; empty until it has said


def tossed(session: str, tag: str) -> bool:
    """Whether the coin gives this question a critic."""
    return trial.heads(f"{session} {tag}")


def on(read: bool) -> dict:
    """What the log's line on a question the coin decided says of its side."""
    return trial.on(TRIAL, WITH if read else WITHOUT)


def missing(question: str, artefacts: dict[str, Path]) -> list[str]:
    """The answers missing from `question`, as the notes write it, with its artefacts by the path it names them under.
    Raises one of `model_call.FAILED` where none came."""
    shown = [f'<artefact path="{name}">\n{text}\n</artefact>' for name, path in artefacts.items() if (text := text_of(path))]
    said = model_call.answer(INSTRUCTIONS.read_text(), "\n\n".join([f"<question>\n{question}\n</question>", *shown]),
                             site="critic", effort=EFFORT, timeout_s=TIMEOUT_S)
    if not (answers := [" ".join(item.split()) for item in re.split(r"^- ", said, flags=re.M)[1:]]):
        raise RuntimeError(f"the critic listed no answer: {said.strip()[:300]}")
    return answers[:ANSWERS]


def text_of(path: Path) -> str:
    """What a reader without a browser reads of an artefact; empty for one that is no text."""
    try:
        text = path.read_text()
    except (OSError, UnicodeDecodeError):
        return ""
    if path.suffix == ".html":
        text = strip_tags(re.sub(r"<(script|style)\b.*?</\1>", "", text, flags=re.S | re.I))
    return re.sub(r"\n\s*\n+", "\n\n", text).strip()[:ARTEFACT_CHARS]


# ---- in the notes -----------------------------------------------------------


def section(found: dict[str, Found]) -> str:
    """The notes' section for the questions the critic answered, by tag."""
    items = ["\n".join([f"- {tag}, asked with {' '.join(f'({letter})' for letter in f.letters)}", *(f"  - {a}" for a in f.answers), f"  {WEIGHED}"])
             for tag, f in found.items()]
    return "\n\n".join([HEADING, *items])


def weighed_in(notes: str) -> dict[str, Weighed]:
    """Each question a critic answered, by tag, as `section` wrote it and the session went on."""
    _, _, after = notes.partition(f"\n{HEADING}\n")
    held: dict[str, list[str]] = {}
    options: dict[str, int] = {}
    tag = ""
    for line in re.split(r"^## ", after, flags=re.M)[0].split("\n"):
        if item := ITEM.match(line):
            tag = item.group(1)
            options[tag], held[tag] = item.group(2).count("("), []
        elif tag:
            held[tag].append(line)
    return {tag: Weighed(n, " ".join("\n".join(held[tag]).partition(WEIGHED)[2].split())) for tag, n in options.items()}
