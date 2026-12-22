"""Start a session whose own automatic mode judges what it does, interactive or for one answer."""

from pathlib import Path

from base_harness import implementing

ADAPTER_DEFINES = ("interactive", "one_shot", "held_up")


def interactive(name: str, prompt: str) -> list[str]:
    """The command line of an interactive session called `name` whose first message is `prompt`."""
    return implementing("open")[0].interactive(name, prompt)


def one_shot(prompt: str) -> list[str]:
    """The command line of a session that prints its answer to `prompt` and ends."""
    return implementing("open")[0].one_shot(prompt)


def held_up(directory: Path) -> str:
    """What may keep an interactive session started in `directory` from its first message; empty where nothing does."""
    return implementing("open")[0].held_up(directory)
