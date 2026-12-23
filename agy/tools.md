---
trigger: always_on
description: "What max's instructions mean here: this harness's own tools, waiting on a long call, and how a turn ends."
---

Your shell tool is `run_command` and you read a file with `read_file`; where max's instructions speak of a shell call or a read, they mean these.
Where the waiting rules say a shell call comes back as a `job` after 30 s, that does not hold here yet: start a call that may run long with `job run` yourself, and wait on it with `job wait`.
You start a subagent with `invoke_subagent`, and it works in your checkout.
A reply with neither text nor a tool call is refused here and costs another call of the model: where the session page's rules end a turn without a chat message, end it on the one word `Done.`.
