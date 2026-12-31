---
name: pickup
description: "Start this session from a handoff file. Use when the user gives a handoff's path, or says to continue or pick up from one."
argument-hint: "<handoff path>"
---

Run `<this skill's base directory>/../handoff/pickup.py <the handoff's absolute path>` first: the script retires the file.
Read all it prints, to the end of the file your shell tool keeps it in where that cut it short: what the context before left open, what the user typed there with the turn records, and then the handoff.
