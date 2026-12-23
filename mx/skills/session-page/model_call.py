"""The one place that knows which model writes and reads for the session page, and how it is reached: a system prompt and
a prompt in, text out, so another base harness changes nothing else here."""

import os
import subprocess
from pathlib import Path

MODEL_RUNS = Path(__file__).resolve().parent.parent / "model-runs" / "model-runs"  # every model run goes through it, one line each in its log
MODEL = "claude-opus-5-6"
GRACE_S = 5  # for model-runs to end the call at its limit and write its line

FAILED = (RuntimeError, OSError)
"""What `answer` raises where no whole answer came."""


def answer(system: str, prompt: str, *, site: str, effort: str, timeout_s: int) -> str:
    """What the model answers to `prompt` under `system`, for the caller the run log knows as `site`. Raises one of
    FAILED, with the reason, where it gave no whole answer."""
    try:
        done = subprocess.run(
            [str(MODEL_RUNS), "run", "--site", site, "--timeout", str(timeout_s), "--bare", "--",
             "claude", "-p", "--model", MODEL, "--effort", effort, "--system-prompt", system],
            input=prompt, capture_output=True, text=True, timeout=timeout_s + GRACE_S,
            # FORCE_PROMPT_CACHING_5M (undocumented in Claude Code 2.1.309) writes the cache at the 5-minute rate, 1.25x
            # input instead of the 1-hour 2x; turns come further apart than either.
            env={**os.environ, "FORCE_PROMPT_CACHING_5M": "1"},
        )
    except subprocess.TimeoutExpired:  # whose own words hold the whole system prompt
        raise RuntimeError(f"the {site}'s model was not ended within {timeout_s + GRACE_S}s") from None
    if done.returncode != 0:
        ended = f"ran past {timeout_s}s" if done.returncode == 124 else f"exited {done.returncode}"
        raise RuntimeError(f"the {site}'s model {ended}: {(done.stderr.strip() or done.stdout.strip())[:300]}")
    return done.stdout
