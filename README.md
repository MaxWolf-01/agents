
### [mx](https://github.com/MaxWolf-01/agents/tree/master/mx): Agent Workflow Plugin

Markdown-based issue tracking, research artefacts, knowledge persistence, and session continuity for multi-session agent work. Uses [memex CLI](https://github.com/MaxWolf-01/memex) for wikilink + semantic knowledge base navigation.

See [mx/README.md](./mx/README.md) for details.

**Installation**

```bash
/plugin marketplace add MaxWolf-01/agents
```

```bash
/plugin install mx@MaxWolf-01
```

Then ask Claude to run `mx-check`: it says which tools the machine lacks and what each is for.
The plugin is one part of the setup: [On your machine](./mx/README.md#on-your-machine) says how to take the rest, and what in it fits max alone.

**Per-project enable/disable**

```
/plugin disable mx@MaxWolf-01 --scope project
/plugin enable mx@MaxWolf-01 --scope project
```

Or, in project's `.claude/settings.json`:
```json
{
  "enabledPlugins": {
    "mx@MaxWolf-01": true
  }
}
```

### [clankr](https://github.com/MaxWolf-01/clankr): Sandboxed Agent Fleet

Run coding agents in isolated Docker containers. `uvx clankr`; see [clankr repo](https://github.com/MaxWolf-01/clankr).

### References

Inspiration from:
- https://github.com/mattpocock/skills
  - [Software Fundamentals Matter More Than Ever](https://youtu.be/v4F1gFy-hqg)
  - [Full Walkthrough: Workflow for AI Coding — Matt Pocock](https://youtu.be/-QFHIoCo-Ko)
- https://github.com/mitsuhiko/agent-stuff
- https://github.com/cursor/plugins/tree/main/pstack
- [Simple Made Easy](https://mwolf.dev/library/simple-made-easy/simple-made-easy)
- https://github.com/cathrynlavery/diagram-design

