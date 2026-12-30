#!/usr/bin/env python3
"""Inspect and control job mail deliveries on this machine (`job mail`).

Usage:
    job mail [--json | --plain]
    job mail stop
    job mail start
    job mail again <name>

Lists every job end waiting on this machine (in a job's directory, in a session's mailbox, or on its way out to the
machine that has the session), for whom, since when and why, and the links to other machines that bring such ends; holds or
resumes deliveries, over those links too, without losing any end; or sends a job's end once more.

A link is there only while one of the two machines owes the other something: `linked`, `dialing`, `waiting` to dial
again, for the reason it gives, `old` where the mx there knows no link yet, or `broken` by a fault of its own, which it names.

JSON schema (`job mail --json`):

    {"stopped": bool, "stopped_at": float|null,
     "waiting": [{"id": "str", "about": "str", "job": "str|null", "session": "str", "code": "str|null",
                  "where": "job|mailbox|out", "since": "ISO 8601 str", "at": float, "subject": "str", "why": "str"}],
     "links": [{"machine": "str", "state": "linked|dialing|waiting|old|broken", "since": "ISO 8601 str", "why": "str"}]}

Examples:

    job mail
    job mail --json | jq '.waiting[] | [.job, .session, .why]'
    job mail stop
    job mail start
    job mail again build
"""

import argparse
import json
import os
import sys
from pathlib import Path
from typing import NoReturn

sys.path.insert(0, str(Path(__file__).resolve().parent))
import base_harness  # noqa: E402
import crossing  # noqa: E402
import mailbox  # noqa: E402

DIM, ACCENT, WARN, RESET = "\033[2m", "\033[36m", "\033[33m", "\033[0m"


def use_color(plain: bool) -> bool:
    return not plain and sys.stdout.isatty() and not os.environ.get("NO_COLOR")


def render_list(data: dict, *, as_json: bool = False, plain: bool = False) -> str:
    if as_json:
        return json.dumps(data)
    styled = use_color(plain)
    lines: list[str] = []
    if data["stopped"]:
        since = mailbox.iso(data["stopped_at"]) if data["stopped_at"] else "unknown"
        banner = f"deliveries stopped since {since}"
        lines.append(f"{WARN}{banner}{RESET}" if styled else banner)
    waiting = data["waiting"]
    links = [f"link to {link['machine']}\t{link['state']} since {link['since']}\t{link['why']}".rstrip() for link in data["links"]]
    if not waiting:
        if not data["stopped"]:
            lines.append("no mail waiting")
        return "\n".join([*lines, *(link.replace("\t", "  ") if styled else link for link in links)])
    if plain or not styled:
        for item in waiting:
            who = item["code"] or item["session"]
            what = item["job"] or item["about"] or item["id"]
            lines.append(f"{what}\t{who}\t{item['where']}\t{item['since']}\t{item['why']}\t{item['subject']}")
        return "\n".join([*lines, *links])
    rows = [
        (item["job"] or item["about"] or item["id"], item["code"] or item["session"], item["where"], item["since"], item["why"])
        for item in waiting
    ]
    widths = [max(len(r[i]) for r in rows) for i in range(4)]
    for what, who, where, since, why in rows:
        lines.append(f"{ACCENT}{what:<{widths[0]}}{RESET}  {who:<{widths[1]}}  {DIM}{where:<{widths[2]}}  {since:<{widths[3]}}{RESET}  {why}")
    return "\n".join([*lines, *(link.replace("\t", "  ") for link in links)])


def wake_fn(session_id: str, agent: dict | None, msg: dict) -> None:
    base_harness.wake_for(session_id, msg, agent, wait=0)


def wake_waiting_mailboxes(skip: set[str] | None = None) -> int:
    """Wake any idle sessions that have unread `wake: true` mail waiting in their mailboxes."""
    root = mailbox.mail_root()
    if not root.is_dir():
        return 0
    already = skip or set()
    woken = 0
    for folder in sorted(root.iterdir()):
        if not folder.is_dir() or folder.name in already:
            continue
        msgs = [msg for _, msg in mailbox.list_messages([folder]) if mailbox.may_wake(folder.name, msg)]
        if msgs:
            ok, _ = base_harness.wake_for(folder.name, max(msgs, key=lambda msg: bool(mailbox.sender_of(msg))), wait=0)  # one that also starts a session
            if ok:
                woken += 1
    return woken


class Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        self.print_usage(sys.stderr)
        self.exit(64, f"{self.prog}: {message}\n")  # as `job` ends for arguments it cannot take


def main(argv: list[str] | None = None) -> int:
    parser = Parser(prog="job mail", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--json", action="store_true", dest="as_json", help="Print waiting mail as JSON.")
    parser.add_argument("--plain", action="store_true", help="Print plain undecorated TSV lines.")
    sub = parser.add_subparsers(dest="action")
    sub.add_parser("stop", help="Hold deliveries on this machine without losing any job end.")
    sub.add_parser("start", help="Resume deliveries on this machine, sweeping held ends and waking idle sessions.")
    again_p = sub.add_parser("again", help="Send a finished or cut-off job's end once more.")
    again_p.add_argument("name", help="Job name to send again.")
    args = parser.parse_args(argv)

    if args.action == "stop":
        mailbox.stop_deliveries()
        print("deliveries stopped; job ends are still kept on disk")
        return 0
    if args.action == "start":
        mailbox.start_deliveries()
        delivered = mailbox.sweep_jobs(wake_fn=wake_fn, whole=True)
        mailbox.expire_mail()
        crossing.start_links()
        woken = wake_waiting_mailboxes(skip={m["session"] for m in delivered if m.get("wake")})
        print(f"deliveries started ({len(delivered)} swept, {woken} woken)")
        return 0
    if args.action == "again":
        try:
            sent = mailbox.mail_again(args.name, wake_fn=wake_fn)
        except ValueError as err:
            print(f"job mail: {err}", file=sys.stderr)
            return 64
        crossing.start_links()
        if sent["stopped"]:
            print(f"queued {args.name} for {sent['session']} (deliveries are stopped; run `job mail start` to deliver)")
        else:
            print(f"sent {args.name} to {sent['session']} ({sent['id']})")
        return 0

    mailbox.expire_mail()
    print(render_list(mailbox.waiting_mail() | {"links": crossing.links()}, as_json=args.as_json, plain=args.plain))
    return 0


if __name__ == "__main__":
    sys.exit(main())
