# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest"]
# ///
"""Which mx a run is said to have worked by. The oracle is the ticket `what-became-of-a-page-is-on-record`: the version of
mx and of the skills' text at that time."""

import json
from pathlib import Path

from installed import mx_at


def install(at: Path, skill: str = "Strike each word.") -> Path:
    (at / ".claude-plugin").mkdir(parents=True)
    (at / ".claude-plugin" / "plugin.json").write_text(json.dumps({"version": "1.2.6"}))
    (at / "skills" / "show").mkdir(parents=True)
    (at / "skills" / "show" / "SKILL.md").write_text(skill)
    return at


def test_a_skill_reworded_without_a_release_is_another_text_of_the_same_version(tmp_path: Path) -> None:
    released, same, reworded = (mx_at(install(tmp_path / name, *skill)) for name, skill in (("a", ()), ("b", ()), ("c", ("Strike most words.",))))
    assert released == same and released["version"] == reworded["version"] == "1.2.6"
    assert released["skills"] != reworded["skills"]


def test_a_workers_view_that_leaves_skills_out_names_the_install_it_is_of(tmp_path: Path) -> None:
    whole = install(tmp_path / "whole")
    (tmp_path / "view" / "skills" / "show").mkdir(parents=True)
    (tmp_path / "view" / ".claude-plugin").symlink_to(whole / ".claude-plugin")
    assert mx_at(tmp_path / "view") == mx_at(whole)


def test_a_host_that_holds_no_mx_has_none(tmp_path: Path) -> None:
    assert mx_at(tmp_path) is None
