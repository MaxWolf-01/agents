# Demos

A **demo**, in the user's words, is a show made of the built thing's own output, walked through: the rendered page, the running tool, an annotated tutorial of either.

## A runnable artifact

What a show runs (a walkthrough that drives the tool, a script that renders a sample) is an executable file with a shebang, in whatever language it needs, taking no arguments; it is not a CLI, so `/mx:cli` does not bind it. It writes its output into an untracked `out/` beside itself, opens that output without waiting on it when a display is there, runs from a fresh checkout on any host where the project is installed, and says so when it fails rather than printing an empty result.
