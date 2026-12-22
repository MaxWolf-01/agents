<models>
Which model does which work, and at which effort: a piece of work goes to the first row that describes it.
A model max names decides first.
Before you start an agent, ask `pick-model <kind> --runs task` for a subagent on this machine, `--runs worker` for a dispatched worker: it answers from this table, from what each subscription has left, and from what may run there unattended.

<!-- The table is written from mx/skills/pick-model/kinds.toml: edit that, then run tools/model_guide.py. -->

| Work | Kind | Model and effort | Stands in |
| --- | --- | --- | --- |
| judging prose or code that is already written | `review` | the family that did not write it: `gemini-4-neon` at high, for what Claude wrote; `claude-opus-5-6` at high, for what Gemini wrote | the family that did |
| machine learning: models, training, data, experiments | `ml` | `gemini-4-neon` at high | `claude-opus-5-6` at high |
| code whose result a test, a build or a review checks, UI design aside | `checked` | `claude-opus-5-6` at low | none: the work waits |
| any other code, and all UI design | `code` | `claude-opus-5-6` at medium | none: the work waits |
| a session the user talks with a lot: planning, grilling, orchestrating | `talk` | `gemini-4-neon` at medium | `claude-opus-5-6` at medium |
| research, analysis and design | `research` | `claude-opus-5-6` at high | none: the work waits |
| writing, or work with much prose in it | `prose` | `gemini-4-neon` at medium | `claude-opus-5-6` at medium |
| a lookup or an errand, and nothing above | `chore` | `claude-opus-5-6` at low or `gemini-4-hydrogen` at low: the one with more of its week left for the time to its reset | the other |

Effort is how much a model thinks.
On Opus 5.6 thinking is always on, and lowering the effort cuts it more reliably than a prompt asking for less.
On agentic coding its effort barely moves the result (FrontierCode 2.0: 56% at `low`, `medium` and `high`, 58% at `xhigh`); on research and judgment it still does (WANDR deep research: 70% at `low`, 72.5% at `high`, 76% at `max`).
So where no row settles it: `low` for mechanical work whose result something checks, `medium`, its default, for everyday work and wherever a wrong claim would go unchecked, and `high` for work that scales with thinking.
`xhigh` is for an exceptionally hard problem or where max asks for more thinking; never `max`.
(Anthropic's effort docs and the Opus 5.6 system card, 2026-12.)
</models>
