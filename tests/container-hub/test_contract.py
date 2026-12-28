"""The page's types of what the hub answers (mx/hub/page/contract.ts) hold for a hub's own answers, no field left out on either side."""

import json
import shutil
import subprocess

import pytest

from fakes import MX, InProcess, page
from hub.units import rail_index
from hub_checks import ORCHESTRATOR, SPIKER, note_of

TSC = MX.parent / "node_modules" / ".bin" / "tsc"


@pytest.mark.full_path
@pytest.mark.starts_process
def test_the_hubs_answers_are_what_the_contract_says(w: InProcess) -> None:
    if not TSC.exists():
        pytest.skip("no TypeScript compiler: make node_modules")
    w.registered(ORCHESTRATOR, "busy", w.clock.tick())
    w.opened(page(w.home / "notes/a.html"), ORCHESTRATOR)
    asking = w.home / ".claude/session-pages" / ORCHESTRATOR
    page(asking / "index.html")
    w.turn_record(asking, 1, "Two ways", questions=("Q1",), todos=("A1",))
    w.opened(note_of(w, SPIKER), SPIKER)
    w.hub.kept.mark("pin", {"unit": ORCHESTRATOR, "place": 1})
    said = {"Index": rail_index(w.hub.units.hub_view()), "Details": w.hub.units.unit_read(ORCHESTRATOR)}
    assert said["Index"]["units"] and said["Details"]["members"] and said["Details"]["asks"]
    project = w.scratch / "contract"
    project.mkdir()
    shutil.copy(MX / "hub/page/contract.ts", project)
    lines = [f"export const {name}: C.{name} = {json.dumps(answer)};" for name, answer in said.items()]
    (project / "said.ts").write_text("\n".join(["import type * as C from './contract.ts';", *lines]))
    ran = subprocess.run([str(TSC), "--strict", "--noEmit", "--module", "preserve", "--allowImportingTsExtensions", "--target", "esnext",
                          "--types", "", str(project / "said.ts")], capture_output=True, text=True, check=False)
    assert ran.returncode == 0, ran.stdout
