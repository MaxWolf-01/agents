"""What a pickup says of the machine its session was last on, where that one does not answer.

It names the machine, and the jobs of the session that its copy holds as running, or with an end the session had not read.
A copy that is too old says at once that its machine does not answer.
Behind a newer one the machine can be off all the same, which shows only as the link to it is dialled.
The message then waits in the claim on the session (`operation_record.unless_answered`), and is told if nothing answers there.
"""

from collections.abc import Callable
from pathlib import Path

import mailbox
from crossing import loaded
from operation_record import ANSWERS_WITHIN, COPIES, IN_A_HOME, called, copy_with, gone_to, is_here, led, machine, machine_of, pulled_at, unless_answered

# In a home, and so in its copy, which mx/services/session-copies makes.
JOBS = Path(".local", "state", "jobs")
MAIL = Path(".local", "state", "mx", "mail")
AWAITED = Path(".local", "state", "mx", "links", "jobs")
OF_A_RUN = ("meta", "status", "mailed", "told", "untold")
READ_WHOLE = JOBS / ".open" / ".boot"  # there once the mx of that machine notes which of its jobs are open


def missing(away: dict, now: float) -> str:
    """What the context that picked up a handoff of session `away`, as another machine had it, is told at once; empty where
    that machine answers, or may."""
    copy = copy_with(away)
    if not copy:  # this machine has heard of the move there, and has no copy since
        there = gone_to(away["id"]).at
        user, _, host = there.partition("@")
        if now - pulled_at(Path.home() / COPIES / host / user) < ANSWERS_WITHIN:
            return ""
        jobs = f"There is no copy of {there} since the session went there, so which jobs of it are open is not known."
    else:
        there, jobs = machine_of(copy), listed(copy, away["id"])
        if is_here(away["id"]):
            unless_answered(away["id"], there, message(there, away, jobs))
            return ""
        if now - pulled_at(copy) < ANSWERS_WITHIN:
            return ""
    return (f"# {there} does not answer\n\nSession {called(away)} was last there, so this goes on as a session of its own.\n{jobs}\n"
            f"The end of a job of it reaches session {away['code']} and not this one; `job log <name>` shows it once {there} is back.\n\n")


def message(there: str, away: dict, jobs: str) -> dict:
    subject = f"{there} does not answer"
    return {"id": f"pickup.{away['id']}.{away['machine']['moves']}", "from": "pickup", "subject": subject,
            "body": f"{subject}. This session was there until its handoff was picked up here.\n{jobs}\n"
                    f"What came to the session there since, and each end, reaches it once {there} is back."}


def listed(copy: Path, session: str) -> str:
    as_of = f"the copy of {mailbox.iso(pulled_at(copy))}"
    try:
        jobs = open_in(copy, session)
    except (OSError, ValueError, KeyError, TypeError):  # a file that says something else than its name promises
        jobs = None
    if jobs is None:
        return f"Which jobs of it are open is not known: {as_of} does not say."
    if not jobs:
        return f"In {as_of}, no job of it ran and no end was unread."
    return "\n".join([f"In {as_of}, these jobs of it had not ended, or their end was unread:", "", *(f"- {job}" for job in jobs), ""])


def open_in(copy: Path, session: str) -> list[str] | None:
    """The jobs of the session that ran as the copy was made, or whose end it had not read; None where the copy cannot say."""
    if not (copy / READ_WHOLE).is_file():
        return None

    def its(id: str) -> bool:
        return led(copy / IN_A_HOME, id) == session

    # Of a job in two of these the later says more: its end was on its way, then in the mail.
    return list((awaited(copy, its) | untold(copy, its) | unread(copy, its)).values())


Its = Callable[[str], bool]  # whether an id is one of the session's


def awaited(copy: Path, its: Its) -> dict[str, str]:
    """Its jobs on other machines, by their ids. One on this machine tells its end here."""
    entries = filter(None, map(loaded, sorted((copy / AWAITED).glob("*.json"))))
    return {entry["id"]: f"job `{entry['job']}` on {entry['machine']}, its end not heard yet" for entry in entries
            if entry["state"] == "waits" and entry["machine"] != machine() and its(entry["session"])}


def untold(copy: Path, its: Its) -> dict[str, str]:
    found = {}
    for _, name, run, meta in mailbox.open_runs(copy / JOBS):
        if meta is None or mailbox.marked(run):
            continue
        by, agent = mailbox.job_session(meta)
        if its(by) and not (agent or {}).get("unattended"):
            ended = mailbox.status_in(run)
            state = f"ended, not told yet: {ended}" if ended else f"since {meta.get('started')}: `{mailbox.said_command(meta)}`"
            found[mailbox.job_id_for(name, meta)] = f"job `{name}` {state}"
    return found


def unread(copy: Path, its: Its) -> dict[str, str]:
    found = {}
    for folder in filter(lambda folder: its(folder.name), (copy / MAIL).glob("*/")):
        given = {id for path in folder.glob(".given-*") for id in path.read_text().splitlines()}
        for _, msg in mailbox.list_messages([folder]):
            if (job := mailbox.job_name_of(msg)) and not mailbox.is_reminder(msg["id"]) and msg["id"] not in given:
                found[mailbox.job_id_of(msg["id"])] = f"job `{job}`, its end unread: {msg['subject']}"
    return found
