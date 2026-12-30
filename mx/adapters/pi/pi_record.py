"""What pi's extension says of a session for mx's record of it."""

from collections.abc import Callable

from base_harness import loaded_json
from pi import home
from pi_sessions import registry

REGISTRY = ".local/state/mx/pi/running/*.json"
KEPT = "Your message is back in the input box."
CAME = {"new": "clear", "fork": "fork"}


def came_from(event, left: Callable[[], str]) -> tuple[str, str]:
    why, before = CAME.get(event.hook.get("reason") or "", ""), event.hook.get("previous") or ""
    return (why, before) if why and before else ("", "")


def open_in(pid: int) -> list[str]:
    return [entry["session"]] if (entry := loaded_json(registry(home()) / f"{pid}.json")) else []


def titled(event) -> str:
    return event.hook.get("title") or ""


def runs_on(event) -> dict:
    return {field: event.hook[field] for field in ("runs_on", "context", "start") if field in event.hook}
