"""What `model-runs` makes of a run that has ended and of its log. `model-runs --help` says what a line holds.

Usage: model_runs.py finish <log> <stdout> <stderr> <status> <ended> <started> <git dir> <json> <field>=<value>...
       model_runs.py report <log> <since> <repo> <site> <json>
       model_runs.py lacking <log>

finish   appends the run's line to the log, prints what its caller sees and exits with the run's status. <stdout> and
         <stderr> are files, <started> an epoch second, <ended> `stopped`, `timeout` or empty.
         It also writes the line of each earlier run of this log that was killed whole, as `report` does.
lacking  prints the lines on stdin whose id the log does not hold.

`dispatch` stages the adapters and `model-runs` alone on a host, so this is among them, and needs only the standard
library.
"""

import fcntl
import json
import math
import os
import sys
import time
import traceback
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from itertools import groupby
from pathlib import Path

import base_harness
from installed import mx_at

sys.path.append(str(Path(__file__).resolve().parents[1] / "unfinished"))
from unfinished import FAILS_BY, States, lives, process  # noqa: E402

REFUSED = 5  # the status of a run whose prompt a hook refused
BEGUN = "model-runs"  # the state that holds, by id, each run that has begun and has no line yet
KEPT = 2048  # bytes of each output a line without a result holds
# The values `report` uses for the fields a line lacks.
BLANK = {"at": "", "site": "", "repo": "", "ticket": "", "axis": "", "model": "", "effort": "", "session": None, "duration_s": 0, "end": ""}
TOKENS = {"input": "input_tokens", "output": "output_tokens", "cache_read": "cache_read_input_tokens", "cache_write": "cache_creation_input_tokens"}


# ---- a run that has ended -----------------------------------------------------


@dataclass(frozen=True)
class Conclusion:
    line: dict | None  # None where none could be made of what the run printed
    says: tuple[str, ...]  # what the caller is told on stderr
    result: dict | None
    printed: str  # what the run printed beside its events
    status: int

    def shown(self, as_json: bool) -> str:
        """What the caller sees: the answer or its result object, and where no result came what was printed instead,
        which is the error."""
        if self.result is None:
            return self.printed
        if as_json:
            return compact(self.result) + "\n"
        return "" if self.result.get("subtype") == "refused" else (self.result.get("result") or "").removesuffix("\n") + "\n"


def concluded(known: dict, status: int, ended: str, stdout: str, stderr: str, log: Iterable[str]) -> Conclusion:
    """`known` is what the caller knows of the run, as its line's fields; `ended` says what cut the run off, if
    anything did, and `log` holds the lines before this one."""
    says = []
    try:
        reading = base_harness.read_run(known["model"], stdout)
    except Exception:  # a shape its adapter has not met: the output stays as it was printed
        says.append(traceback.format_exc().rstrip())
        reading = base_harness.Reading()
    says += reading.says
    if reading.refused:
        says.append(reading.refused)
    stdout = stdout if reading.events is None else reading.events
    events = list(objects(stdout.split("\n")))
    result = next((event for event in reversed(events) if event.get("type") == "result"), None)
    if result and reading.refused:
        result |= {"subtype": "refused", "is_error": True, "result": "", "error": reading.refused}
    printed = "".join(f"{text}\n" for text in stdout.removesuffix("\n").split("\n") if stdout and not text.startswith('{"type":'))
    try:
        line = share_of(line_of(known, status, ended, events, result or {}, reading.logged), log, own_cost(events))
        if result is None:
            line["printed"] = {"stdout": end_of(printed), "stderr": end_of(stderr)}
        else:
            result["cost_usd"] = line["cost_usd"]
    except Exception as why:
        says.append(f"no line written for this run of {known['site']}: {type(why).__name__}: {why}")
        line = None
    return Conclusion(line, tuple(says), result, printed, status_of(status, ended, result is not None, reading))


def line_of(known: dict, status: int, ended: str, events: list[dict], result: dict, logged: dict) -> dict:
    init = next((e for e in events if e.get("type") == "system" and e.get("subtype") == "init"), {})
    # A message streams as several lines, the last of them the whole message.
    messages = list({e["message"].get("id"): e["message"] for e in events if e.get("type") == "assistant"}.values())
    used = [result["usage"]] if result.get("usage") else [message.get("usage") or {} for message in messages]
    if result.get("modelUsage"):
        ran = {model.get("canonicalModel") or name for name, model in result["modelUsage"].items()}
    else:
        ran = {message.get("model") for message in messages} - {"<synthetic>"}
    api_ms = result.get("duration_api_ms")
    line = {
        **{field: known[field] for field in ("id", "at", "site", "repo", "ticket", "axis")},
        "attempt": int(known["attempt"]) if known["attempt"] else None,
        **{field: known[field] or None for field in ("kind", "because")},
        **{field: known[field] for field in ("range", "host", "model", "effort", "mx", "about")},
        "tried": dict([known["tried"].split("=", 1)]) if known["tried"] else None,
        "session": result.get("session_id") or init.get("session_id"),
        "ran": sorted(ran, key=lambda name: name or ""),
        "cost_usd": result.get("total_cost_usd"),
        "duration_s": known["duration_s"],
        "api_s": None if api_ms is None else number(api_ms / 1000),
        "turns": result.get("num_turns"),
        "tokens": {name: sum(usage.get(reported) or 0 for usage in used) for name, reported in TOKENS.items()},
        "exit": ended or status,
        "end": end_said(result),
    }
    return line | logged | {"tokens": line["tokens"] | logged.get("tokens", {})}


def end_said(result: dict) -> str:
    """Claude Code calls a run that an API error ended a `success` too, and tells it by `is_error` alone."""
    said = result.get("subtype") or "no result"
    return "error" if said == "success" and result.get("is_error") else said


def own_cost(events: list[dict]) -> float | None:
    """What the run cost by the usage of each of its results; None where they do not say."""
    used = [event["model_usage_since_last_result"] for event in events if event.get("type") == "result" and event.get("model_usage_since_last_result")]
    return sum(model["costUSD"] for models in used for model in models.values()) if used else None


def share_of(line: dict, log: Iterable[str], own: float | None) -> dict:
    """The line with cost_usd and api_s cut down to this run's share of the session's running totals, which is what
    claude reports for a resumed session: the totals less those on the session's last line that has them. On the first
    line of a session the cost is the run's `own`, since a fork's total can hold what the session it came from had cost."""
    session, before = line["session"], (0, 0)
    lines = [earlier for earlier in objects(text for text in log if session and session in text) if earlier.get("session") == session]
    for earlier in lines:
        if total_of(earlier)[0] is not None:
            before = total_of(earlier)

    def share(total: float | None, earlier: float | None) -> float | None:
        if total is None:
            return None
        return total if total < (earlier or 0) else rounded(total - (earlier or 0), 7)

    cost = share(line["cost_usd"], before[0]) if lines or own is None else rounded(own, 7)
    return line | {"cost_usd": cost, "api_s": share(line["api_s"], before[1]),
                   "session_cost_usd": line["cost_usd"], "session_api_s": line["api_s"]}


def total_of(line: dict) -> tuple[float | None, float | None]:
    """The session's running totals on a line. One written before session_cost_usd existed holds them in cost_usd and api_s."""
    return (line["session_cost_usd"], line.get("session_api_s")) if "session_cost_usd" in line else (line.get("cost_usd"), line.get("api_s"))


def status_of(status: int, ended: str, answered: bool, reading: base_harness.Reading) -> int:
    if ended:
        return {"stopped": 143, "timeout": 124, "killed": 137}[ended]
    return REFUSED if reading.refused else status or (reading.exit if answered else 1)


def repo_of(git_dir: str) -> str:
    """The repo's name off the common git dir: <repo>/.git in a checkout, <repo>.git in a bare repo whose worktree this
    is (a worker host's), the same rule `dispatch` reads it by. Empty outside any repo."""
    return Path(git_dir.removesuffix(".git")).name


# ---- the log ------------------------------------------------------------------


def report(lines: list[dict], since: str = "", repo: str = "", site: str = "") -> dict[str, list[dict]]:
    kept = [line for line in own_costs([BLANK | line for line in lines]) if line["at"] >= since and repo in ("", line["repo"]) and site in ("", line["site"])]
    return {
        "by_site": rollup((line["site"], line) for line in kept),
        "by_ticket": rollup((line["ticket"], line) for line in kept if line["ticket"]),
        "by_axis": rollup((line["axis"], line) for line in kept if line["axis"]),
        "by_effort": rollup((f"{line['site']} {line['model']} {line['effort']}", line) for line in kept),
    }


def own_costs(lines: list[dict]) -> Iterator[dict]:
    """The lines, each session's oldest first, every cost_usd the run's own."""
    for session, runs in groupby(sorted(lines, key=lambda line: (line["session"] or "", line["at"])), lambda line: line["session"]):
        before = 0
        for line in runs:
            total = total_of(line)[0]
            running = session and "session_cost_usd" not in line and total is not None
            yield line | {"cost_usd": total - before if running else line.get("cost_usd")}
            before = before if total is None else total


def rollup(keyed: Iterable[tuple[str, dict]]) -> list[dict]:
    groups: dict[str, list[dict]] = {}
    for key, line in keyed:
        groups.setdefault(key, []).append(line)
    return [rolled(key, runs) for key, runs in sorted(groups.items())]


def rolled(key: str, runs: list[dict]) -> dict:
    took = [run["duration_s"] for run in runs if run["duration_s"] is not None]
    return {"key": key, "runs": len(runs),
            "cost_usd": rounded(sum(run["cost_usd"] or 0 for run in runs), 4),
            "minutes": rounded(sum(took) / 60, 1),
            "mean_minutes": rounded(sum(took) / max(len(took), 1) / 60, 1),
            "no_result": sum(run["end"] not in ("success", "") for run in runs)}


def tables(rows: dict[str, list[dict]]) -> str:
    text = ""
    for group, of_group in rows.items():
        table = [(group, "runs", "cost_usd", "minutes", "mean_min", "no_result"), *(tuple(map(str, row.values())) for row in of_group)]
        widths = [max(map(len, column)) for column in zip(*table)]
        if of_group:
            text += "".join("  ".join(map(str.ljust, row, widths)).rstrip() + "\n" for row in table)
        text += "\n"
    return text


def lacking(log: Iterable[str], others: Iterable[str]) -> list[str]:
    """Of a host's lines, those whose id the log does not hold."""
    held = {line.get("id") for line in objects(log)}
    return [text for text in others for line in objects([text]) if line.get("id") not in held]


# ---- text and numbers ---------------------------------------------------------


def objects(lines: Iterable[str]) -> Iterator[dict]:
    """The JSON objects among the lines; a line that is none is passed over."""
    for line in lines:
        try:
            read = json.loads(line)
        except ValueError:
            continue
        if isinstance(read, dict):
            yield read


def compact(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def end_of(text: str) -> str:
    return text.encode(errors="replace")[-KEPT:].decode(errors="ignore").rstrip("\n")


def rounded(value: float, places: int) -> float:
    return number(math.floor(value * 10**places + 0.5) / 10**places)


def number(value: float) -> float:
    """A whole number without its `.0`."""
    return int(value) if value == int(value) else value


# ---- what reads and writes ----------------------------------------------------


def known_of(started: str, git_dir: str, fields: Iterable[str]) -> dict:
    known = dict(field.split("=", 1) for field in fields)
    return known | {"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(int(started))), "mx": mx_at(Path(known["mx"])),
                    "host": os.uname().nodename.split(".")[0], "repo": repo_of(git_dir), "duration_s": None}


def begin(model_runs: str, log: str, stdout: str, stderr: str, started: str, git_dir: str, *fields: str) -> None:
    """Notes the run of this process, which becomes the model's, so that its line can still be written where `model_runs`, the process
    that would write it, is killed."""
    known = known_of(started, git_dir, fields)
    with no_line_if_killed():
        run = {"by": [process(int(model_runs)), process(os.getpid())], "log": os.path.abspath(log), "stdout": stdout, "stderr": stderr, "known": known}
        States().change(BEGUN, lambda runs: {**(runs or {}), known["id"]: run})


def settle(log: str) -> None:
    """Writes the line of each run of this log whose `model-runs` was killed and whose model has ended."""
    if not killed_of(log):
        return
    Path(log).parent.mkdir(parents=True, exist_ok=True)
    with open(log, "a+", errors="replace") as lines:
        fcntl.flock(lines, fcntl.LOCK_EX)  # two that settle at once would write a line twice
        end_line(log)
        lines.seek(0)
        before = list(lines)
        written = {line.get("id") for line in objects(before)}  # one killed between its line and being forgotten
        killed = killed_of(log)
        for run in sorted((run for id, run in killed.items() if id not in written), key=lambda run: run["known"]["at"]):
            line = concluded(run["known"], 0, "killed", printed_to(run["stdout"]), printed_to(run["stderr"]), before).line
            if line is not None:
                before.append(compact(line) + "\n")
                lines.write(before[-1])
        lines.flush()
        forget(*killed)


def killed_of(log: str) -> dict[str, dict]:
    return {id: run for id, run in (States().show(BEGUN) or {}).items() if run["log"] == os.path.abspath(log) and not any(map(lives, run["by"]))}


def forget(*ids: str) -> None:
    States().change(BEGUN, lambda runs: {id: run for id, run in (runs or {}).items() if id not in ids})


@contextmanager
def no_line_if_killed() -> Iterator[None]:
    """Goes on without the note of the runs that have begun where that cannot be read or written."""
    try:
        yield
    except (OSError, *FAILS_BY) as why:
        print(f"model-runs: the runs that have begun cannot be noted, so one that is killed may leave no line: {why}", file=sys.stderr)


def printed_to(output: str) -> str:
    """What a run wrote there; nothing where the file went with a reboot."""
    try:
        return Path(output).read_text(errors="replace")
    except OSError:
        return ""


def finish(log: str, stdout: str, stderr: str, status: str, ended: str, started: str, git_dir: str, as_json: str, *fields: str) -> int:
    known = known_of(started, git_dir, fields) | {"duration_s": int(time.time()) - int(started)}
    outputs = [Path(output).read_text(errors="replace") for output in (stdout, stderr)]
    says = []
    with no_line_if_killed():
        settle(log)  # first, since a run that goes on with a killed one's session counts its cost from that one's line
    try:
        Path(log).parent.mkdir(parents=True, exist_ok=True)
        end_line(log)
        with open(log, "a+", errors="replace") as lines:
            lines.seek(0)
            run = concluded(known, int(status), ended, *outputs, lines)
            if run.line is not None:
                lines.write(compact(run.line) + "\n")
    except OSError as why:  # the caller gets its answer all the same
        run = concluded(known, int(status), ended, *outputs, ())
        says.append(f"no line written for this run of {known['site']}: {why}")
    else:
        with no_line_if_killed():
            forget(known["id"])
    for said in (*run.says, *says):
        print(f"model-runs: {said}", file=sys.stderr)
    write(run.shown(bool(as_json)))
    return run.status


def print_report(log: str, since: str, repo: str, site: str, as_json: str) -> None:
    with no_line_if_killed():
        settle(log)
    if not os.path.exists(log) or not os.path.getsize(log):
        sys.exit(f"model-runs: no runs logged at {log}")
    with open(log, errors="replace") as file:
        texts = list(file)
    lines = list(objects(texts))
    if unread := len(texts) - len(lines):
        print(f"report: {unread} line(s) of {log} could not be read and are left out", file=sys.stderr)
    rows = report(lines, since, repo, site)
    write(compact(rows) + "\n" if as_json else tables(rows))


def end_line(log: str) -> None:
    """End the log's last line where a full disk or a kill cut it off, so the next line written is not joined to it."""
    with open(log, "ab+") as lines:
        if not lines.tell():
            return
        lines.seek(-1, os.SEEK_END)
        if lines.read(1) != b"\n":
            lines.write(b"\n")


def print_lacking(log: str) -> None:
    end_line(log)  # the lines go to its end
    sys.stdin.reconfigure(errors="replace")
    with open(log, errors="replace") as lines:
        write("".join(lacking(lines, sys.stdin)))


def write(text: str) -> None:
    sys.stdout.buffer.write(text.encode(errors="replace"))


if __name__ == "__main__":
    sys.exit({"finish": finish, "report": print_report, "lacking": print_lacking}[sys.argv[1]](*sys.argv[2:]))
