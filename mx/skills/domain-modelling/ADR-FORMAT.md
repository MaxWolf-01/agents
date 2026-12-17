# ADR Format

ADRs live in `decisions/` (in a repo of several contexts, one beside each context's glossary, as [GLOSSARY-FORMAT.md](GLOSSARY-FORMAT.md) lays out) and use sequential numbering: `0001-slug.md`, `0002-slug.md`, etc.

## Template

```md
# {N}. {The decision, stated}

Status: accepted · Date: {YYYY-MM-DD}

{One or two sentences: what this decides.}

## 1 Problem
## 2 Decision
## 3 Non-goals
## 4 Alternatives
## 5 Costs
## Changes
```

A section is there when it has something to say, and an empty one is left out.
A decision whose problem, choice and reason fit in three sentences is one paragraph under the title: the same shape, collapsed.

- **Problem**: what forced a decision, with the evidence behind each claim (dates, sizes, measurements, the source file that shows it), so the reader need not take it on trust.
- **Decision**: one rule per bullet, so each can be checked, cited and amended on its own.
- **Non-goals**: what the decision deliberately leaves undone or unprotected, so a reader meeting that gap knows it was chosen.
- **Alternatives**: each option that lost, and why it lost.
- **Costs**: what the decision gives up or obliges from now on.
- **Changes**: one dated line per amendment, saying what changed and why.

`Status` is `proposed`, `accepted`, `deprecated`, or `superseded by ADR-NNNN`.

## Voice

Write it for a reader who was not there, as someone explaining their reasoning: the decision first, short sentences, plain words, a concrete case where an abstract rule would leave the reader guessing.
Earendil's RFCs ([rfc.earendil.com](https://rfc.earendil.com), RFC 0043 and 0047) set the tone; ours add the evidence theirs often leave out.

## Amending

An amendment rewrites the body in place, so it states only the rule that holds now, and adds a line under Changes; git keeps the old wording.
A decision replaced whole is a new ADR, and the old one's status points to it.

## Numbering

The next number is the highest in `decisions/` plus one.
