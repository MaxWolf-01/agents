"""The steps a turn takes on the way to what it delivers, and each as the page's log shows it: its
icon's kind, the words its line opens with, what it acted on, its request and result whole.

The page's log reads them from the transcript once a turn ends (`steps_of`); the live hook builds
them from hook events while the turn runs (`live_hook.py`). Only the standard library, since the
live hook imports this on every tool call.
"""

import base64
import hashlib
import json
import os
import re
from collections.abc import Iterable
from dataclasses import dataclass, field, fields
from datetime import datetime
from pathlib import Path

# In a session's directory, beside its page: the images its tool results held, one file each, so that neither the page
# nor the scripts its log loads carry them, and the browser loads one only as the step that holds it is opened.
IMAGES = "log-images"
IMAGE_TYPES = {"image/png": ".png", "image/jpeg": ".jpg", "image/gif": ".gif", "image/webp": ".webp"}


@dataclass(frozen=True)
class Image:
    """An image in a tool result, as the model saw it."""

    media_type: str  # one of IMAGE_TYPES
    data: str  # base64

    @property
    def path(self) -> str:
        """Its file, from the session's directory, named by what it holds: an image read twice is one file."""
        return f"{IMAGES}/{hashlib.sha256(self.data.encode()).hexdigest()[:32]}{IMAGE_TYPES[self.media_type]}"


@dataclass(frozen=True)
class Step:
    """One thing a turn did on the way to what it delivered: a tool call with its result, a text the agent
    wrote, or a thinking block that kept its text. Claude Code stores thinking redacted, so few blocks do."""

    at: datetime
    tool: str  # the tool's name; empty for a text and for thinking
    input: dict = field(default_factory=dict)
    output: str = ""  # the call's result as text, or the text or thinking itself
    failed: bool = False  # the result is an error
    done: datetime | None = None  # when the result came back; None for a text and thinking, or a call with no result yet
    images: tuple[Image, ...] = ()  # the images in the call's result
    said: bool = False  # a text the agent wrote


def steps_of(entries: list[dict]) -> list[Step]:
    """Every tool call, every text and every thinking block with text, oldest first, each call with its result.
    A subagent's own steps are its transcript's, not this one's."""
    results: dict[str, dict] = {}  # what a call's result fills in of its Step
    for entry in entries:
        content = (entry.get("message") or {}).get("content")
        if entry.get("type") == "user" and isinstance(content, list) and "timestamp" in entry:
            for b in content:
                if isinstance(b, dict) and b.get("type") == "tool_result":
                    before = f"{results[str(b.get('tool_use_id'))]['output']}\n\n" if entry.get("more") else ""
                    results[str(b.get("tool_use_id"))] = {
                        "output": before + result_text(b.get("content")), "failed": bool(b.get("is_error")),
                        "done": datetime.fromisoformat(entry["timestamp"]), "images": images_of(b.get("content"))}
    steps = []
    for entry in entries:
        content = (entry.get("message") or {}).get("content")
        if entry.get("type") != "assistant" or entry.get("isSidechain") or not isinstance(content, list) or "timestamp" not in entry:
            continue
        at = datetime.fromisoformat(entry["timestamp"])
        for b in content:
            if b.get("type") == "thinking" and str(b.get("thinking") or "").strip():
                steps.append(Step(at, "", output=b["thinking"]))
            elif b.get("type") == "text" and str(b.get("text") or "").strip():
                steps.append(Step(at, "", output=b["text"], said=True))
            elif b.get("type") == "tool_use":
                steps.append(Step(at, str(b.get("name", "")), b.get("input") if isinstance(b.get("input"), dict) else {},
                                  **results.get(str(b.get("id")), {})))
    return sorted(steps, key=lambda s: s.at)


@dataclass(frozen=True)
class Spent:
    """What a turn, or one piece of it, consumed and produced, as the model sees it: it consumes a
    prompt and a tool's result, and produces its text, its thinking and a tool's request. The
    tokens are the API's own count, one field for each kind it bills at its own rate; the bytes
    are the UTF-8 size of the text."""

    at: datetime
    cache_read_tokens: int = 0  # input a request found in the prompt cache
    cache_write_tokens: int = 0  # input a request wrote to the cache
    input_tokens: int = 0  # input a request neither read from the cache nor wrote to it
    output_tokens: int = 0
    consumed_bytes: int = 0
    produced_bytes: int = 0
    requests: int = 0  # how often the model was asked, each time with the whole context
    context_tokens: int = 0  # the prompt of the last request

    def __add__(self, later: "Spent") -> "Spent":
        both = {f.name: getattr(self, f.name) + getattr(later, f.name) for f in fields(self)[1:]}
        return Spent(min(self.at, later.at), **both | {"context_tokens": later.context_tokens or self.context_tokens})


def spent_of(entries: list[dict]) -> list[Spent]:
    """What each entry of the main transcript consumed and produced, oldest first: a user entry's
    bytes, an assistant entry's bytes, and each reply's tokens once. Claude Code writes each block
    of one reply as an entry of its own, each repeating the reply's usage as it stood then, so the
    reply's last entry holds its count."""
    out, usage = [], {}
    for entry in entries:
        message, at = entry.get("message") or {}, entry.get("timestamp")
        if entry.get("isSidechain") or at is None or not isinstance(message, dict):
            continue
        at = datetime.fromisoformat(at)
        content = message.get("content")
        blocks = content if isinstance(content, list) else [{"type": "text", "text": content}] if isinstance(content, str) else []
        size = sum(len(block_text(b).encode()) for b in blocks if isinstance(b, dict))
        if entry.get("type") == "user":
            out.append(Spent(at, consumed_bytes=size))
        elif entry.get("type") == "assistant":
            out.append(Spent(at, produced_bytes=size))
            if isinstance(message.get("usage"), dict):
                reply = message.get("id") or id(entry)
                usage[reply] = (usage.get(reply, (at,))[0], message["usage"])
    for at, u in usage.values():
        count = lambda key: u.get(key) if isinstance(u.get(key), int) else 0
        cached, kept, fresh = count("cache_read_input_tokens"), count("cache_creation_input_tokens"), count("input_tokens")
        out.append(Spent(at, cached, kept, fresh, count("output_tokens"), requests=1, context_tokens=cached + kept + fresh))
    return sorted(out, key=lambda s: s.at)


def block_text(block: dict) -> str:
    """A message block's text as the model reads or writes it: a tool's request as compact JSON, as log.js's
    `JSON.stringify` writes it."""
    kind = block.get("type")
    if kind == "tool_use":
        return json.dumps(block.get("input") or {}, ensure_ascii=False, separators=(",", ":"))
    if kind == "tool_result":
        return result_text(block.get("content"))
    return str(block.get("text") or block.get("thinking") or "") if kind in ("text", "thinking") else ""


def result_text(content: object) -> str:
    """A tool result as text: its text blocks, and a line standing in for each image."""
    if not isinstance(content, list):
        return content if isinstance(content, str) else ""
    return "\n".join(b.get("text", "") if b.get("type") == "text" else f"[{b.get('type')}]" for b in content if isinstance(b, dict))


def images_of(content: object) -> tuple[Image, ...]:
    """The images a tool result holds, in order."""
    sources = [b.get("source") or {} for b in content if isinstance(b, dict) and b.get("type") == "image"] if isinstance(content, list) else []
    return tuple(Image(s["media_type"], s["data"]) for s in sources if s.get("type") == "base64" and s.get("media_type") in IMAGE_TYPES)


def keep_images(images: Iterable[Image], directory: Path) -> None:
    """Write each image's file under the session's `directory`, where it is not there yet. Each lands whole, since the
    live hook and the Stop hook can write the same one at once."""
    for image in images:
        path = directory / image.path
        if path.exists():
            continue
        path.parent.mkdir(exist_ok=True)
        part = path.with_suffix(f".{os.getpid()}.part")
        part.write_bytes(base64.b64decode(image.data))
        part.replace(path)


# The words a step's line opens with, by its tool, and the input field it names what it acted on by.
SUMMARIES = {
    "Bash": ("ran", ("description", "command")),
    "Read": ("read", ("file_path",)),
    "Write": ("wrote", ("file_path",)),
    "Edit": ("edited", ("file_path",)),
    "MultiEdit": ("edited", ("file_path",)),
    "NotebookEdit": ("edited", ("notebook_path",)),
    "Agent": ("subagent", ("description", "prompt")),
    "Task": ("subagent", ("description", "prompt")),
    "Skill": ("skill", ("skill",)),
    "Grep": ("searched", ("pattern",)),
    "Glob": ("listed", ("pattern",)),
    "WebSearch": ("searched the web", ("query",)),
    "WebFetch": ("fetched", ("url",)),
    "ToolSearch": ("tools", ("query",)),
}
# What kind of step a tool's call is, which picks the icon its line shows.
KINDS = {"Bash": "command", "Read": "read", "Grep": "read", "Glob": "read", "Write": "write", "Edit": "write",
         "MultiEdit": "write", "NotebookEdit": "write", "Agent": "subagent", "Task": "subagent", "WebSearch": "web", "WebFetch": "web"}


MARKS = re.compile(r"^\s*(?:#+|>|[-*+])\s+|[*`]|\[(?=[^\]]*\]\()|\]\([^)]*\)")  # what markdown writes around a line's words
FENCED = re.compile(r"^\s*(```|~~~).*?(?:^\s*\1|\Z)", re.M | re.S)


def summary(step: Step) -> tuple[str, str]:
    """A step's line: the words it opens with, and the first line of what it acted on; of a text, the whole
    of it in plain words on one line, without its code."""
    if step.said:
        lines = [MARKS.sub("", line).strip() for line in (FENCED.sub("", step.output).strip() or step.output).splitlines()]
        return "said", " ".join(line for line in lines if re.search(r"\w", line))
    verb, fields = SUMMARIES.get(step.tool, (step.tool.removeprefix("mcp__").split("__")[-1], ()))
    values = [step.input.get(f) for f in fields] or list(step.input.values())
    subject = next((str(v) for v in values if isinstance(v, (str, int, float)) and str(v).strip()), "")
    return verb, subject.strip().splitlines()[0] if subject.strip() else ""


def shown(step: Step) -> dict:
    """A step as the page's log reads it."""
    verb, subject = summary(step)
    return {"kind": "said" if step.said else KINDS.get(step.tool, "other") if step.tool else "thinking", "tool": step.tool, "verb": verb,
            "subject": subject, "input": step.input, "output": step.output, "failed": step.failed,
            "images": [image.path for image in step.images],
            "at": step.at.isoformat(), "done": step.done.isoformat() if step.done else None}
