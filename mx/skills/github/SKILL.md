---
name: github
description: "Writing to GitHub under the user's name: issues to projects they don't maintain, PR titles and bodies. Use when a dependency, tool or service turns out broken, undocumented or wrong and its maintainers should hear about it; when opening a PR, at work or in open source; when closing out a PR's review; when rewriting the PRs `gh stack submit` opened."
argument-hint: "[what to write, and where]"
---

Everything written here goes out on the user's account, to people who owe them no attention. Load `/mx:writing-for-humans` first for the sentence-level standard; this skill adds what a GitHub document carries, in what order, and the gate before it is published.

What each kind of document holds is in its companion:

- **An issue on a project the user doesn't maintain**: [ISSUE.md](ISSUE.md), from earning the filing to the title and body.
- **A PR**, its title and body, and closing out its reviews: [PR.md](PR.md).

## The reader

The reader is cold: a maintainer or a colleague who was not in the session, deciding from the first screen whether the rest is worth their time. Five rules hold for every document:

- **The first screen carries the point.** An issue opens on its finding, a PR on what it changes, in plain words before any identifier. Done: a reader who skims the first screen and stops there has the point.
- **`<details>` holds what not every reader needs**: evidence, logs, a long table, a side finding. A block's summary names its contents plainly, the way a table caption does ("Reviewer request size, before and after"), never as a headline.
- **Describe; let the reader judge.** "The connection closes after one byte" survives scrutiny where a severity claim invites an argument. Say what was checked and what was inferred: an untested corner is cheap to flag and expensive to be caught on.
- **A title states; it never teases**: no headline phrasing, no question, no pun, no emoji.
- **English**, whatever language the session ran in.

## Disclaimer

An issue or PR on a repo that is neither under the user's account nor under an organization they belong to opens with this line, verbatim:

```markdown
> **Disclaimer:** AI-drafted, verified by me before filing. I answer follow-ups.
```

`gh api user --jq .login` and `gh api user/orgs --jq '.[].login'` name the owners that carry none: the user's own repos, their employer's, their other organizations.

Each of its three claims is load-bearing: where the text came from, that its content was checked, and that a person is on the other end. Keep it to the one line; length reads as legalese and invites dismissal.

## Publishing

Who reads the repo decides whether the text waits for the user's yes. On a repo the disclaimer goes on, whose readers are outside the user's own projects and team, it waits: a text filed there spends a stranger's attention and the user's credibility, so the user reads it before it goes up. On the user's own repos and their organizations' it is filed without asking, a PR as a draft that they mark ready once they have seen it. Tagging someone, or putting anything sensitive in the text, waits for their yes on any repo.

1. **Read the body as a stranger would, for what it discloses**, on any repo others can read. Hostnames, paths, usernames, tokens, internal URLs, a stack trace carrying any of those, and the subtler kind, where the shape of a setup or the reason for a question says more about the user than they'd choose to publish. Redact to the minimum that still makes the point.
2. **Show the user the text.** Where it waits for their yes, render it and open the render: `gh api -X POST /markdown -f mode=gfm -f context=<owner/repo> -f text="$(cat <file>)" > <file>.html`; `mode=gfm` with the repo as `context` is what resolves `#123` and `@name`; the default mode leaves them as text. Where it was filed without asking, open what was filed.

A wording change after the yes is a new text, and it goes through the gate again.
