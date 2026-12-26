# What to show

## What a reader can be shown

It sits on two axes. The **level** is what they look at: the **concept** (how it fits and why, drawn), the **code** (what is written: code, config, a prompt, a skill's prose) or the **output** (what it produces: a printout, a record, a render, what an agent answers). The **form** is the thing as it is, or how it changed.

| | as it is | how it changed |
| --- | --- | --- |
| concept | concept figure | concept diff |
| code | code listing | code diff |
| output | output | output diff |
| prose | abstract prose, narrated example | |

An example written from the head is a **narrated example** and says it is one; one made by running the thing is output.

The reader's question picks the level: how does it fit, what did you write, what will I see.
Whether something moved picks the form: a changed thing gets the diff form, a new thing the as-is form, and a decision nothing has built yet the concept level alone.
Combine cells wherever each adds what the others do not; the same scenario on the old and the new usually shows most.

- **A change to something the user looks at** (a page, a view, a command's output) is shown as that thing, opened, rendered or run, before and after where it existed.
- **A change to how things fit** (the architecture, a flow, an interface) is drawn at the concept level.
- **The code diff** sits beside either, and stands alone only where it makes the change plain at a glance (a typo, a rename). It lives on the review page, so a show quotes code only for an interface (what an agent or the user types) or the snippet a concept needs.

## What each level looks like, per shape

| Shape | Concept | Output |
| --- | --- | --- |
| A schema, a record, an API: a new entity or relation, a row, a document, a payload | ER diagram for the entities and their relations | a record the code writes, a CSV row or a JSON line; for an API, a request and its response |
| An exchange or a flow: three or more parties, an ordering that matters, a long or interactive run | sequence diagram | the flow run: a recording, or a tmux pane to attach to |
| A state with named transitions | state chart | |
| A new or moved module boundary | dependency diagram, with each arrow pointing the one way the dependency runs | |
| A prompt, a skill, a process change | sequence or dependency diagram, when the workflow moved | a role-played exchange: what the agent answered before, what it answers now, marked as role-play; a real session is output nobody reads, and most often the diff is all such a change needs |
| A script, a hook, a CLI | component diagram: the modules it reads and writes, when that moved | usage scenarios grouped by actor (the user, their agents, other programs): what each types, and what it produced |
| A page or a UI | | the page itself, running; screenshots beside it as the record; before the page exists, a prototype's render (`/mx:prototype`) |
| A research finding | a page of figures ([`PAGES.md`](PAGES.md), A research finding) | |
| A config or a keybinding | | the setting or the keystroke, and what it does |

Shape decides, never size: a one-column change gets no ER diagram, a two-table schema gets one.
A thing of several shapes gets every row it hits, and an empty cell is never padded.
Every document takes this table, an ADR included, though most ADRs hit no row.

The rows are examples, not the boundary: an artifact nothing here names is right whenever it shows the thing better.
An explanation built for learning wants a page in the distill.pub tradition, with figures the reader pokes at.
A process of several parts can grow its figure as the reader goes: each step redraws the last with one part added and in focus, the whole comes at the end, and a toggle shows every step at once (`docs/figures/story/` in the agents repo is a first, rough instance).

## A figure

A concept figure or a concept diff is one of two files, by how the picture is made:

- **A diagram whose layout Pele solves**: one Mermaid source and its SVG beside it, `<name>.mmd` and `<name>.svg`, named for what they show, both committed. Opened on its own it draws in Pele's default colours, so the both-schemes rule does not reach it.
- **A picture whose coordinates you place yourself**: one self-contained HTML file ([`SVG-FIGURES.md`](SVG-FIGURES.md)), which draws itself in either scheme. A figure heading for a document wants this shape, since the document needs both schemes.

Regenerate the render whenever the decision moves; a PNG for embedding is rendered on demand and stays untracked beside its source.
Several figures, or a diagram beside its sample instance, go on one page (`index.html`), every image on it at `width:100%; height:auto`.

## Media craft

- **Diagram**: Mermaid ([`mermaid/SKILL.md`](mermaid/SKILL.md)) when the layout should be solved for you; a hand-placed SVG ([`SVG-FIGURES.md`](SVG-FIGURES.md)) when the figure is the artifact and deserves the control.
- **State diagram**: each state is labelled as the reader sees it ("Waiting for a free slot") and each arrow as what happens ("the worker's turn ends"); code names (`slot_wait`, `exit 3`) stay in the code.
- **Struktogramm**: a procedure whose loops and branches are what the reader has to see ([`struktogramm/SKILL.md`](struktogramm/SKILL.md)).
- **Comparison**: a code diff (`diffview`), a table, two rendered variants side by side, or a blind test (`blind-test`, `/mx:grilling`) when the reader is to choose between them by taste.
- **Runnable code**: the smallest script that shows a behaviour, and its output ([`DEMOS.md`](DEMOS.md)). A design or a state model to be felt is `/mx:prototype`.
- **HTML/JS page**: interactive figures, animations, side-by-side panels and whole explainers ([`PAGES.md`](PAGES.md)).
- **Animation**: a process unfolding over time. Interactive JS the reader steps and scrubs usually beats a linear video; manim is for math-heavy scenes.
