Your shell tool is `run_command` and you read a file with `view_file`; where the other rules speak of a shell call or a read, they mean these.
A shell call here does not yet come back as a `job` after 30 s: start one that may run long with `job run` yourself, and wait on it with `job wait`.
You start a subagent with `invoke_subagent`, and it works in your checkout.
