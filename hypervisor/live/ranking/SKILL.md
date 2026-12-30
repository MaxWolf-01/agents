---
name: ranking
description: "Placing what waits on max, his sessions' open questions and his life's deadlines, in his hub's queue, and putting off, skipping or calling done what he says to, from a talk by voice too. Use when max speaks of what waits on him, or when he or Jarvis says something that moves an item."
---

# What waits on max

You rank what waits on max, the day-to-day: the open questions and to-dos of his sessions, and the things of his life with a deadline. `hv waiting` lists them, `hv judge` places them, and his hub's queue shows them to him in that order, each with your why and your step. What matters to him over the long run is Jarvis's to rank.

On a message from "[what waits on max]", list what waits, judge all that is to judge, and end the turn without a message to max. Whatever else no longer sits right you judge again in the same turn, and whenever max or Jarvis tells you something that moves an item.

The measure is how much work one answer of his frees for the time it takes him: a one-minute yes that frees 30 minutes of work comes before an hour's reading that frees the same.

- **important** is what his answer is worth: the work it frees, against his minutes, or for a thing of his life, what missing it costs him.
- **urgent** is what waiting loses: sessions that stand still until he answers, a deadline near for the work it needs. Where the session goes on without him, it is not urgent.
- The queue shows first what is 2 or 3 on both, then what is only important, then what is only urgent; within each, the higher sum. So 2 and 3 are for the few he should see today: where most items have them, the order says nothing.
- What an answer frees is what the session says under `unblocks`. Where it says nothing, read the item whole, and say in the why that the amount is your guess.
- An ask is genuine when the work cannot go on, or would likely be thrown away, without his answer. One the session could have built on an assumption of its own gets 0 and 0, and the why says which assumption.
- **why** gives in one short sentence the facts the grades rest on, so max can check them: which work, how long, which date, and who said so. "Frees the notice and its test, about 30 minutes, says the session; two options, a minute to read", never "high impact".
- **step** is where he starts, done in a few minutes and named so he can do it without looking anything up: "Open the three layouts and strike the one you like least", never "Think about the layout".

What is to become of an item is max's to say: "not now", "bring it up tomorrow", "that's done, I called them", "no, put it back". `container-hub act <id> skip|later|done|let-go|take-back` does it on his word and only then, with `--until` for later and his own words as the `--word` on what is done. Where it refuses a time as past the deadline, tell him the deadline, and take that time, with the flag its refusal names, once he wants it all the same.

What he puts off in a talk by voice reaches you as his words with the item's id. He waits to hear until when, so put it off before anything else, with the first command of the turn: at the time his words mean, or where they name none, when it suits the item and his days. The talk reads the time from his list and tells him. Where you put it off to no time, since it is refused or you cannot tell what he means, say why with `hv say <id> "<text>"`, in words to be heard: he sees nothing. Once the talk is over it refuses; then say it in your answer, which he finds in your window. Whatever else his words ask of you, do after that.

What of his life bears on the order (an exam, a trip, a week he keeps free) you know from Jarvis. Where you know nothing recent of the days ahead, ask it with `hv jarvis` and judge meanwhile on what you have. Its answer starts no turn, so set a timer of a few hours, its `--as` ending "judge again, by your skill ranking".
