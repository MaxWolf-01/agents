"""The table `dispatch ps` prints and `ps --follow` redraws: the rows its hosts answer, how they are
sorted, cut, painted and fitted, and which worker a name on the command line is. Each function takes
values and returns values.

A row is tab-separated: the host, then what `dispatch-ps` prints for one worker (its header says).
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping, Sequence

SSH_LOST = 255  # ssh's own exit, a lost connection


class Unnamed(Exception):
    """A name that is no one worker's, with what to say of it."""


def host_row(host: str, state: str, detail: str) -> str:
    """A row that stands for a whole host, or the register, rather than one worker."""
    return f"{host}\t-\t-\t{state}\t-\t-\t-\tn\t{detail}"


def unanswered(host: str, rc: int) -> str:
    """The row of a host whose dispatch-ps ended with <rc> before it answered."""
    return host_row(host, "unreachable", "no answer from the host (ssh exit 255)" if rc == SSH_LOST else f"dispatch-ps failed there (exit {rc})")


def answered(host: str, rc: int, said: str) -> tuple[list[str], list[str]]:
    """The rows of a host whose dispatch-ps ended with <rc> having printed <said>, and what went
    unread: the host, or an `unreadable` scratch dir on it."""
    if rc != 0:
        return [unanswered(host, rc)], [host]
    lines = said.splitlines()
    return [f"{host}\t{line}" for line in lines], \
        [f"{host}/{cells[0]}" for line in lines if len(cells := line.split("\t")) > 2 and cells[2] == "unreadable"]


def cells_of(row: str) -> list[str]:
    return (row.split("\t") + [""] * 9)[:9]


def worker_named(asked: str, cmd: str, rows: Sequence[str], missing: Sequence[str]) -> list[str]:
    """The cells of the one row <asked> names: a slug or a session name, bare or behind `<host>/`.
    Exact, since a fragment that matched would make `attach` a guess."""
    hits = [cells for cells in map(cells_of, rows) if cells[2] != "-"
            and asked in (cells[2], cells[6], f"{cells[0]}/{cells[2]}", f"{cells[0]}/{cells[6]}")]
    if not hits:
        raise Unnamed(f"no worker called `{asked}` on the hosts that answered; {' '.join(missing)} did not" if missing
                      else f"no worker called `{asked}`; `dispatch ps` lists them")
    if len(hits) > 1:
        # Each as host/slug, or host/session where one host holds the slug twice.
        held = [f"{one[0]}/{one[2]}" for one in hits]
        forms = [slug if held.count(slug) == 1 else f"{one[0]}/{one[6]}" for one, slug in zip(hits, held)]
        raise Unnamed("\n".join([f"`{asked}` is {len(hits)} workers; name the one you mean:",
                                 *(f"  {one[0]}  {one[1]}  dispatch {cmd} {form}" for one, form in zip(hits, forms))]))
    host, _, ticket, state, _, _, _, pane, _ = hits[0]
    if pane != "y":
        raise Unnamed(f"{ticket} on {host} is {state} and its tmux session is gone; `dispatch ps` has what is left of it")
    return hits[0]


def last_lines(pane: str, count: int) -> list[str]:
    """The last <count> lines written in <pane>, whose capture ends in the screen's blank rows."""
    return pane.rstrip("\n").split("\n")[-count:] if pane.strip("\n") and count else []


def size(terminal: tuple[int, int] | None, env: Mapping[str, str]) -> tuple[int, int]:
    """The columns and lines the table is cut to: the terminal's, else COLUMNS and LINES where set
    (as under `watch`), else 0, uncut."""
    if terminal is not None:
        return terminal
    cols, lines = (int(value) if re.fullmatch(r"[0-9]+", value := env.get(key, "")) else 0 for key in ("COLUMNS", "LINES"))
    return cols, lines


def ago(seconds: str) -> str:
    if not re.fullmatch(r"[0-9]+", seconds):
        return "-"
    s = int(seconds)
    return f"{s}s" if s < 60 else f"{s // 60}m" if s < 3600 else f"{s // 3600}h" if s < 86400 else f"{s // 86400}d"


def hue(state: str) -> str:
    """Every state but these two is something that did not get read."""
    return "1;32" if state == "running" else "" if state == "exited" else "1;31"


def sort_number(cell: str) -> int:
    """A cell as `sort -n` reads it: its leading digits, 0 where it has none."""
    found = re.match(r"-?[0-9]+", cell)
    return int(found[0]) if found else 0


def table(rows: Sequence[str], cols: int, color: bool, folded: bool = False) -> str:
    """The rows as a table: running first, exited last, youngest first; cut to <cols>, painted
    with <color>. <folded> packs the cleanly exited onto a few lines per host and base."""

    def paint(text: str, code: str) -> str:
        return f"\033[{code}m{text}\033[0m" if color and code else text

    cells = [cells_of(row) for row in rows]
    rank = {"running": 0, "exited": 2}
    cells.sort(key=lambda c: (rank.get(c[3], 1), sort_number(c[4]), sort_number(c[5]), c[0], c[1], c[2],
                              "\t".join(c)))
    if not cells:
        return "no workers"
    grid = [["HOST", "BASE", "TICKET", "STATE", "AGE", "IDLE", "DETAIL"]]
    stale, fold, count, order = [False], [False], {}, ["running", "exited"]
    for c in cells:
        grid.append([c[0], c[1], c[2], c[3], ago(c[4]), ago(c[5]), c[8]])
        # A running worker whose worklog has been silent this long is worth a peek.
        stale.append(c[3] == "running" and bool(re.fullmatch(r"[0-9]+", c[5])) and int(c[5]) >= 900)
        # A run that failed or left no report keeps its row and the detail saying so.
        fold.append(folded and cols > 0 and c[3] == "exited" and bool(re.search(r"(^| )exit=0( |$)", c[8]))
                    and bool(re.search(r"(^| )report=yes( |$)", c[8])))
        count[c[3]] = count.get(c[3], 0) + 1
        if c[3] not in order:
            order.append(c[3])
    w = [max(len(row[c]) for row in grid) for c in range(6)]
    out = []
    for k, row in enumerate(grid):
        if fold[k]:
            continue
        # Padded and cut as plain text, then painted, so an escape sequence counts for no width.
        pad = [row[c].rjust(w[c]) if c >= 4 else row[c].ljust(w[c]) for c in range(6)]
        plain = "  ".join(pad) + "  "
        detail = row[6]
        if cols > 0 and len(plain) >= cols:
            out.append(plain[:cols])
            continue
        if cols > 0:
            detail = detail[:max(0, cols - len(plain))]
        if k == 0:
            out.append(paint(plain + detail, "1"))
            continue
        state = row[3]
        # A finished run steps back, so the live ones and the broken ones stand out.
        quiet = "2" if state == "exited" else ""
        out.append(paint(f"{pad[0]}  {pad[1]}  {pad[2]}  ", quiet) + paint(pad[3], hue(state)) + "  "
                   + paint(pad[4], quiet) + "  " + paint(pad[5], "33" if stale[k] else quiet) + "  " + paint(detail, quiet))
    # The folded workers line up under TICKET, as many to a line as the width holds. A host and
    # base comes where its youngest worker would, and its workers in the order they came.
    groups: dict[tuple[str, str], list[int]] = {}
    for k in range(1, len(grid)):
        if fold[k]:
            groups.setdefault((grid[k][0], grid[k][1]), []).append(k)
    if groups:
        ws = max(len(grid[k][2]) for members in groups.values() for k in members)
        wi = max(len(grid[k][5]) for members in groups.values() for k in members)
        lead = w[0] + 2 + w[1] + 2
        per = max(1, (cols - lead + 2) // (ws + 1 + wi + 2))
        out.append(paint((" " * lead + "exited, each beside its IDLE")[:cols], "2"))
        for (host, base), members in groups.items():
            line = f"{host.ljust(w[0])}  {base.ljust(w[1])}  "
            for m, k in enumerate(members):
                if m and m % per == 0:
                    out.append(paint(line[:cols], "2"))
                    line = " " * lead
                line += ("  " if m % per else "") + f"{grid[k][2].ljust(ws)} {grid[k][5].rjust(wi)}"
            out.append(paint(line[:cols], "2"))
    # Running and exited always first, zero or not, so a redraw keeps each number where it was; the
    # rest as they appear.
    tally = "  ".join(paint(f"{count.get(state, 0)} {state}", hue(state) if count.get(state) else "2") for state in order)
    return "\n".join([*out, "", tally])


def fit(out: str, rows: Sequence[str], cols: int, lines: int, color: bool) -> str:
    """<out> fitted to <lines>, so it never scrolls: folded first, then cut between header and tally."""
    if lines < 5 or len(out.split("\n")) <= lines:
        return out
    out = table(rows, cols, color, folded=True)
    drawn = out.split("\n")
    if len(drawn) <= lines:
        return out
    return "\n".join([*drawn[:lines - 3], f"({len(drawn) - lines + 1} more rows than the screen holds)", *drawn[-2:]])


# ---- following ---------------------------------------------------------------


def following(rows: Sequence[str], targets: Sequence[str], frames: Mapping[str, tuple[int, Sequence[str]]], now: int) -> list[str]:
    """What a follow draws at the second <now>: <rows>, then each host's latest frame, its workers'
    age and idle counted on from the second it arrived, and `connecting` for a host with none yet."""
    drawing = list(rows)
    for host in targets:
        if host not in frames:
            drawing.append(host_row(host, "connecting", "no answer yet"))
            continue
        stamp, said = frames[host]
        for line in said:
            cells = line.split("\t")
            cells[4:6] = [str(int(cell) + now - stamp) if re.fullmatch(r"[0-9]+", cell) else cell for cell in cells[4:6]]
            drawing.append("\t".join(cells))
    return drawing


def fleet_change(rows: Sequence[str], targets: Sequence[str], followed: Collection[str]) -> tuple[list[str], list[str]]:
    """The hosts of <followed> that left the fleet, and those that joined it. A register that failed
    (its `incomplete` row is in <rows>) has left no host."""
    return [] if rows else [one for one in followed if one not in targets], [one for one in targets if one not in followed]


def backoff(delay: int | None, held: float) -> int:
    """The wait before a host's next connection, after a wait of <delay> (None before the first)
    and a connection that held <held> seconds: doubling from 2 up to 60, and 2 again once one held
    a minute."""
    if delay is None or held >= 60:
        return 2
    return delay * 2 if delay < 30 else 60
