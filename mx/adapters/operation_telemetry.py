"""Say whether the maker of a base harness may train on what the account's runs send it."""

from base_harness import running
from operation_quota import Unread

ADAPTER_DEFINES = ("telemetry",)


def telemetry_on(model: str) -> bool:
    """Whether the account `model` runs on lets its maker collect what is sent. Raises Unread where that cannot be told."""
    adapter = running(model)
    if "telemetry" not in adapter.IMPLEMENTS:
        raise Unread(f"mx cannot read whether {adapter.name} collects what is sent")
    return adapter.telemetry()
