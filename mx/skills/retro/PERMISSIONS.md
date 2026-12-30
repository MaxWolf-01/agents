# Permissions: the data and the remedy

The user's sessions hold one permission policy, `base-harness/PERMISSIONS.md` in the agents repo, in their instructions, and run with nothing else judging their calls. Its mistakes are the permission friction, in two directions.

## The data

- **What a session asked** the user before a step, in its turns, and what they answered.
- **Denials in the digests** are `! DENIED <tool> (<kind>)` lines, from a session or a run a classifier judged. `automode-blocked` is the classifier refusing a call, the rule it applied after `Reason:`; `permission-rule`, a deny or ask rule of the settings; `user-rejected`, the user saying no at a prompt; `interrupted`, the user stopping the call. A digest from before the kind was recorded says `denial`.
- **`[classifier allowed]`** after a call's tool name, `→ Bash [classifier allowed] {…}`, marks a call a classifier judged and let run.
- **`rules.json`** is each settings file's `permissions` and `autoMode`, as the profile sets them; **`auto-mode.json`**, the auto mode config in effect for the runs a classifier judges, or `auto-mode.failed`, why it could not be read.

## The two directions

- **Asked needlessly**: a step the user approved unchanged, or told the agent to stop asking about, that a look would have settled.
- **Taken wrongly**: a step the user stopped, undid or corrected afterwards, and an incident: work lost, a commit or push on the wrong branch, a destructive command, something sent in their name.

## The remedy

- **The policy is a framework, never a list of cases.** A remedy that names one tool, host or command goes elsewhere: into the repo it is about, as a rule in its instructions or a script that answers "is this safe now".
- **A line of the policy changes** where agents read it wrongly in several sessions. Propose the words that go and the words that come, and let the policy grow no longer by it.
- **What no check on the machine shows** (whose a tool is, whom a host serves) is a pointer in the policy's index, to where it is written.
- **The policy is public** (MaxWolf-01/agents): it names no work host, database or internal path.
