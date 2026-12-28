"""The reports the hub's home lists: which pages are reports, when each changed, and when the user looked.

The jobs are faked by the lines they leave in the job run logs under the world's HOME (run-log's shape), and the looks
by the hub's own POST /api/look handler, look().
"""

import json
from datetime import datetime
from pathlib import Path

import pytest

from fakes import InProcess, page

HOUR, DAY = 3600, 86400


class Jobs:
    """A world whose jobs have run for two days: `t` is when the first ran, `BACKUPS` the job that rewrites its
    dashboard hourly and says its headline."""

    BACKUPS, RETRO, YAPIT, REVIEW = "dashboard-backups", "repo-retro-repo", "aa-yapit", "update-review"

    def __init__(self, w: InProcess):
        self.w, self.t = w, w.clock.now
        self.runs, self.looks = w.home / "logs/runs", w.home / "logs/looks.jsonl"
        self.runs.mkdir(parents=True)
        dashboards, reviews = w.home / "Documents/dashboards", w.home / ".local/share/update-review"
        self.backups = page(dashboards / "backups.html", "<title>backups</title><p>4 need attention</p>")
        self.retro = page(w.home / "repo/agent/retro/report.html", "<title>Repo retro: repo, 2026-12-17</title>")
        first_review = page(reviews / "2026-11-28/report.html", "<title>Update review 2026-11-28: Routine</title>")
        self.latest_review = page(reviews / "2026-12-05/report.html", "<title>Update review 2026-12-05: Held for you</title>")
        self.ran("phone-sync", 0)  # a job that rewrites no page
        self.ran("dashboard-retired", 0, page=str(dashboards / "retired.html"))  # its page since deleted
        for hour in range(48):
            self.backed_up(hour * HOUR, 3)
        self.ran(self.RETRO, 0, page=str(self.retro))
        self.ran(self.YAPIT, 0, page=str(page(dashboards / "yapit.html", "<title>yapit</title>")))  # named to sort first
        with (self.runs / f"{self.BACKUPS}.jsonl").open("a") as f:
            f.write('{"ts": "2026-\n{"unit": "dashboard-backups", "outcome": "ok"}\n')  # a torn line, and one with no time
        self.ran(self.REVIEW, 0, page=str(first_review))
        self.ran(self.REVIEW, DAY, page=str(self.latest_review))
        self.ran(self.REVIEW, 2 * DAY, "skip")  # no input moved: names no page, the last bump's report stands
        self.at(54 * HOUR)

    def at(self, after: float) -> None:
        """The hub's clock, `after` seconds past `t`."""
        self.w.clock.now = self.t + after

    def ran(self, unit: str, after: float, outcome: str = "ok", **more) -> None:
        """A line of the job's run log, as run-log writes it."""
        line = {"ts": datetime.fromtimestamp(self.t + after).astimezone().isoformat(timespec="seconds"), "unit": unit,
                "outcome": outcome, "reason": None if outcome == "ok" else "why", "stats": {}, **more}
        with (self.runs / f"{unit}.jsonl").open("a") as f:
            f.write(json.dumps(line) + "\n")

    def backed_up(self, after: float, need_attention: int) -> None:
        self.ran(self.BACKUPS, after, page=str(self.backups), headline={"need attention": need_attention, "hosts unreachable": 0})

    def looked(self, job: str, after: float) -> tuple[int, dict]:
        self.at(after)
        return self.w.hub.reports.look({"job": job})

    def report(self, job: str) -> dict | None:
        return next((r for r in self.w.hub.reports.reports() if r["job"] == job), None)

    def said(self, job: str, *keys: str) -> list:
        return [self.report(job)[key] for key in keys]


@pytest.fixture
def jobs(w: InProcess) -> Jobs:
    return Jobs(w)


def test_a_report_is_each_job_whose_run_log_names_a_page_that_is_there(jobs: Jobs) -> None:
    """In the order of its group, the directory it is in past one named for a date, then its title: the page's own, less
    the date a retro ends it with."""
    assert [(r["group"], r["title"], r["job"]) for r in jobs.w.hub.reports.reports()] == [
        ("dashboards", "backups", jobs.BACKUPS), ("dashboards", "yapit", jobs.YAPIT), ("retro", "Repo retro: repo", jobs.RETRO),
        ("update-review", "Update review 2026-12-05: Held for you", jobs.REVIEW)]


def test_a_reports_page_is_the_last_one_its_job_named_and_its_last_run_the_last_of_all(jobs: Jobs) -> None:
    report = jobs.report(jobs.REVIEW)
    assert (report["page"], report["last_run"]["outcome"]) == (str(jobs.latest_review), "skip")


def test_a_report_with_a_headline_changed_when_its_headline_moved(jobs: Jobs) -> None:
    assert jobs.said(jobs.BACKUPS, "changed") == [jobs.t], "rewritten hourly with the same headline, at its first run"
    jobs.backed_up(50 * HOUR, 4)
    moved = [jobs.t + 50 * HOUR, [["need attention", 4], ["hosts unreachable", 0]]]
    assert jobs.said(jobs.BACKUPS, "changed", "headline") == moved, "in the order the job wrote the headline"
    jobs.ran(jobs.BACKUPS, 51 * HOUR, "fail")
    assert jobs.said(jobs.BACKUPS, "changed", "headline") == moved, "a failed run changes neither"
    assert jobs.said(jobs.BACKUPS, "last_run") == [{"at": jobs.t + 51 * HOUR, "outcome": "fail", "reason": "why"}]


def test_a_report_with_no_headline_changed_at_every_ok_run_and_at_no_skip(jobs: Jobs) -> None:
    jobs.ran(jobs.RETRO, DAY, "skip")
    jobs.ran(jobs.RETRO, 2 * DAY, page=str(jobs.retro))
    assert jobs.said(jobs.RETRO, "changes") == [[jobs.t, jobs.t + 2 * DAY]]


def test_a_look_is_one_line_naming_the_job_and_its_page(jobs: Jobs) -> None:
    status, answer = jobs.looked(jobs.BACKUPS, 52 * HOUR)
    at = jobs.t + 52 * HOUR
    assert (status, next(r["looked"] for r in answer["reports"] if r["job"] == jobs.BACKUPS)) == (200, at)
    [line] = map(json.loads, jobs.looks.read_text().splitlines())
    assert (line["unit"], line["page"], datetime.fromisoformat(line["ts"]).timestamp()) == (jobs.BACKUPS, str(jobs.backups), at)


def test_a_look_at_a_job_with_no_report_is_refused_and_leaves_no_line(jobs: Jobs) -> None:
    assert jobs.looked("phone-sync", 52 * HOUR)[0] == 404
    assert not jobs.looks.exists()


def test_a_report_is_fresh_until_the_user_looks_and_again_once_it_changes(jobs: Jobs) -> None:
    assert jobs.said(jobs.BACKUPS, "looked", "fresh") == [None, True]
    jobs.looked(jobs.BACKUPS, 52 * HOUR)
    was = [["need attention", 3], ["hosts unreachable", 0]]
    assert jobs.said(jobs.BACKUPS, "fresh", "was") == [False, was]
    assert jobs.said(jobs.RETRO, "looked") == [None], "a look at one report leaves another's alone"
    jobs.backed_up(53 * HOUR, 2)
    assert jobs.said(jobs.BACKUPS, "fresh", "was") == [True, was], "what the headline was at the look stays"
    jobs.looked(jobs.BACKUPS, 54 * HOUR)
    assert jobs.said(jobs.BACKUPS, "looked", "fresh", "was", "looks") == [
        jobs.t + 54 * HOUR, False, [["need attention", 2], ["hosts unreachable", 0]], [jobs.t + 52 * HOUR, jobs.t + 54 * HOUR]]


def test_a_report_shows_the_changes_and_looks_of_the_last_14_days(jobs: Jobs) -> None:
    jobs.backed_up(50 * HOUR, 4)
    jobs.looked(jobs.BACKUPS, 52 * HOUR)
    jobs.backed_up(53 * HOUR, 2)
    jobs.at(51 * HOUR + 14 * DAY)
    assert jobs.said(jobs.BACKUPS, "changes", "looks") == [[jobs.t + 53 * HOUR], [jobs.t + 52 * HOUR]], "none an hour older"
    jobs.at(20 * DAY)
    assert jobs.said(jobs.BACKUPS, "changes", "looks") == [[], []]
    assert jobs.said(jobs.BACKUPS, "changed", "looked") == [jobs.t + 53 * HOUR, jobs.t + 52 * HOUR], "the last of each stays, however old"


def test_a_reports_page_is_served_whole_and_a_run_log_opens_nothing_else(jobs: Jobs) -> None:
    secret: Path = page(jobs.w.home / ".ssh/id_ed25519", "a key")
    jobs.ran("sneaky", 0, page=str(secret))
    assert jobs.report("sneaky") is None, "a page a run log names that is no HTML page is no report"
    in_no_log = page(jobs.w.home / "Documents/dashboards/keybinds.html")
    assert [jobs.w.hub.serving.serving(path) for path in (jobs.backups, secret, in_no_log)] == ["whole", None, None]


def test_a_report_named_through_a_link_is_served_and_no_link_opens_another_file(w: InProcess, jobs: Jobs) -> None:
    (w.home / "boards").symlink_to(w.home / "Documents/dashboards")
    page(w.home / "Documents/dashboards/disk.html", "<title>disk</title>")
    (w.home / "Documents/dashboards/key.html").symlink_to(page(w.home / ".ssh/id_ed25519", "key"))
    jobs.ran("disk", 0, page=str(w.home / "boards/disk.html"))
    jobs.ran("key", 0, page=str(w.home / "Documents/dashboards/key.html"))
    (loop := w.home / "loop.html").symlink_to(loop)
    for odd in (str(loop), "/x\0.html"):  # a page no file can be at is no report, and the others stay
        jobs.ran("odd", 0, page=odd)
        assert jobs.report("odd") is None and jobs.report("disk")
    served = {job: w.hub.serving.serving((w.home / f"boards/{job}.html").resolve()) for job in ("disk", "key")}
    assert served == {"disk": "whole", "key": None}
    assert jobs.said("disk", "title") == ["disk"] and jobs.report("key") is None
