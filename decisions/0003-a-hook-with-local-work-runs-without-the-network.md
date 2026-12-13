# A hook whose work is local runs without the network

A hook that does local work (a commit, a check, a page render) finishes that work with no network, and with a network that accepts connections and never answers.
Only work that is itself remote, such as a push or a model call, may need the network.
Hooks run at moments nobody chose for their connection, under a deadline or with someone waiting: a session that ended behind a train's captive portal lost the commit of its records, because `uv run --script` waited on PyPI before the hook's own code ran.

## Consequences

- The rule covers how a hook starts, not only what its code does: `uv run --script` on a script with dependencies may ask the package index, so such a hook starts with `--offline` or needs no packages.
- `--offline` fails where uv's cache does not hold the packages, so something that may use the network has to fill the cache first.
- A hook that does both does its local work first, and losing the remote part leaves the local part done.
- A hook's check runs it as it is installed, behind a network that never answers: a network that refuses at once hides the wait.
