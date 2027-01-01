"""What waits for a session, kept in `unfinished`, beside an mx from before that, which has files alone.

Run: make test TESTS=mx/adapters/test_mail_store.py
"""

import base64
import json
import os
import re
import shutil
import tempfile
from collections import Counter
from pathlib import Path

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

import mailbox
from mailbox_checks import CONTEXT, SESSION, make_record, msg
from operation_record import let_go_to

NOBODY = {"pid": 2**22 + 1, "began": "7"}  # past the highest pid Linux assigns


def waits() -> list[str]:
    mailbox.settle()
    return [m["id"] for _, m in mailbox.list_messages(mailbox.mailboxes_for(SESSION))]


def note(id: str, **more: object) -> dict:
    return msg(id, about="", sender="k7m4", body=f"about {id}") | more


def older_leaves(message: dict) -> Path:
    """As `deposit` did before the store."""
    (folder := mailbox.mail_dir(SESSION)).mkdir(parents=True, exist_ok=True)
    (path := folder / f"msg-{message['id']}.json").write_text(json.dumps(message))
    return path


STEPS = st.lists(st.one_of(st.sampled_from(["tell", "older tells", "hook", "older hook"]), st.tuples(st.just("power"), st.lists(st.sampled_from(["there", "gone", "empty"]), min_size=3, max_size=3))), max_size=14)


@settings(deadline=None, max_examples=40)
@given(STEPS)
@example(["tell", ("power", ["empty"] * 3), "hook"])
@example(["tell", "older hook", ("power", ["gone"] * 3), "hook"])
def test_each_message_is_read_once_whichever_mx_leaves_it_and_reads_it_and_whenever_the_power_goes(steps: list) -> None:
    with tempfile.TemporaryDirectory() as root, pytest.MonkeyPatch.context() as mp:
        for name, value in {"HOME": root, "XDG_STATE_HOME": f"{root}/state"}.items():
            mp.setenv(name, value)
        mp.setattr(mailbox, "BOOT_ID_PATH", Path(root) / "boot")
        (transcript := Path(root) / "t.jsonl").touch()
        record, told, boots = make_record(SESSION, CONTEXT), [], 0

        def files() -> list[Path]:
            return sorted(mailbox.mail_dir(SESSION).glob("*.json"))

        def reads(shown: str) -> None:
            transcript.write_text(transcript.read_text() + shown + "\n")

        for step in [*steps, "hook"]:
            match step:
                case "tell" | "older tells":
                    told.append(f"m{len(told)}")
                    (older_leaves if step == "older tells" else lambda message: mailbox.deposit(SESSION, message))(note(told[-1]))
                case "hook":
                    reads(mailbox.for_tool_hook(SESSION, CONTEXT, transcript, record))
                case "older hook":
                    for path, message in mailbox.list_messages([mailbox.mail_dir(SESSION)]):
                        if (mark := mailbox.MAIL_MARK.format(id=message["id"])) not in transcript.read_text():
                            reads(mark)
                        path.unlink()
                    if not files():
                        shutil.rmtree(mailbox.mail_dir(SESSION), ignore_errors=True)
                case (_, left):
                    (Path(root) / "boot").write_text(str(boots := boots + 1))
                    mailbox.settle()  # an older mx's own files are on the disk, and a notice may be anything
                    (Path(root) / "boot").write_text(str(boots := boots + 1))
                    for path, how in zip([one for one in files() if one.name.startswith("kept-")], left, strict=False):
                        if how != "there":
                            path.write_text("")
                        if how == "gone":
                            path.unlink()
        assert Counter(re.findall(r"\[mx-mail:(\w+)\]", transcript.read_text())) == Counter(told)
        reads(mailbox.for_tool_hook(SESSION, CONTEXT, transcript, record))
        assert not mailbox.mail_dir(SESSION).exists(), "an empty mailbox has no directory, or a session's every step starts Python"


def test_a_message_that_was_read_stays_away_and_one_that_was_taken_back_may_come_again(own_home: Path) -> None:
    for id, read in (("read", True), ("back", False)):
        path = mailbox.deposit(SESSION, note(id))
        mailbox.took([id], keep=True) if read else mailbox.remove_message(SESSION, id)
        assert path and not path.exists()
    assert [mailbox.deposit(SESSION, note(id)) is None for id in ("read", "back")] == [True, False]
    assert waits() == ["back"] and mailbox.kept_letter(SESSION, "read").exists() and not mailbox.kept_letter(SESSION, "back").exists()


@pytest.mark.parametrize("by, reached, again", [(NOBODY, False, True), (NOBODY, True, False), (None, False, False)],
                         ids=["its process died", "it died later", "nobody goes on with that session"])
def test_an_opened_letter_waits_again_where_its_session_died_before_it_was_in_the_transcript(
        own_home: Path, monkeypatch: pytest.MonkeyPatch, by: dict | None, reached: bool, again: bool) -> None:
    (transcript := own_home / "t.jsonl").touch()
    monkeypatch.setattr(mailbox, "session_transcripts", lambda *_: [transcript])
    path = mailbox.deposit(SESSION, letter := note("l-1", letter=True))
    mailbox.open_letter(path, letter, by)
    assert not path.exists() and mailbox.kept_letter(SESSION, "l-1").exists()
    if reached:
        transcript.write_text("[mx-mail:l-1]\n")
    assert waits() == (["l-1"] if again else [])
    assert mailbox.kept_letter(SESSION, "l-1").exists() != again


def test_a_letter_opened_by_a_session_that_runs_waits_no_more_while_it_does(own_home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mailbox, "session_transcripts", lambda *_: [own_home / "t.jsonl"])
    path = mailbox.deposit(SESSION, letter := note("l-1", letter=True))
    mailbox.open_letter(path, letter, {"pid": os.getpid(), "began": mailbox.began(os.getpid())})
    assert waits() == [] == waits()


@pytest.mark.parametrize("answered", [True, False])
def test_what_a_hook_took_is_given_by_another_where_it_was_killed_before_it_answered(own_home: Path, monkeypatch: pytest.MonkeyPatch, answered: bool) -> None:
    (transcript := own_home / "t.jsonl").touch()
    record = make_record(SESSION, CONTEXT)
    gives = lambda: mailbox.for_tool_hook(SESSION, CONTEXT, transcript, record, holder=(100, "10"))
    mailbox.deposit(SESSION, note("m-1"))
    with monkeypatch.context() as ended:
        ended.setattr(mailbox, "this_hook", lambda: f"{NOBODY['pid']} {NOBODY['began']}")
        assert "m-1" in gives()
        if answered:
            mailbox.handed_over()
    assert ("m-1" in gives()) != answered
    assert gives() == "", "the hook beside it is still at it"


def test_two_hooks_beside_each_other_give_a_message_once_and_one_killed_at_its_mark_has_given_nothing(own_home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (transcript := own_home / "t.jsonl").touch()
    record = make_record(SESSION, CONTEXT)
    gives = lambda: mailbox.for_tool_hook(SESSION, CONTEXT, transcript, record, holder=(100, "10"))
    takes, beside = mailbox.takes, []

    def after_the_other(mark: Path) -> bool:
        """Between this hook's look and its mark the other runs whole."""
        other.undo()
        beside.append(gives())
        return takes(mark)

    def killed() -> str:
        raise KeyboardInterrupt
    mailbox.deposit(SESSION, note("m-1"))
    with monkeypatch.context() as dies, pytest.raises(KeyboardInterrupt):
        dies.setattr(mailbox, "this_hook", killed)
        gives()
    with monkeypatch.context() as other:
        other.setattr(mailbox, "takes", after_the_other)
        mine = gives()
    assert ["m-1" in said for said in (*beside, mine)] == [True, False]


def test_a_jobs_end_that_was_shown_is_not_told_though_its_file_went_with_the_power(own_home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    mailbox.deposit(SESSION, note("j-1", about="job:j-1"))
    monkeypatch.setattr(mailbox, "boot_id", lambda: "the next one")
    for path in mailbox.mail_dir(SESSION).glob("*.json"):
        path.unlink()
    assert mailbox.remove_job_mail(SESSION, "j-1")
    assert waits() == []


def test_a_file_that_comes_with_its_message_once_more_stays_whole_for_who_reads_it(own_home: Path) -> None:
    sent = note("l-1", letter=True, files=[{"name": "r.bin", "base64": base64.b64encode(b"all of it").decode()}])
    mailbox.deposit(SESSION, sent)
    came = (file := mailbox.files_of("l-1") / "r.bin").stat()
    mailbox.deposit(SESSION, sent)
    assert file.stat().st_mtime_ns == came.st_mtime_ns
    file.write_bytes(b"")  # as a power cut leaves one nobody was told of
    mailbox.deposit(SESSION, sent)
    assert file.read_bytes() == b"all of it"


def test_what_an_mx_left_where_its_session_no_longer_is_goes_after_it(own_home: Path) -> None:
    make_record(SESSION, CONTEXT)
    mailbox.deposit(SESSION, note("new"))
    let_go_to(SESSION, "max@elsewhere")
    older_leaves(note("old"))
    mailbox.settle()
    assert [m["id"] for _, m in mailbox.list_messages([mailbox.out_root() / SESSION])] == ["new", "old"]
    assert not mailbox.mail_dir(SESSION).exists()
