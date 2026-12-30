"""What the checks that call the real Gemini share: agy with this machine's own sign-in, and what a call without an answer means.

Such a check skips where agy refused the call for a used-up limit and says of its plan that one is.
It fails for anything else that kept the answer away, a broken agy among it."""

import os
import re
import shutil
import subprocess
from collections.abc import Callable
from typing import NoReturn

import pytest

import base_harness  # noqa: F401  (which puts the adapters' own directories on sys.path)
import agy_quota

SPENT = 99
"""Percent of a limit from which on a refused call is the limit's doing: agy refuses a call that would need more than is left."""

REFUSED = "quota|RESOURCE_EXHAUSTED"
"""In each of the ways agy 1.6.2 can word a refusal for a limit, such as "You've reached your weekly quota limit"."""


def signed_in() -> dict[str, str]:
    """The environment a real agy finds its sign-in from: it reads it from the keyring over D-Bus, and a run the
    Makefile starts has no bus but KEYRING_BUS."""
    if shutil.which("agy") is None:
        pytest.skip("no agy on PATH")
    env = dict(os.environ)
    if "KEYRING_BUS" in env:
        env["DBUS_SESSION_BUS_ADDRESS"] = env["KEYRING_BUS"]
    status = subprocess.run(["agy", "login", "--status"], env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
    if status.returncode:
        pytest.skip(f"agy finds no sign-in (KEYRING_BUS: {env.get('KEYRING_BUS', 'none')}), `agy login --status` exited {status.returncode}: {status.stderr.strip()}")
    return env


def answered(whole: bool, said: str, env: dict[str, str]) -> None:
    """Ends the check where a call gave no whole answer: `said` is all it said instead, `env` what signed_in gave."""
    if not whole:
        unanswered(said, lambda: agy_quota.reported(env))


def unanswered(said: str, usage: Callable[[], str]) -> NoReturn:
    """`usage` gives what `agy usage --json` prints."""
    if re.search(REFUSED, said, re.I):
        gemini, = (plan for plan in agy_quota.plans_said(usage) if plan.account == agy_quota.plan_of(""))
        if spent := [limit.window for limit in gemini.limits if limit.used >= SPENT]:
            pytest.skip(f"Gemini's plan is used up ({', '.join(spent)}): {said}")
    pytest.fail(said)
