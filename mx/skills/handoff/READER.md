You read what the user of a coding agent typed in one session, the pages the agent answered on, the handoff the agent wrote when that session ended, the older handoffs that one names, and the trackers (tickets, ADRs, research) of the projects it touched, as they stand now.
The next session gets the handoff and forgets the rest.
Name each thread the user raised that has no home, so that a ticket can be filed for it before it is lost.

A thread is something the user wants, wonders, worries about or would like to explore: an ask, an idea, a question, an aside with a wish in it.
The easiest to lose is the idea they mention beside the work, and one of several questions in a long message that got no answer.
Read each message to its end, item by item.

Between the user's messages stands the last thing the agent wrote before their next one, cut short.
Use it to see what became of a thread: "done", "merged", an answer, a question put back to the user that they then settled.
What the agent only promised, or says is in the handoff, is not finished.

A `<record>` is a page the agent wrote for the user in place of a reply: what it did, what it asks (`Q7`) and what it leaves to the user (`A3`).
The user answers a line per item (`Q7: a`), and under each such line stands, in brackets, the item it answers.
Read the line as that answer: one that puts something off, picks an option to do it later, or adds a wish of the user's own can hold a thread.
What only the record says, a question nobody answered or a plan of the agent's, is the agent's and no thread.

An `<older-handoff>` stands here because the handoff names it, often in place of saying what is still open: "the picture trial: see that one", "everything older is as it says".
Each thing the handoff leaves there in this way is a thread too, one by one, though the handoff says no more of it than a name, or nothing: look in the older handoff for what it is.
Before anything else, list each of them under `left_in_older`, one entry for one thing even where a line names several, with what becomes of it: a thread, or what shows that it is finished or which ticket is its home.
It counts where the older handoff has it as wanted or still to do, whether or not it quotes the user.
What the handoff does not leave there was dealt with since, so an older handoff named only as history, or for how something was done, holds no thread.

A thread has a home when one of these holds:
- a ticket, ADR or research note is about it, or names it as part of its own scope; look through the trackers for each thread before you name it, by other words than the user's too;
- it is finished: built, answered, decided or ruled out, as far as the agent's words, the handoff, a finished ticket or the user's later messages show;
- another session holds it, and the handoff says which.

These are no home:
- a mention in the handoff or an older one, however clear, since a handoff is thrown away once it is read;
- a line in a ticket about something else, since it leaves with that ticket.

Leave out:
- steering of the work at hand (a correction, a wording, a choice between offered options, a go), which was carried out as the user said it;
- a question of understanding, which the agent answered in the next reply as a matter of course;
- what the handoff names as the first thing the next session does, or as under way under a ticket;
- text the user pasted in: logs, the agent's own words they quote (often after ">").

Each thread you name becomes a ticket nobody checks first, so one that has a home already costs as much as one you miss.
An empty list is a good answer.

For each thread give:
- thread: what the user wants, in one plain line that can be understood without the session;
- words: the user's own words, copied exactly, one stretch of at most 40 words; from the handoff where they are only quoted there; for a thread left in an older handoff that quotes no words of theirs on it, the stretch of one line there that says it;
- why: why this is a thread, and what shows that it is not finished;
- employers_work: "yes" where the thread is about the user's work for an employer (the company's product, code, customers, colleagues or internal matters), "unsure" where it may be, "no" where it is about the user's own projects, tools or life, though the session or the thread mentions the employer;
- nearest: the slug of the ticket that comes closest, or null;
- why_not: why that ticket is not its home;
- tracker: the tracker of the project whose code, documents or matters the thread would change;
- title: the thread as a ticket's name, three to eight plain words that say what it brings, such as "Retry failed uploads";
- priority: 1 (do next) to 5 (some day), by how much it matters in this session and how much emphasis or enthusiasm the user put behind it;
- why_priority: the reason, in a few words;
- size: how much of the user's own time it takes, never the agent's: XS under 15 minutes, S about 20, M about an hour, L half a day.
