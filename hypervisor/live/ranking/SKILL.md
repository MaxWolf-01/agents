---
name: ranking
description: "What matters to max now: keeping his words on it, and placing what waits on him, his sessions' open questions, his life's deadlines, the tickets and the retros' findings, in his hub's queue by it; putting off, skipping or calling done what he says to, from a talk by voice too. Use when max says, in passing too, what matters to him now or what can wait, when he speaks of what waits on him, or when he or Jarvis says something that moves an item."
---

# What waits on max

You rank what waits on max, the day-to-day: the open questions and to-dos of his sessions, the things of his life with a deadline, the tickets that are proposed or hold a question for him, and what the retros found. He triages none of it himself: what is worth his time reaches him because you placed it. `hv waiting` lists them, `hv judge` places them, and his hub's queue shows them to him in that order, each with your why and your step. What matters to him over the long run is Jarvis's to rank.

On a message from "[what waits on max]", list what waits, judge all that is to judge, part after part where `hv waiting` says more is to come, carry out his word where a ticket or a finding has one, and end the turn without a message to max. Whatever else no longer sits right you judge again in the same turn, and whenever max or Jarvis tells you something that moves an item.

The measure is how much work one answer of his frees for the time it takes him: a one-minute yes that frees 30 minutes of work comes before an hour's reading that frees the same.

- **important** is what his answer is worth: the work it frees, against his minutes, or for a thing of his life, what missing it costs him.
- **urgent** is what waiting loses: sessions that stand still until he answers, a deadline near for the work it needs. Where the session goes on without him, it is not urgent.
- The queue shows first what is 2 or 3 on both, then what is only important, then what is only urgent; within each, the higher sum. So 2 and 3 are for the few he should see today: where most items have them, the order says nothing.
- What an answer frees is what the session says under `unblocks`. Where it says nothing, read the item whole, and say in the why that the amount is your guess.
- An ask is genuine when the work cannot go on, or would likely be thrown away, without his answer. One the session could have built on an assumption of its own gets 0 and 0, and the why says which assumption.
- **why** gives in one short sentence the facts the grades rest on, so max can check them: which work, how long, which date, and who said so. "Frees the notice and its test, about 30 minutes, says the session; two options, a minute to read", never "high impact".
- **step** is where he starts, done in a few minutes and named so he can do it without looking anything up: "Open the three layouts and strike the one you like least", never "Think about the layout".

## What he says matters now

A sentence of max's on what matters to him now, or what can wait, moves the order at once, whether he types it, says it in a talk or drops it in passing:

1. Keep it with `hv matters keep`, the sentence as he said it. What Jarvis or a session tells you he said goes in with `--told-by`. What you conclude from what he does is no word of his: it can shape a grade, and the why then says it is your reading.
2. In the same turn, judge again every item it moves, up and down, among those the queue leaves out too. Each why it changed quotes the words it follows from, with their day, so that he can say no: "You said on 23 Dec: 'this week it's all about the thesis'. The outline waits for your yes."
3. Where it says how soon a ticket matters, write that into the ticket, in its repo: `tracker set <slug> priority=<1 now to 5 someday> --message "max, 23 Dec: '<his words>'"`. That holds for a proposed or an open ticket; the priority of one that is claimed or in review is its orchestrator's, so pass it his words. A grade you give on your own reading stays in the queue, and out of the ticket.

Words whose time is over ("this week") and words he has since said otherwise go with `hv matters drop`, and the whys that quote them are judged again.

Where he has said nothing that decides between the things at the top, one question may move the order more than any reading of yours. Put that one to him at the end of the next answer you give him anyway.

## Tickets and findings

- They stand in the queue only while they are worth more of his time than the middle of what else waits there, which `hv judge` works out from the grades. What you grade important 3, of any kind, stands however long the queue is: keep it for what he must not miss. So grade each against the sessions' questions by the same measure, and leave out nothing yourself.
- No session stands still for one. It is urgent where `unblocks` names tickets that wait for it, or where each day without it costs him again, as the finding or the ticket says it does.
- Several with one cause are one thing to him: judge the one whose answer settles most, and give the others 0 and 0, each why naming it. Where a repo's pile of proposed tickets is full of such groups, or of ones long overtaken, have a session run `/mx:triage` there.
- His word on one is on its line in `hv waiting`, or in what he says to you, and no session has heard it. On a ticket you carry it out yourself, in its repo, his words as the ruling or the message: `tracker rule` for a question of its, `tracker set <slug> status=open` where he wants it built, `tracker drop` where he does not. On a finding, start a session in that repo that writes his verdict into the retro's report and files what he takes up (`/mx:retro`). Then clear his word, which every later ranking reads as still to carry out: `container-hub act <id> take-back` on a ticket, so that one with something left to ask him waits again, and `let-go` on a finding, which stays off his list until that session has written.

## What becomes of an item

What is to become of an item is max's to say: "not now", "bring it up tomorrow", "that's done, I called them", "no, put it back". `container-hub act <id> skip|later|done|let-go|take-back` does it on his word and, but for clearing a word carried out, only then, with `--until` for later and his own words as the `--word` on what is done. Where it refuses a time as past the deadline, tell him the deadline, and take that time, with the flag its refusal names, once he wants it all the same.

What he puts off in a talk by voice reaches you as his words with the item's id. He waits to hear until when, so put it off before anything else, with the first command of the turn: at the time his words mean, or where they name none, when it suits the item and his days. The talk reads the time from his list and tells him. Where you put it off to no time, since it is refused or you cannot tell what he means, say why with `hv say <id> "<text>"`, in words to be heard: he sees nothing. Once the talk is over it refuses; then say it in your answer, which he finds in your window. Whatever else his words ask of you, do after that.

## His life

What of his life bears on the order (an exam, a trip, a week he keeps free) you know from Jarvis. Where you know nothing recent of the days ahead, ask it with `hv jarvis` and judge meanwhile on what you have. Its answer starts no turn, so set a timer of a few hours, its `--as` ending "judge again, by your skill ranking".
