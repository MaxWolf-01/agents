"""What the checks that call the real Gemini share: agy with this machine's own sign-in, and what a call without an answer
means. Such a check skips where agy itself says the plan's limit is used up, and fails for anything else that kept the
answer away, agy broken among it."""

import os
import shutil
import subprocess
from typing import NoReturn

import pytest

import base_harness  # noqa: F401  (which puts the adapters' own directories on sys.path)
import agy_quota

SPENT = 99
"""Percent of a limit from which on a refused call is the limit's doing: agy refuses a call that would need more than is left."""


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
    """Ends the check where a call gave no whole answer: `said` is what it said instead, `env` what signed_in gave."""
    if not whole:
        usage = subprocess.run(["agy", "usage", "--json"], env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
        unanswered(said, usage.stdout)


def unanswered(said: str, usage: str) -> NoReturn:
    """Skips where `usage`, what `agy usage --json` printed, says a limit of the Gemini models is used up, and fails where
    it says there is some left, or nothing readable."""
    gemini, = (plan for plan in agy_quota.plans_said(lambda: usage) if plan.account == agy_quota.plan_of(""))
    if spent := [limit.window for limit in gemini.limits if limit.used >= SPENT]:
        pytest.skip(f"Gemini's plan is used up ({', '.join(spent)}): {said}")
    pytest.fail(said)
