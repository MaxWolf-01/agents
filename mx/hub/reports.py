"""The reports: the pages scheduled jobs rewrite, as their job run logs name them, and when the user last looked."""

import html
import json
import os
import re
from datetime import datetime
from pathlib import Path

from .sources import Sources


REPORT_DAYS = 14
"""How far back a report's changes and looks are shown."""
DATED = re.compile(r"\d{4}-\d{2}-\d{2}")


class Reports:
    """The pages scheduled jobs rewrite, as their job run logs name them, and when the user last looked."""

    def __init__(self, sources: Sources, *, clock):
        self.sources, self.clock = sources, clock
        self.run_logs = Path(os.environ.get("RUN_LOG_DIR") or self.sources.home / "logs/runs")
        """The job run logs (`run-log`): a job whose line names a page (--page) rewrites that report."""
        self.looks_file = self.sources.home / "logs/looks.jsonl"
        """One line per look the user took at a report, in a job run log line's shape: {"ts", "unit", "page"}. The hub reads
        when each report was last looked at from it, and lifelog and Jarvis can read it as the record of what was read when."""
        self.log_reads: dict[Path, tuple[tuple[int, int], list[dict]]] = {}

    def jsonl(self, path: Path, naming: str = "") -> list[dict]:
        """A log's lines that parse, each with its time as `at`, read again only once the file changed; none where no line
        holds `naming`, which a log that names no page, most of them, is told by without parsing a line. A torn or foreign
        line is passed over: whatever wrote the rest of the log still counts."""
        try:
            st = path.stat()
        except FileNotFoundError:
            return []
        kept = self.log_reads.get(path)
        if kept and kept[0] == (st.st_mtime_ns, st.st_size):
            return kept[1]
        text, lines = path.read_text(errors="replace"), []
        for raw in text.splitlines() if naming in text else ():
            try:
                line = json.loads(raw)
                line["at"] = datetime.fromisoformat(line["ts"]).timestamp()
            except (ValueError, TypeError, KeyError):
                continue
            lines.append(line)
        self.log_reads[path] = ((st.st_mtime_ns, st.st_size), lines)
        return lines

    def report_pages(self) -> dict[Path, tuple[str, list[dict]]]:
        """Each report's page, with its job (its run log's name, as `run-log` names it) and that log's lines: the page
        its latest line naming one names, where it is there. Only an HTML page: /f/ serves a report whole, and a line any
        local process can append must not open it to a key or a database."""
        found = {}
        for log in sorted(self.run_logs.glob("*.jsonl")):
            lines = self.jsonl(log, naming='"page"')
            named = [line for line in lines if isinstance(line.get("page"), str)]
            # resolved, as /f/ resolves what it is asked for: a job names the page by a link in its path as often as not
            if named and (named_page := Path(named[-1]["page"])).is_file() and (page := named_page.resolve()).suffix == ".html":
                found[page] = (log.stem, lines)
        return found

    def reports(self) -> list[dict]:
        """Every report: the page each job names in its latest line that names one, where that page is still there.

        A report changed at each ok run whose headline differs from the ok run's before it, and at every ok run where its
        job writes no headline: a dashboard rewritten hourly changes only when the numbers on it a reader acts on move.
        "headline" is the latest ok run's, and "was" the one that stood at the last look, each as [label, value] pairs in
        the order the job wrote them. A report is "fresh" where it changed since the last look, or was never looked at."""
        looks: dict[str, list[float]] = {}
        for look in self.jsonl(self.looks_file):
            looks.setdefault(look.get("unit"), []).append(look["at"])
        since = self.clock.time() - REPORT_DAYS * 86400
        found = []
        for page, (job, lines) in self.report_pages().items():
            looked = max(looks.get(job, []), default=None)
            changes, headline, was = [], None, None
            for line in lines:
                if line.get("outcome") != "ok":
                    continue
                now = line.get("headline") if isinstance(line.get("headline"), dict) else None
                if now is None or now != headline:
                    changes.append(line["at"])
                headline = now
                if looked is not None and line["at"] <= looked:
                    was = now
            last = lines[-1]
            found.append({
                "job": job, "page": str(page), "title": report_title(page) or job, "group": report_group(page),
                "last_run": {"at": last["at"], "outcome": last.get("outcome"), "reason": last.get("reason")},
                "changed": changes[-1] if changes else None, "changes": [t for t in changes if t >= since],
                "looked": looked, "looks": sorted(t for t in looks.get(job, []) if t >= since),
                "fresh": bool(changes) and (looked is None or changes[-1] > looked),
                "headline": [[*kv] for kv in headline.items()] if headline else None,
                "was": [[*kv] for kv in was.items()] if was else None,
            })
        return sorted(found, key=lambda r: (r["group"], r["title"].lower()))

    def report_page(self, path: Path) -> bool:
        """Whether a job's run log names `path` as its report."""
        return path in self.report_pages()

    def look(self, body: dict) -> tuple[int, dict]:
        """The user looked at a report: a line in looks_file, and the reports as they stand after it."""
        report = next((r for r in self.reports() if r["job"] == body.get("job")), None)
        if report is None:
            return 404, {"error": f"no report of the job {body.get('job')!r}"}
        line = json.dumps({"ts": datetime.fromtimestamp(self.clock.time()).astimezone().isoformat(timespec="seconds"),
                           "unit": report["job"], "page": report["page"]})
        self.looks_file.parent.mkdir(parents=True, exist_ok=True)
        with open(self.looks_file, "a") as f:  # O_APPEND, and one write of one short line: two hub tabs never interleave theirs
            f.write(line + "\n")
        return 200, self.reports_answer()

    def reports_answer(self) -> dict:
        return {"days": REPORT_DAYS, "reports": self.reports()}


def report_title(page: Path) -> str | None:
    """The page's own <title>, less the date a retro puts at its end, which the index shows as when it changed."""
    with page.open(errors="replace") as f:
        found = re.search(r"<title>([^<]*)</title>", f.read(16384), re.I)
    return re.sub(r",\s*" + DATED.pattern + "$", "", html.unescape(found[1]).strip()) if found else None


def report_group(page: Path) -> str:
    """The directory the page is in, or the one above where that is named for a date (update-review/<date>/report.html)."""
    return (page.parent.parent if DATED.fullmatch(page.parent.name) else page.parent).name
