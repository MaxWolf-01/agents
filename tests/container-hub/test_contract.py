"""The page's types of what the hub answers (mx/hub/page/contract.ts) hold for a hub's own answers, no field left out on either side."""

import json
import shutil
import subprocess
from types import SimpleNamespace

import pytest

from fakes import MX, InProcess, page
from hub.session.ownership import USER
from hub.server import ROUTES
from hub.units import rail_index
from hub_checks import ORCHESTRATOR, SPIKER, note_of, titled

PROPOSER = "acacacac-0000-4000-8000-000000000003"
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
    w.killed(SPIKER)
    page(w.home / "logs/runs/retro.jsonl", json.dumps({"ts": "2026-12-20T10:00:00+01:00", "unit": "retro", "outcome": "ok", "page": str(page(w.home / "retro.html")),
                                                       "headline": {"open tickets": 3}}) + "\n")
    w.hub.queue.judgments_file, w.hub.queue.rank_command = w.home / "hv/judgments.json", "true"
    page(w.home / "hv/judgments.json", json.dumps({"ticket/app:idea": {"urgent": 1, "important": 1, "why": "", "step": "", "left": True}}))
    app = w.repo("app", [("idea", None, PROPOSER)])
    page(app / "agent/board.html")
    page(app / "agent/tickets/idea.md", "---\nstatus: proposed\npriority: 2\nsize: S\n---\n\n# An idea\n\n## Brief\n\nAn idea.\n\n## Questions\n\n- [D1] **Is it wanted?** Say.\n")
    w.registered(PROPOSER, "idle", cwd=app)
    page(w.home / "hv/ranking.json", json.dumps({"pid": 1, "started": "1", "last": 1000, "next": None, "running": False, "every": 3000}))
    said = {"Index": rail_index(w.hub.units.hub_view()), "Details": w.hub.units.unit_read(ORCHESTRATOR),
            "Reports": w.hub.reports.reports_answer(), "StartOffer": w.hub.starts.start_form(), "Targets": w.hub.moves.targets()}
    copied, gone = w.hub.owner.copies / "pc" / USER, "77777777-0000-4000-8000-000000000077"
    page(copied / ".claude/projects/-alpha" / f"{gone}.jsonl", titled("ai", "on the host that is down", gone))
    page(copied.with_name(f"{USER}.pulled.json"), json.dumps({"at": 3, "home": "/home/a"}))
    skipped = w.hub.acts.act({"id": f"{ORCHESTRATOR}/Q1", "act": "skip"})[1]["mark"]
    later = next(r for r in ROUTES if r.address == "/api/later").answer(SimpleNamespace(hub=w.hub))[1]
    listed = w.hub.queue.life_items("followup", [{"title": "Pay the rent", "due": None}])
    from_copy = w.hub.units.with_copies("pc", None, f"/api/u/{gone}")
    assert from_copy and said["Index"]["ranking"] and any(u["killed"] for u in said["Index"]["units"]) and said["Details"]["members"] and said["Details"]["asks"]
    assert [t["asks"] for t in said["Index"]["tracked"]["items"]] == [["idea D1"]] and said["Index"]["judged"]["items"]["ticket/app:idea"]["left"]
    assert said["Reports"]["reports"] and said["StartOffer"]["harnesses"]
    project = w.scratch / "contract"
    project.mkdir()
    shutil.copy(MX / "hub/page/contract.ts", project)
    lines = [f"export const {name}: C.{name} = {json.dumps(answer)};" for name, answer in said.items()]
    lines += [f"export const {name}: {kind} = {json.dumps(answer)};" for name, kind, answer in (
        ("fromACopy", "C.Details", from_copy), ("skipped", "C.Mark", skipped), ("later", "{ times: C.LaterTime[] }", later), ("listed", "C.LifeItem[]", listed))]
    (project / "said.ts").write_text("\n".join(["import type * as C from './contract.ts';", *lines]))
    ran = subprocess.run([str(TSC), "--strict", "--noEmit", "--module", "preserve", "--allowImportingTsExtensions", "--target", "esnext",
                          "--types", "", str(project / "said.ts")], capture_output=True, text=True, check=False)
    assert ran.returncode == 0, ran.stdout
