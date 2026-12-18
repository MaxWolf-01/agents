Your shell tool is `run_command` and you read a file with `view_file`; where the other rules speak of a shell call or a read, they mean these.
Where the waiting rules say a shell call comes back as a `job` after 30 s, that does not hold here yet: start a call that may run long with `job run` yourself, and wait on it with `job wait`.
You start a subagent with `invoke_subagent`, and it works in your checkout.
This session has no session page yet: where the other rules send an answer to the page, give it in the chat.
