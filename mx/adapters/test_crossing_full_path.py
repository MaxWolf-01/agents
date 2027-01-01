"""Two versions of mx that share messages, each in processes of its own: between two machines, and on one.

Run: make test-full-path TESTS=mx/adapters/test_crossing_full_path.py
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import mailbox
from crossing_checks import LAP, PC, Machine, world_of
from mailbox_checks import SESSION, msg
from versions import ROOT, of_version, the_one_before

LATER = {"later": {"by": ["max", 1.5]}}  # a field that neither version knows
SAYS = "import base_harness, crossing, json, sys; side = crossing.Side(sys.argv[1], print); print(json.dumps(side.look()))"
HEARS = "import base_harness, crossing, json, sys; side = crossing.Side(sys.argv[1], print); print(json.dumps([a for line in json.load(sys.stdin) for a in side.hear(line)]))"


def runs(mx: Path, on: Machine, code: str, peer: str, heard: list[dict] | None = None) -> list[dict]:
    with on.here():
        done = subprocess.run([sys.executable, "-c", code, peer], input=json.dumps(heard), env=os.environ | {"PYTHONPATH": str(mx / "adapters")},
                              capture_output=True, text=True, timeout=120, check=False)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


@pytest.mark.full_path
@pytest.mark.starts_process
@pytest.mark.parametrize("sender_is_older", [True, False])
def test_a_message_crosses_between_this_mx_and_the_one_before(tmp_path: Path, sender_is_older: bool) -> None:
    this, before = ROOT / "mx", of_version(the_one_before("mx/adapters/mailbox.py"), tmp_path / "before")
    sender, receiver = (before, this) if sender_is_older else (this, before)
    letter = msg("note", about="", sender="max", wake=False) | {"letter": True}
    with world_of(tmp_path, LAP, PC) as world:
        world.gives(LAP, PC)
        with world[LAP].here():
            # An older one takes the field out of what it moves, so there it lies on its way already.
            mailbox.write_atomic((mailbox.out_root if sender_is_older else mailbox.mail_root)() / SESSION / "msg-note.json", json.dumps(letter | LATER))
        world.takes(PC, LAP)
        said = runs(sender, world[LAP], SAYS, PC)
        [put] = [line["put"]["message"] for line in said if "put" in line]
        assert put == letter | LATER | {"machine": LAP}
        answers = runs(receiver, world[PC], HEARS, LAP, said)
        assert {"got": {"id": "note"}} in answers
        [there] = world[PC].mail()
        assert there == letter | {"machine": LAP} | (LATER if sender_is_older or "later" in there else {})
        runs(sender, world[LAP], HEARS, PC, answers)
        assert not world[LAP].mail() and LAP not in world.owed(), "it is on one machine alone"


HOOK = """import base_harness, json, mailbox, pathlib, sys
transcript = pathlib.Path.home() / "t.jsonl"
said = mailbox.for_tool_hook(sys.argv[1], "ctx-1111", transcript, None)
transcript.open("a").write(said + "\\n")
print(json.dumps([m["id"] for m in json.load(sys.stdin) or [] if "[mx-mail:%s]" % m["id"] in said]))"""
LEAVES = "import base_harness, json, mailbox, sys; [mailbox.deposit(sys.argv[1], m) for m in json.load(sys.stdin)]; print('[]')"


@pytest.mark.full_path
@pytest.mark.starts_process
def test_both_read_what_the_other_leaves_on_the_same_machine_once_and_letters_are_there_for_both(tmp_path: Path) -> None:
    this, before = ROOT / "mx", of_version(the_one_before("mx/adapters/mailbox.py"), tmp_path / "before")
    with world_of(tmp_path, LAP) as world:
        lap = world[LAP]
        with lap.here():
            (Path.home() / "t.jsonl").touch()
        read: list[str] = []
        for turn, (leaves, reads) in enumerate([(before, this), (this, before), (this, this), (before, before)] * 2):
            letter = msg(f"letter-{turn}", about="") | {"letter": True, "wake": False}
            messages = [msg(f"m-{turn}", about=""), msg(f"j-{turn}:remind:1", about=f"job:j-{turn}"), msg(f"j-{turn}", about=f"job:j-{turn}"), letter]
            runs(leaves, lap, LEAVES, SESSION, messages)
            for mx in (reads, reads, before, this):
                read += runs(mx, lap, HOOK, SESSION, messages)
        assert sorted(read) == sorted(id for turn in range(8) for id in (f"m-{turn}", f"j-{turn}"))
        assert sorted(one["id"] for one in lap.mail()) == [f"letter-{turn}" for turn in range(8)]
