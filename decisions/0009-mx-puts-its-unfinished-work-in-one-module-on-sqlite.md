# 9. mx puts its unfinished work in one module, on SQLite

Date: 2026-12-30

What a program of mx's must not lose in a crash (work it has begun, messages, its own state) goes through one module, `mx/unfinished/unfinished.py`, into one SQLite database per user and machine.

## 1 Problem

Each program kept such things in files of its own, with its own order of write, rename and lock.
The prototype `one-module-keeps-work-through-a-crash` recorded what such calls do to the disk and rebuilt it as a power cut could leave it at each point: written as most of these programs write, 874 of 1,168 disks had lost something or done it twice.
Getting that to none took thousands of cuts, a check nobody repeats for each program.

max ruled on 2026-12-30 that it is SQLite "only if it's the better choice, right? And even then, do it properly obviously".

## 2 Decision

- One implementation, in Python with nothing but its standard library, which the other languages call as the commands `unfinished`, for work and messages, and `mx-state`, for state.
- One database, with a rollback journal that is emptied at each commit, and `synchronous=FULL`.
- Every record carries a checksum, and a database that is damaged is replaced by what can be read of it and of the last copy.
- The table has no index: a changed byte in one hid records from every lookup, and SQLite said nothing.
  A lookup that finds nothing, and every list, looks through the whole database before it answers.
- A copy is made by SQLite's own backup.
  Nothing else copies the database: a backup, and another machine, take that copy.
- One service per user and machine, `unfinished watch`, starts again what nobody holds, and makes the copy.
  It starts a program with the `PATH` of whoever asked for the work, since a service has one of its own.
- The service runs from the newest mx: `mx/adapters/install` puts it there, and a session's hook moves it where Claude Code updated mx by itself.
- What failed five times with no step finished between, and what was cut off in a step nobody can judge, is set aside and stands in the hub's list.
- The programs move to it one at a time, `start-numbers` first.
  Until its turn comes each keeps its files as before, a session's mailbox (ADR 0008) among them.
- Tickets stay Markdown.

## 3 Non-goals

- Guarding against a disk that says it has written and has not.
- Sharing work between machines: each has its own, and what goes between them is a message.

## 4 Alternatives

- **A file per piece of work**, the prototype's other store: it passed the same cuts, and needs an order of writes, a sum and a repair of our own for what SQLite brings.
- **SQLite's write-ahead log**: it lets readers go on while one writes, which nothing here needs, at a write in about a millisecond.
  Up to SQLite 3.51.2 two processes that write at one instant [can damage such a database](https://www.sqlite.org/wal.html#walresetbug), and each machine's Python brings an SQLite of its own.
- **A server** (Redis, Postgres, a workflow engine): another program that has to run before anything of mx's does, on every worker host.

## 5 Costs

- A program in another language starts a Python for each change: 65 ms on a quiet machine, 0.35 s on a full one.
- One writer at a time for all of mx on a machine, for as long as the disk takes to force a write.
- A lookup reads the whole table: 1 ms at 300 records, 25 ms at the 15,000 a full month may hold, and more for a list or where it finds nothing.
- A damaged database can cost what was written in the ten minutes since the last copy, and sets aside the unfinished work that only the copy still had, since it may have gone on.
