"""The one place that knows which model writes and reads for the session page, and how it is reached: a system prompt and
a prompt in, text out. The base harness follows from the model's name, so another model is a change to its line of MODELS
alone."""

import subprocess
from pathlib import Path

MODEL_RUNS = Path(__file__).resolve().parent.parent / "model-runs" / "model-runs"  # every model run goes through it, one line each in its log
MODELS = {  # by the site that asks
    "narrator": "claude-opus-5-6",
    "critic": "claude-opus-5-6",
    "critic-report": "claude-opus-5-6",
    "shown": "claude-sonnet-5-6",
    "now-line": "claude-sonnet-5-6",
    "questions": "claude-sonnet-5-6",
}
UNSAVED = {"now-line", "questions"}  # the sites that ask too often to keep each call's session; agy keeps every one, so a site on a model of its leaves this set
KINDS = {"narrator": "pass-on", "critic": "check", "critic-report": "check", "shown": "understand", "now-line": "pass-on", "questions": "understand"}
"""What a call of the site is for, as `model-runs --kind` takes it."""
GRACE_S = 5  # for model-runs to end the call at its limit and write its line

FAILED = (RuntimeError, OSError)
"""What `answer` raises where no whole answer came."""


def answer(system: str, prompt: str, *, site: str, effort: str, timeout_s: int, because: str = "first") -> str:
    """What the model answers to `prompt` under `system`, for the caller the run log knows as `site`, asked for the
    reason given (`model-runs run --because`). Raises one of FAILED, with the reason, where it gave no whole answer."""
    try:
        done = subprocess.run(
            command_of(system, site, effort, timeout_s, because), input=prompt, capture_output=True, text=True, timeout=timeout_s + GRACE_S,
        )
    except subprocess.TimeoutExpired:  # whose own words hold the whole system prompt
        raise RuntimeError(f"the {site}'s model was not ended within {timeout_s + GRACE_S}s") from None
    if done.returncode != 0:
        ended = f"ran past {timeout_s}s" if done.returncode == 124 else f"exited {done.returncode}"
        raise RuntimeError(f"the {site}'s model {ended}: {(done.stderr.strip() or done.stdout.strip())[:300]}")
    return done.stdout


def command_of(system: str, site: str, effort: str, timeout_s: int, because: str = "first") -> list[str]:
    return [str(MODEL_RUNS), "run", "--site", site, "--kind", KINDS[site], "--because", because, "--timeout", str(timeout_s), "--model", MODELS[site], "--effort", effort,
            "--system-prompt", system, "--bare", "--short-cache",  # the cheaper cache to write: no site sends one prompt twice
            *["--unsaved"] * (site in UNSAVED)]
