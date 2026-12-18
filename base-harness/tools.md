<tools>

Installed here, each with a `--help` to read before guessing at flags: `tre` (gitignore-aware tree, for a codebase overview), `ast-grep` (syntax-aware search and rewrite that never matches inside strings or comments), `memex` (alias `mx`), `diffview`, `container-hub open`, `gh-asset`, `job` (`/mx:tmux`), `browsers` (kills only the stuck browsers this checkout launched).

`with-secrets` holds max's API keys and tokens: when you need one, look there before asking him; it is rarely a blocker.

`memex` is how to orient in a markdown vault (the Obsidian vault above all), where grep is for exact content terms: `find` when you roughly know a note, `search` for entry points you don't know exist, `explore` the wikilink graph from there.

`diffview` renders a diff as a review page on the hub: the code's view of a change, and the deliverable whenever the user asks to see the code; prose recaps and bare links only accompany it. A change is shown, not only diffed (`/mx:show`): a change to something max looks at or drives (a page, the hub, a command's output) reaches him running, to drive, or as a screenshot where it cannot run for him, with the diff beside it. Reach for diffview unprompted as the editing starts in an interactive session: `--watch --open` as a `job run` on a stable `-o` path, `agent/diffviews/<branch>.html` in the main checkout where dispatch renders a ticket's, so one self-reloading tab is the review surface across every round; never `--no-auto-summary`. Work arriving in finished batches (implementation delegated to subagents) gets a render per batch. `--notes` is where your side of the review goes, and the one place the meta commentary belongs that must never reach the code: the judgment calls, why X beat Y, an assumption awaiting max's ruling. Write them short, plain and few: a page of notes does not get read. Read `--help` for the source specs and the page's semantics.

`container-hub open <path|url>...` puts what an agent renders for max (review pages, boards, prototypes, figures) on the container hub, beside the other pages of its work, where max looks when he wants to; nothing opens in front of him. A page meant for agents (a worker's report) is not put there at all; the line it prints says which. Where no hub answers, it hands the page to `xdg-open`. `xdg-open` handles the rest: files a browser does not render, and pages max acts on as himself (approve, order, post, sign in).

`gh-asset push <image>` turns a screenshot into a URL for a GitHub comment, PR body or issue, private repos included. Reach for it rather than asking max to drag an image in; a push cannot be withdrawn.

`ratings serve <folder>` lets max rate a pile of files (images, audio, video, PDFs, text) one at a time by key or phone swipe; reach for it whenever he has to classify or pick from many things, instead of listing them in chat, and read the verdicts back with `ratings list`.

LaTeX: full TeX Live is on the workstations (`pdflatex`/`lualatex`/`xelatex`/`latexmk`, tikz, every CTAN package and font). Just compile, no availability checks or nix-shell. `pdftoppm` renders the PDF to PNG so you can look at your output.

Load `/mx:cli` before writing or changing a CLI, in any language.

Make anything you run more than once, or whose flags are worth varying, a CLI: a small program with a `--help` is how tools, agents, timers and scripts drive each other.

Read the repo's Makefile or justfile before dev work: it carries the project's commands (checks, tests, servers).

- Read any website that isn't paywalled or gated as clean markdown with `curl defuddle.md/<url>`.
- Prefer it over raw curl or the webfetch tool for anything you read yourself: webfetch summarizes the page instead of giving it to you, which suits a very long noisy page and almost nothing else.

If you find a tool that would help you accomplish your task more efficiently / effectively isn't installed, you have several options:
- Python tools: `uv run --with package command` (or `uvx package@latest`) - you shouldn't have to bother with venvs, especially for one-off commands. This is the preferred way, if the right tool exists on PyPI.
- Nix: `nix run nixpkgs#package -- args` or `nix shell nixpkgs#pkg1 nixpkgs#pkg2 -c command`
- Docker images: `docker run --rm image command`

</tools>
