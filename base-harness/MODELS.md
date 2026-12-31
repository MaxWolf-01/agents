# Which model does which work

These are max's defaults: start from the row that describes the work best, and leave it where you have a reason, which you give in your answer or report.
A model he names comes before any row.

| Work | Kind | Model and effort |
| --- | --- | --- |
| machine learning | `ml` | `gemini-4-neon` high; `claude-opus-5-6` high when that is full |
| reviewing prose or code | `review` | the family that did not write it, `gemini-4-neon` high or `claude-opus-5-6` high; the other when that is full |
| regular code and UI, lookups, errands | `code` | `claude-opus-5-6` low, medium where it is more sophisticated |
| critical code (harness, infrastructure, app logic), and orchestrating any work | `critical` | `claude-opus-5-6` medium, or more |
| planning, grilling, research, design, discussion | `think` | `claude-opus-5-6` high; `gemini-4-neon` high when that is full |
| narrating, talking, writing | `light` | `gemini-4-neon` medium; `claude-opus-5-6` low when that is full |

Once a row's first model is full and none of its others is known to have room, `agy/claude-opus-5-5` takes the work, at the effort of the row's Claude model: Opus 5.5, not 5.6, on the week of Antigravity's plan that its Claude models share.
The work waits while that week is full too.
A name that opens with `agy/` runs on Antigravity wherever a model is asked for: `dispatch ctl spawn`, `spawn`, `model-runs` and `sessions start`.
For planning, research and design max takes either, and the first is the one he prefers at the time.

`pick-model <kind>` answers from this table, from what each subscription has left and from what may run there unattended: ask it before you start an agent, with `--runs task` for a subagent on this machine and `--runs worker` for a dispatched worker.
To change a default, edit its line in `mx/skills/pick-model/kinds.toml` in the agents repo and run `tools/model_guide.py`, which writes the table; the installed `pick-model` follows with the next release of mx.

## Effort

On Opus 5.6 thinking is always on, and lowering the effort cuts it more reliably than a prompt asking for less.
Its effort barely moves the result on agentic coding (FrontierCode 2.0: 56% at `low`, `medium` and `high`, 58% at `xhigh`), and still does on research and judgment (WANDR deep research: 70% at `low`, 72.5% at `high`, 76% at `max`).
Neon's effort moves it everywhere: on Artificial Analysis's index it scores 39 at `low`, 50 at `medium` and 57 at `high`, where Opus 5.6 has 59 at `low`.
So where no row settles it: `low` for mechanical work whose result something checks, `medium` for everyday work and wherever a wrong claim would go unchecked, and `high` for work that scales with thinking.
`xhigh` is for an exceptionally hard problem or where max asks for more thinking; never `max`.

The figures by effort, and their sources, are in `agent/research/27-neon-and-opus-by-effort.md` of the agents repo.
