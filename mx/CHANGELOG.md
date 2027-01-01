## 1.11.0

- feat(sessions): new sessions start on pc unless told otherwise
  `sessions start` and the hub's form start a session on the first machine of the list that runs max's sessions, which is pc; `--here` keeps it where it is typed. The checkout there is brought up to date first, by fast-forward only. Where pc is off or lacks the repo, nothing starts: it says why, and the form offers the laptop.
- feat(sessions): sessions message each other by mx alone, and a message wakes nobody unless asked to
  A message from another session now waits as a line with its sender, recipients and subject, on Claude Code and Antigravity as on pi, and the session opens it when it chooses. Before, each message started a turn at once in the session it reached, and most went by Claude Code's own `SendMessage`, which reaches no other base harness and crosses machines through Anthropic. `sessions tell --to a --to b` reaches all or none; a body over 8,000 characters goes along as a file with `--attach`; `--wake` starts a turn and says whether the session woke. Every message opens with a line saying that the user did not type it and that it permits nothing. `SendMessage` to another session is refused with the command to use instead; to a session's own subagents it works as before. `base-harness/AGENTS.md` says so in three lines.
- The crash tests of unfinished work keep to the processes a run may start
  The six cases that cut mx's store of unfinished work at every write start no more processes than MOST_JOBS allows, and run one after the other. Before, two of them side by side started about 20 and used up pc's memory, which failed two releases.
- test(handoff): a pickup says how long it is before it says which machine is silent
  The order came with the user's own words at a pickup (706ef6a91), whose slow checks had not run on the merge; mx's release check found it. Run three times alone on pc, with the two other checks that failed in the same release: all green.
- feat(session-page): what he looks at in a rail stays at its height, whatever loads, opens or closes around it
  On a session page, whatever is being read in either side column stays at the same height when the page reloads with new content, when a column is hidden and shown, or when something opens or closes around it. A question marked as seen or pinned no longer jumps to another group at once: it stays put until the next load, and a line says where it will go. The head of a long open answer stays in sight while its text is scrolled, so it can be closed from anywhere in it.
- feat(session-page): each thing on the session page has its place, and a pin holds over a handoff
  What waits on max, what he asked and his own answers stand in the question rail; the agent's steps, the threads a handoff found and what there is to look at in the right rail; a landing is a mark in the scroll bar, told apart by shape. On a phone and in a narrow pane a turn's words take the whole width, an opened answer takes the whole rail, and a tap on a mark says what it is. A question he opened and did not mark seen stays pinned in every later context; one he never opened goes into the fold, which counts them.
- feat(ask-card): the card says where its buttons lead, opens the session in the hub, and starts a job that waits for max
  A job run with `--ask-first` holds its command until max clicks Start on the card or presses Enter in its terminal, so a sudo's touch no longer times out while he is away; the card comes back at each later touch or password. The hub's `/.health` names every address a browser may have its tab at, by which "in the hub" finds the open tab. The standing instructions, the session page's rules and the walkthrough skill name the flag. The card itself, the links that follow the running browser and `deploy --build` land in the dotfiles.
- feat(leader): one command gives another machine the lead, and a dead leader costs two minutes at most
  `leader laptop` makes the laptop the machine that keeps the queue's order and runs the hypervisor and the drain, and hub.mwolf.dev opens its hub; `leader pc` gives it back. Before, the queue's order was tied to pc, and moving it took a change of every machine's config. Where the leader answers, it lets go first and nothing is lost; where it is dead, the new one goes on from its last copy, once max has said that it is off. Each move has a number that only rises, so an old leader that comes back stops once it hears of a higher one. What it led meanwhile is moved aside, never joined, and deletes itself after 30 days.
- feat(drain): the reviews take in max's private repos, skilltree first
  The drain's code reviews now list and read every repo under his account that is no fork, not archived and pushed to in the last 180 days, by gh's login. Left out by name: secrets, the knowledge base, Jarvis's vault, agent-repos, and all that starts with helferline or funke-. A file that holds a key, a token or a password is not sent; its result names the kind and the line. Private code goes out only while Antigravity's "Enable Telemetry" reads as off, which the drain reads off an agy of its own; otherwise it waits and `drain status` says why. base-harness/PERMISSIONS.md says that Gemini may read what Claude may, but for what is left out here, on his word of 2026-12-31. Not seen yet on a signed-in account: the first run on pc shows it.
- fix: what the drain's code reviews found in diffview, dispatch, the tracker, the hub and the drain
  Of the first 48 findings, each tried against the code, 42 were real and 28 are mended here and in the dotfiles. A review page keeps its place over a reload, holds one editor at a time and saves drafts over 64 KiB. A host whose probe failed no longer reads as one with no worker, so a finished ticket's run is not retired from under it. `tracker set x needs-user`, with no `=`, no longer drops the field. A drain limit ends with its week whatever else was set since. A hub tab that opens during a read hears of what it found. The other 14: 5 are tickets, 9 are not worth a change; the verdicts stand beside the ticket, so none is judged twice.
- fix(handoff): the user's own threads are filed from a session on the employer's account too
  The reader of threads asks where a session worked, not which account paid for it. Its first project or employer's directory decides, a worktree by the checkout it is of; the account decides only where that directory is gone or not known. From any other session each thread is judged by itself, by the checks that were there. In 20 readings of made-up employer's threads by the real model all were held back; of 24 of the user's own, 23 would be filed.
- feat(handoff): a fresh context reads the user's own words from the one before
  pickup.py prints, before the handoff, every message the user typed in the context that wrote it and every turn record, in the order they came; of contexts further back it prints the user's newest messages up to 20,000 characters, and names the files of the rest. A /clear without a handoff brings them too. The handoff leaves out what those say: the skill has its author print the same text with --preview first. What a job, another session or idle-caches typed is not taken for the user's, here and in the reader of threads. On a machine that does not hold the old transcript the words are missing, which the pickup says.
- A question is replied to with a quote
- The keys on Ctrl wait until they are wanted
- A long pause is met with a hand-off
- test(dispatch): no check puts a worker in the machine's own queue
  The checks of a placed spawn get a stand-in `queue` that keeps no order. Before, on a machine with a real one, they put a worker into it, which then started.

## 1.10.0

- feat(hub): the list of what waits opens with Super+W in the tab too, and Ctrl+Alt+Space is left to Vibe Typer
  The tab answers Super+W itself where the desktop does not take it first. Beside it, the push checks of dispatch turn git's background maintenance off on their fake remote too, where git 2.56 was found still running.
- feat(session-page): a wide window's free width goes to the questions, and a turn takes the height of its text
  The turns stop at about half the page and the questions take what is left. A turn's margin holds its time and how full the context was; the rest opens as a card on hover, on a press or with `m`: the tokens by kind with their shares drawn, the context against its limit, and the size of what the user typed. "chat" is gone, a turn's number stands beside its title, and the copy buttons are icons. The status record keeps the context's limit for it.
- feat: Claude runs on the Antigravity plan too, by a model's name and as pick-model's last resort
  `agy/claude-opus-5-5` starts Claude on Antigravity's plan in `dispatch ctl spawn`, `spawn`, `model-runs` and `sessions start`, and `spawn` runs on Antigravity at all. `pick-model` answers it once every model a row lists is full, and says that it is Opus 5.5 and not 5.6. The drain's reviews, posts and papers may use that week after Gemini's.
- feat(hub): the list of what waits is opened by the tab's address, and says how it was closed
  An open hub tab sent to #waiting shows the list over the view it is at, and #waiting-toggle puts it away again. How such a list was closed goes to POST /api/queue/away, which tells /events/pages, so that a key of the desktop (dotfiles, desktop/hub-key) can take max back to where he was.
- A rating can be any of up to nine tags
  `ratings` gets a tags scale, one key a tag, which the picture filter's check set is labelled on.
- A hand-off that is due is asked for as soon as possible, not now
  The notice a session gets at 600k tokens says "as soon as possible" where it said "now" (max, 2026-12-31).
- A release redraws the pages of idle sessions
- The session page opens and closes detail with o and O

## 1.9.0

- A session goes on in a fresh context by itself, when it judges that right, on the same page and under the same name
  A session is told at its start that it may hand off at any time, is asked to judge it at 400k and 500k tokens, and at 600k the hand-off is due. Its handoff says with `goes-on: here` that the session goes on from it; once the turn has ended the hub then types /clear and has the fresh context pick it up, in the same pane, with the page's address, the turns and the numbers of questions running on. An earlier context's turns are added below on demand, with a small stop where it ended. By hand all stays: write, update, hand off and take back in the hub's box, and /clear.
- A run of some test files is not refused for what the whole suite needs
  `room` compared the suite's 8G with what the machine gives one run before it looked at the files named, so `make test-full-path TESTS=<one file>` was refused on pc at once. With files named, the number counts for at most what the machine can give; the first run of files nobody measured waits for that much, later ones for what they held.
- A tracker with a broken ticket shows all its others, and names the broken one
  max's list, the board and `tracker data` give every ticket that reads, and name each that does not with its file, line and reason. What hangs on a broken ticket, under it or waiting on it, is shown as hanging on something unread, never as free. Commands that write, the commit hook, `tracker frontier`, dispatch and the landscape refuse as before.
- The hub answers at once, however busy the machine and whatever another one does
  A request of the hub tab waited for the read of all sessions under way, and one for another machine's sessions for that machine: 19 s for the list with every core busy. The hub now answers both from its last read, says from when it is, and tells the tab once a newer one is there. The tab keeps your own click over an older answer until a newer one has it, shows a session just started, resumed or linked as starting until it is read, and says from when a machine's state is once that is over 5 s old. It draws once a round of the hub and only what changed: before, each event built the layout of all sessions anew, and each change of one row the whole list.
- A start in doubt holds numbers on its own target alone

## 1.8.0

- On the board, `o` opens one more level of detail and `O` closes one
  The levels are the row's group, its parent's row, the row and its comments; with no row in hand, the same for everything on show. `x`, `X`, `z`, Enter on a row and Escape folding it are gone, `g` alone goes to the top, and the keys and their card come from keys.js as on the other pages.
- `o` opens one more level of detail and `O` closes one, on every page with a key list; in the hub `d` marks an item done
  keys.js, which every page of the house takes its keys from, holds the pair, and a check refuses a page that uses these letters for anything else. diffview, the landscape, the retro's report, the talk page and the hub's list have it; `z`, `F` and "fold every file" are gone from diffview. max, 2026-12-27: "o for open and O for close"; 2026-12-30: yes to its going live (Q24).
- The module that keeps work is real
- A thread that a hand-off only points to in an older one gets its ticket
  When a hand-off is picked up, the reader that files max's threads without a home also reads each older hand-off that one names, a retired one from git as it last stood, one step back. READER.md, the text that tells it what to look for, says so. On three real hand-offs of December it found the picture trial, which six hand-offs had only pointed to, in 12 of 12 readings, for about 5 cents each.
- A middle click on the rail always opens its tab
- The job mail test passes as any user
- The hub tab in Firefox updates unseen
- The order of max's list outlives a restart of the hub and a tracker that cannot be read
  A hub that has just started had no answer from any tracker, listed their tickets and findings as none, and the hypervisor took them for gone and dropped its judgments of all of them: 338 on 2026-12-30. The hub now goes on from what the hub before it last listed until each tracker has answered or failed. A tracker that fails keeps its items, under a line that says since when. `tracked` in GET /api/hub says which trackers were read, and of what failed whose items it covers. The hypervisor drops a ticket's or finding's judgment only where its tracker was read and lacks it, and none on the word of an older hub, which does not say.

## 1.7.0

- Two tests that were red on a loaded machine wait for what they depend on
  The middle press on the rail waits until the click before it has moved the keyboard, since the tab ends a held press on blur. The check of a deadline kept where the check runs has 5 s in place of 1, since mq gives a whole run four times that, its start and its report included. Each passed five times of five through run-checks; both were read by a second reader, who holds them.
- What diffview's page decides is tested by calls
  The script behind a diffview page, 3,000 lines inside `diffview.html`, is TypeScript modules in `mx/diffview/page/`, which take values and return values; `main.ts` alone touches the document. 165 tests call them in 0.3 s, and `page.test` keeps for the browser what only a browser shows: 23 scenarios in place of 31, about half the processor time. A page is one file as before and opens from disk. Rendering one from a checkout needs bun, which translates the script; a release carries it translated, as the hub tab's, and needs none. With neither, diffview says so and writes no page. The page looks and behaves as before: compared by picture on three real diffs, dark, light and phone width.
- A check runs on the machine that has what it needs and has room first
  `run-checks <command>` runs a command on a commit, in a fresh clone on the best machine at that moment, in the dev shell of the commit's flake.nix, and exits with its status. A check that waits for room starts on whichever machine has it first; one whose machine goes silent starts again elsewhere after about three minutes, and the first result counts. A test says what it needs by a mark (`needs`), and those the first machine lacks something for run next on one that has it. `mq` sends every check through it, a landing's and a release's; a repo without a dev shell is checked where its merge is made, and while a check waits for room or a machine mq's clock stands. The laptop takes a check of an agent's only while it is open or no other machine answers, and then the tests that nothing else can run; what max types himself is not refused. Dispatch and the retro send a repo to a host through the same part, and `CHECK_NEEDS` is gone.
- fix(adapters): the transcript reader works on Python before 3.14
  `operation_transcript.py` named `Iterable` in an annotation without importing it. Python 3.14 never reads that annotation; an older Python stops there, and `session-message address` failed with a NameError, so no end of a job reached its session.
- Shared files survive an older version
- Session page hears a turn start from the hub
- A failed life source keeps its last items
  max's list of what waits keeps his follow-ups and appointments while lifelog, his personal data store, cannot read their source, and a line over the list says which source and since when. The hypervisor keeps its judgments of them, beside an older hub too. What is gone from a source that was read leaves the list as before. Several items gone at once from a source without a single row, past and done ones included, count as lost data and stay. A hub that starts after an update keeps the life items of its last read, and says "not asked yet" where it has none.
- A hand-off is asked for while a session works
  The hub's box for a session shows the hand-off and its buttons while the session is at work too; before, they vanished as a turn began. "write" and "update" are typed at once, where the session queues what is typed, and the box says that it waits its turn. "hand off" is kept, can be taken back, and runs once the turn has ended and the hand-off is committed and newer than the last prompt. Right before it types /clear the hub looks once more: a draft in the input box, a new turn or a take-back stops it. If it stops after the /clear, the new session's box says so, with the hand-off's path.
- A jump to a session and the first click in a new tab take a moment, not seconds
  A hub tab drew its whole layout anew after it had read the details of each running session of another machine, 2 to 3 s a time with 60 of them, and rebuilt the whole rail at every visit. A jump (ctrl+alt+g), a click or a prompt made meanwhile waited for it, while the hub itself had answered in 0.1 s. The other machine's sessions are now drawn together once they are read, the one you are in at once, and a list of the rail is rebuilt only where it changed. The hub also reads the running sessions once for a jump, where it read them twice. In the trouble test on pc, 900 sessions and four tabs, the worst of three on a calm machine: a jump 0.1 s where it took 1.5 s, the first click in a tab 0.3 s where it took 7.2 s. The trouble test times a jump without its own calls to tmux.
- Retros run only as a job of the drain
  A retro, the review of how agents have worked on a project, is started by the drain alone, once its whole cost fits into what the drain may spend of max's own Claude week; the nightly timers are gone. The drain on pc asks the laptop once an hour which retros are due, and runs them there, where the sessions and checkouts are. `drain status` lists each one that is due and what holds it. With a rate of 0, as now, none runs. A job whose next item does not fit under the cap is passed over, and the next one goes on.
- Pages update without a flash
- A large heavy run gets its turn on a busy machine
  On a machine where heavy runs wait for memory, one that finds no room lets later, smaller ones past for ten minutes only. From then on what comes free is kept for it, as long as the runs under way can be expected to end; where it could never fit beside what stays, the others go on past it, and `room list` says which of the two it is and since when.
- An ask shows on a card in the top bar where the ask-card extension runs
  `notify` keeps each ask as a file of fields (the job, the host, the command, the agent's session, a key icon for a touch, a text to sign) and asks the ask-card GNOME extension of dotfiles over D-Bus whether it shows it; where nobody answers, the desktop notification comes up as before. `notify yes` is what the card's yes button runs for a `touch-receipt` request: it hands back the checksum of the text the card showed, so that a yes counts only for that text. `job` passes what it knows of an ask, and names the session once it is known.

## 1.6.0

- The hypervisor takes on its changed code by itself, and leaves alone what a newer one wrote
  The hypervisor, a long-running AI assistant session in a terminal window, now restarts itself in the same window when its own code changes on disk. It first test-starts the new code. If that fails, it shows a warning and keeps running the old version. Otherwise it waits until no turn, shell command or exploration run is under way and the input box is empty, so a restart does not cut off work or lose a draft. Separately, saved priority judgments now survive when the running version does not recognise an item's type or a host does not list that type.
- The hub's modules are named after what they hold, in two folders
  Fourteen of the hub's modules have new names, nine of them in the folders `session/` and `user_queue/`; `mx/hub/moves.py`, say, is `mx/hub/session/transfer.py`. The modules differ only in their imports, and the hub does nothing differently.
- The session page keeps what max asked, and sorts what it links
  The web page that shows a user's session with a coding agent now lists every question they asked in order to understand something, with the answer and a link to its turn. After each turn, a background model call finds these. Questions stay pinned until marked seen, and can be asked again. A handoff clears the list: what was answered before it stands in one closed fold, unless it is pinned from there, and a question still open stays in the list. The timeline column is gone: a scroll bar marks each turn and where questions were asked, and a column groups links by type.
- A test run of a few files asks for the memory those files need
  Test runs here wait until the machine has enough free memory, based on what earlier runs used. Runs limited to some test files used to share one history whichever files they named, so a large run could inflate the next small one's request. Each set of files now has its own history, and a new set gets an estimate from related runs. Runs cut short by a signal no longer count unless they exceeded their estimate. The full-path tests now ask for 8 GB until measured, up from 4.
- A queue takes what a newer one sends, and a keeper that fails is told from a silent one
  Several machines share one queue of workers waiting to start, and a central machine, pc, keeps the order. If pc answers with an error, the other machines now keep their own workers waiting and show the error. Before, they treated an error as silence and after three minutes started workers out of order, as a laptop did when pc's older version rejected a field it sent. Machines now ignore and log fields they don't recognise, so different versions can work together. The cost is that while pc's queue is broken but answering, other machines' workers wait until someone repairs it or starts them by hand.

## 1.5.0

- A question holds only what decides it, and marks the asker's pick
  When a coding agent puts a multiple-choice question to its user, it now marks the option it would take and gives a one-line reason, or says why it has no pick. Such marks were previously banned, which left the user to work out the tradeoffs. Questions must also say whether the choice matters. An automated reviewer, run on a random share of design questions, now sees the user's messages and can suggest dropping options or changing the pick. A new page check fails comparison pages that don't fit on one screen.
- A worker spawned before there were trials can be resumed
  A resume copies the file with its ticket's side of a trial, which only a spawn since b0f1f6a1 writes; it is made empty where there is none. Without it every resume of an older worker failed at the copy, for twenty minutes on the machines that dispatch from a checkout.
- What matters most reaches max by itself, in a list he gets through in a sitting
  The list of things waiting on the user now also includes proposed tickets, tickets with unanswered questions, and unaddressed findings of the retros, which review the agents' work. These appear only once the ranking agent judges them worth more than the middle of what else waits. The list holds about 12 ranked items plus anything graded most important, and the rest sits in a fold with reasons. A new command, `hv matters`, stores the user's own dated statements of what matters now, and the agent ranks by them. The agent also carries out the user's word on a ticket or finding.
- Any part of mx can be tried by a coin, and `trials` shows how each trial goes and ends it
  A trial is a file, mx/trials/<name>.toml: its question, what the coin falls on (a design question, a page or a build), the default, the options with their shares, the outcome that decides, its rule and its end date. `trials` lists every one with its sides, their outcomes, how large a difference it can still show, and a warning where an option is sent back clearly more; `trials end <name> --reason "…"` ends one on every machine. A build's trial changes the model, the effort or one skill's text a worker gets; the side is settled at the spawn, stays through every resume and is joined to how the build ended. The critic's trial and the page reader's run on it, each thing keeping its side; `critic-report` is gone. `trials` and `shown` keep what they read (~/.cache/mx/kept.sqlite) and answer in seconds; a model reads max's words on pages only where `--read` asks for it.
- A job waits for the user only from an ask to his answer
  A job's purple mark on the hub and its desktop notification are up only while its command asks: from the moment it wants the terminal or a security key until Enter, the touch, or the end of what asked. Before, a `job run --tty` counted as waiting for its whole life, so a deploy that compiled for minutes looked like one that needed him. Every command now starts in the background of its pane, so the kernel stops it as it asks; one process beside the runner raises and clears the mark. `job touch` is how the YubiKey agent's askpass says that a touch, or the password after it, is waited for. The notification names the job's tmux session, the host and the command. In a job's meta and in `running --json`, `waits` and `asks` stand for `tty`; meta keeps a fixed `tty=0` for machines on mx 1.4.0 or older. A hub that runs the old code has to be restarted.
- The queue sends a worker only to a machine that can run it
  Background agent workers now start only on machines that can run the command-line agent they use (Claude Code or agy) and are signed in to it. Before, the scheduler ignored this when choosing a machine. A request that no machine could satisfy, including one for an unknown account or an unsupported permission mode, is now refused immediately with the reason. Workers already queued keep waiting if a login is lost, and the machine listing shows why each agent cannot run there.
- A release's hour stands still while its checks wait for room
  In the merge queue tool, which tests each change before landing it on a branch, time that a build, setup or check spends waiting for free capacity on the machine no longer counts towards its deadline. A new option, `--room-wait`, limits that waiting separately, to two hours per command by default. A request that exceeds it is refused rather than reported as a failed check, since nothing in it is known to have failed. The tool also prints when such a wait begins and ends.
- Each session has an address in the hub
  In the hub, a browser page listing coding-agent sessions across your machines, each session now keeps its own web address while you are in it. Before, the address returned to the hub's root. You can now copy a link to a session, use back and forward between sessions, and reload a tab without landing in a session last opened in another tab. Rows in the sidebar are real links, so a middle-click or ctrl-click opens a session in a new tab. Addresses also open ended sessions missing from the sidebar. If a session cannot be found, the hub shows its homepage and says why.

## 1.4.0

- The two-machine checks of job no longer wait out a change bun does not tell of
  The wait in `mx/job/machines.full.ts` looks again twice a second besides at each change, since bun 1.4.5's `fs.watch` drops a file's second change close behind the first, which node does not. The check of a lost line failed once by it in the runs of 1.4.0, 100 s late. A fix to a test alone, reviewed by session rr7k, whose point on the listeners is in it; the file passed three times on pc.
- Automatic "ok" turns fold into one row, and an icon says who sent a message
  Chat turns that nobody typed for and that only say "ok" or the like stand as one closed row: how many, what they replied, what started them, a failure first. A click, Enter or a link opens it to each message and reply. Who sent a message is an icon with its word on hover: you, a job, a background task, a subagent, another session; a job or a session keeps its name beside it, and a job's message no longer stands under "you". An Antigravity session's page shows the message that started a turn, and its log what each slow command and subagent came to.
- On a phone a question can be opened, answered and left by touch
  On a phone the session page opens on the newest turn, with Turns, Tasks and Timeline as three names in a row, one tap apart, in place of an icon nobody found. A question fills the screen under a row that stays in sight, with the items before and after it and a close button, and the words at its foot are buttons. What was picked stands above those buttons, and after a send the tasks show what went. A chat turn's line in the timeline shows no stray markdown, and the tool-call log can be closed by touch. At desk width the page is as before, but for that line, and the card's words can be clicked there too.
- Two commits at once in an agent repo both land
  A `tracker` write that meets another git in the agent repo waits up to ten seconds for its lock and lands, where it was refused with the ticket file written and not committed. It asks again too where another commit landed while its own hooks ran, and says so where another session's commit took the file in first. A lock that stays is named, with the file to remove and the command that commits what was written. `tracker retire` and `drop` do the same.
- The laptop takes agents' work while max has opened it
  The queue starts a worker on the laptop, and an agent's heavy run starts there, only while max has opened it until a time, or while no other machine answers. `hosts open zephylux --until 22:00` opens it, as does "I'm home till ten, use the laptop" said to the hypervisor; `hosts close`, that time or battery closes it. Open, it takes one worker and one heavy run at a time, in the slice of 8 GB and 5 threads. Whether it is open stands on the laptop alone: `room may` says it to the shell's guard, the drain, `mq` and scripts, and `queue` shows it on every machine. Before, the queue took the laptop once every other machine was full.
- A hub that starts with nothing kept answers in 6 s, not 21 s
  A hub with nothing kept from the one before, as after a change of what it keeps, reads every session before its first answer. To find which session goes on from which, it looked through all sessions' directories once for each session, 882,360 looks for 860 sessions. It now looks through them once and keeps that right by the disk's notices. The names of running sessions and of tickets are read once a read too, and the questions of an ended session, which nothing shows, are not rendered. Measured alternating, five rounds at 860 sessions: 21.2 s before, 5.6 s now (median); a read with everything kept takes 1.65 s where it took 1.50 s.
- The hub's page is TypeScript modules that tests call
  The script of the hub's page moves from one block of some 6,400 lines in container-hub.html into TypeScript modules under mx/hub/page/. What the page decides (what is listed and in which order, what a key does, what a row says, what is sent) is tested by calls, 357 of bun's tests in about a second, and a check stays in a browser only for what a browser alone can show: 22 scenarios where there were 127. The hub has bun translate the sources at its start and whenever one changes; a release carries the translated script, so an installed mx needs no bun. If a translation fails, the hub says so in its log and goes on with the last script that worked, or the release's. The page looks and behaves as before, with everything master's page had.
- A project's retro starts at most once in three days
  A due retro waits until three days after the project's last start, and its log line names the moment the hold ends. Before, a project could start one a day and three in seven days. What makes one due is as it was: a number of merges, or 14 days with any commit. Resuming a run is no new start, and a run started by hand is never held.
- Every other skill and the standing instructions, shorter
  The text of the skills, base-harness/, claude/CLAUDE.md and the output style is 7% shorter; what every session loads of base-harness/AGENTS.md is 6% shorter. Repeats, reasons and copies of a command's --help are gone; every rule stays, as far as six readers could tell, who named 24 lost lines that are back. The retro's skill names its scripts and leaves what each does, the order of its stages included, to their docstrings.
- Agents read every page with yoink read
  Both instruction lines (base-harness/AGENTS.md, mx/skills/dispatch/worker-prompt.md) now name `yoink read <url>` instead of `curl defuddle.md/<url>`, keeping the shorter skills' clause on raw curl and webfetch. yoink is installed for every worker user on pc and xmg19 since their deploys on 2026-12-29, and falls back to defuddle.md by itself. max's yes: session r6y9 Q1 a, item 3.

## 1.3.0

- A job's end reaches its agent on any machine, and is kept until it has it
  A job's end is a message in its session's mailbox, a directory on the disk, and stays there until the session's transcript holds it. So it survives a closed session, a `/clear`, a handoff, a reboot and a killed tmux server, on Claude Code, Antigravity and pi, and the process that waited beside each job to deliver it is gone. An idle session is woken at once, one at work hears at its next step, and after a restart no session starts by itself: its mail is there with the next prompt. `job run` and `call` take `--on <machine>`, and `log`, `wait`, `stop`, `probe`, `rm` and `running` find a job by its name on whichever machine runs it. An end goes straight from the job's machine to the session's, over an ssh line that a small process holds only while something is owed, so a session can move while its jobs run (ADR 0008). `job mail` lists what waits, holds and resumes deliveries, and sends an end once more. `sessions tell` and `sessions inbox` use the same mailbox, so a message also reaches a session on another machine or one that has ended.
- One damaged entry of what the hub kept costs one entry
  A hub that starts takes up what the last one had read. Where one session's entry in it lacked a field or was cut off, all of it was thrown away and every session read again, 23 s with the hub empty at 900 sessions. Now each entry is checked by itself. One that cannot be used is named in the log and read anew before the first answer, and the rest is used as it is, so no session is missing from that answer: a tab lets go of the drafts it keeps for a session that is missing.
- A release passes its own checks
  The checks a release runs no longer fail now and then: they wait for the event they are about, with two minutes for a busy machine, and fetch their browsers and build their scripts' environments before any clock runs. A check of a real Gemini call skips only where the plan is used up. A release that is refused prints what failed and names the one file that holds everything the checks said. What the runs found in the product is mended there: the hub's page keeps the keyboard where you moved it after bringing a page back, keeps a press of Space on the rail and an act on the queue through a read of the hub, and keeps the pages of a hidden account; `job stop` tells a stopped command's own exit; a pickup commits before the reader of threads can, so that no thread goes unfiled.
- Killed sessions are listed and can be resumed
- Mq checks under coverage fail by chance
- The Blood command-line library leaves its prototype
- The hypervisor is a session of mx's, and works by mx's commands
  The hypervisor, the agent that coordinates max's coding sessions, loses 17 of its 21 tools and works through the shell; bash, read and the memory's zoom and date stay. Its prompt is 46 % shorter. What it did by tools of its own, any session can now do by a command: `sessions start` opens a session in a tmux window on the model pick-model gives, `sessions tell` leaves a message or, with --wake, starts a turn on it, and `sessions inbox` opens what waits. A wake also starts a hypervisor that has stopped. The hub shows which session started another. `spawn --account` runs a task on a given account.

## 1.2.16

- The check of what a cleanup leaves counts jobs alone
  `job` keeps its lock files in `.starting` beside the jobs since af40a1ac, and the check took that folder for a job left behind, so it failed in every whole run since. A fix to one line of a test; no product code changes. Checked on xmg19: the check itself passes.
- Every later stage of the retro reads the whole month of the user's messages
  A retro now sorts the past month of the user's messages near the start of a run, right after its fresh reading of the period, where it did so after most stages had finished. The file it hands on holds every reading by week, with example messages and how often two readings by models agreed, where it held two lists of groups. The stages that pick, trace or weigh read it: follow-up, go-deep, the lens pass, prompting and synthesis. Follow-up also writes `again.md`, which holds each thing the user had to say again against the rules already written, and says whether the rule does not hold, is not read where the agent acts, was written since, or is missing. The fresh reading gets none of it, and a test holds that.

## 1.2.15

- Each machine starts the workers asked for on it, also while pc is away
  Every machine keeps the workers asked for on it and makes their starts itself; pc keeps only the order across all of them. After three minutes without an answer from pc a machine goes through its own in the order they came, and once pc answers, what has not started stands in its one list again. A start has a number that its target takes once, and a target that said a start was not made refuses it from then on, however late it arrives, also after a reboot or a power cut.

## 1.2.14

- A machine that hangs no longer holds up the hub's own pages, and its place menu keeps the keyboard
  The hub tab opens its event streams at the port's other name (localhost for 127.0.0.1), which has six connections of its own, and what it asks of a peer by itself goes one request at a time and is given up within seconds. A click on this host's page took 5 to 15 s while a peer hung, and takes 0.07 s now. The chip that opens the place menu keeps the keyboard when it is drawn anew, so esc closes the menu.
- What waits on the user is ranked every 50 minutes at most, and at once by a button
  Changes of the queue are gathered: the first after a ranking waits until 50 minutes after that one began, and nothing runs where nothing changed. A button in the hub, with the key `n`, ranks at once and shows how long until the next ranking; what came since the last one is marked as not ranked yet. Where the hypervisor is off, the rail says so and a press starts it. The hub reads how the ranking stands from `ranking.json` beside the judgments, which the hypervisor writes. The button needs the hub's new `--rank`.
- The skills show, dispatch and tracker, shorter
  An agent that dispatches a ticket without children reads 37% less, one that files or rules on a ticket 27% less, a worker 12% less and one that builds a page 8% less. Each rule is said once, what a command's --help says stays there, and what only a ticket with children needs moves to dispatch's TREE.md. Three things fd4a640b had left red in `make check` are repaired: the README's figures are rendered again, how-a-ui-behaves.html shows the scrollbar rule, and what mq's scratch leaves behind is tested in the fast suite.
- A command reaches its shell as written
  `systemd-run --scope` puts in words of its own environment for a `${x}` or `$$` in the command it is given. Since 9e992413 every Bash call of every agent on the laptop goes that way, so a shell's own variables came out empty: `rm -rf "${dir}/build"` ran as `rm -rf "/build"`. `job` under JOB_SLICE, `room run`, a worker's runner and the retro's sandbox now pass `--expand-environment=no`; a check of `job` and one of `room` fail without it.
- What waits on the user is skipped, put off, done or taken back, by a press, a key or a word
  Each act is one call of the hub's (`POST /api/queue`, `container-hub act`), kept in one record on the machine where the item waits; a peer's item is acted on there. What is put off is gone from every list until its time or until it changes, and a time past its deadline is said before it is taken. "Done" is typed with its word into the session that asked, and the act is refused where that fails.
- The README's images are drawn from the house tokens as they are
  The four README figures are rendered again, since the thin scrollbars changed the tokens they link and `make check` refused every tree for it.
- The hub draws the open work as a map, and the evening's fixes
  The hub gains a landscape page, a map of all unfinished tickets and open sessions with related work placed close together; it shows what has gone quiet or waits on max, and which tickets are worth most for an hour of his time. Fixes in the background tools: starting one job name twice at once runs a single job, cleanup reports worktrees it could not delete, an unresponsive host counts as unreachable after 30 seconds, ticket boards show raw HTML as text, and dependencies move up. Every page of the house style has thin scrollbars with nothing behind them, and the show skill carries that rule.
- The tracker reads only the tickets that changed
- Test runs leave no script environments
- Unattended runs wait out an outage
- The check of half a character expects U+FFFD
  The reader of transcripts makes half a character U+FFFD since 09fe4a1f; one check of the handoff's thread reader still expected a question mark.
- The adapters hold a read-only run to reading, and lose no message to a slow tmux
  11 bugs of the code between mx and each base harness, each with its check. A run held to `--reads` alone could write and edit files, the cold reader among them; one tmux answer slower than 10 s lost a job's message to its agent; one dropped connection ended the reading of every plan's quota; a prompt that opens with a dash failed a worker's resume; and a process whose name is no UTF-8 broke the lookup of the session above it.
- The session page and its hooks lose nothing an agent or the user wrote
  17 bugs, each with its check. A click on a page still loading no longer replaces the answers staged before it; a session's records reach the agent repo's history whatever its `show/` holds; half an emoji, a line separator of Unicode's or a cut-off log line ends no page; a full disk leaves each file whole or as it was; code in any fence hides no section; and the hook against `pkill -f` lets its own advice through and catches `--full`.

## 1.2.13

- A hung lock never outlasts its limit
  The time limit on work with mx's session records repeats its alarm until one is heard, and ends the block by an exception no read under it catches. A prompt or a pickup could hang by it as the release did.
- A job runs under its caller's memory and CPU ceiling
  `JOB_SLICE`, which the dotfiles' claude-shell sets on the laptop, puts each job's command in a systemd slice. tests/job/job.test on xmg19: 184 checks green, none red, when it landed; its last ones were still running. max, 2026-12-29: skip the suite for this kind of merge.
- The hypervisor has a shell
  It has pi's bash tool as every pi session of mx's has it: a call past 30 s becomes a job, whose end starts a turn and is told at the next start where the hypervisor was off. Small things it does itself, `lifelog` and git logs among them; code, tickets, docs and work max wants to watch still go to a session. Its commands carry none of what its own pi signs in with. ADR 0007 replaces 0004.
- Work waits in one queue, and each machine says whether it has room
  `room` holds each machine's list of heavy runs: a suite or a build asks for memory through `room run`, waits until it is free and is ended at its limit, and `make test`, `check`, `coverage` and `test-full-path` ask by themselves. `queue` holds the workers of every machine that have not started; `dispatch ctl spawn` hands a worker to it, and `queue first`, `hold`, `only` and `go` change the order. `hosts` shows both. A hook tells an agent how to ask where the kernel ended a command that did not. ADR 0006 has the reasons.
- fix(adapters): a session in a tmux pane is found there though Claude Code's registry names none
  Claude Code sometimes leaves a session's tmux pane out of its registry entry, as when many sessions start at once. mx took such a session for one outside tmux, so the hub gave it no input box, an Enter it lost was not pressed again, and a message to it once resumed found no pane. The pane is now read from the environment of the session's process where the entry names none; a process outside tmux still has none.
- Answers staged before a hand-off are staged on the new session's page
  What max staged on a session page and had not sent is now on the page of the session that took the handoff over. Before, only the old page could pass it on, and the hub closes that page as its session ends, so the answers stayed behind under the ended session. The new page fetches them from the pages that held the item before, however many hand-offs ago, past sessions that draw no page. An answer already given on the new page wins, and the older one goes. With no hub, staging is kept under the context's id in place of the session's code.

## 1.2.12

- Claude reviews from a Gemini worker write their report
- No fast test waits out a retry
- A link to another session's page goes there at once
  In the hub tab, a click on a link to another session, such as a handoff's successor, opens that session immediately where the tab already holds it. Before, the tab first read all the host's sessions again, over 20 s on a busy host, showed nothing meanwhile, and held up every other link clicked. A session the tab does not hold yet still waits for that read; the rail's log says so, and other links keep working. A link that resolves late no longer takes the user away from where they have gone since.
- Help texts say the user
- A page's links to files open outside the hub tab too
  A link to a file on a markdown page or a session page, written as a file:// address, did nothing where the page was open in a browser tab of its own, since a browser refuses such an address on a page it got over http. Every page the hub serves now points these links at the hub's own copy of the file there, under the host's prefix for a page of another machine; in the hub tab they work as before. One place does it for all pages, and the session page's own version of it is gone.
- The hub in modules
- mx installs on somebody else's machine
  `mx-check`, new, names the tools a machine lacks and what each is for, and installs nothing. Without uv the hooks do nothing and a session's start says so once, where every prompt showed errors. With no machines list, `hosts` places a worker on this machine; dispatch names a missing git, tmux, jq, uv, pgrep or claude; `review` and `model-runs` run on uv's Python where there is no `python3`; `pick-model` gives its reason for not knowing the quota once. The README's "On your machine" says how to take the setup, the plugin alone or the clone with `mx/adapters/install`, how `agent/` is kept, and what in it fits max alone. The tracker and dispatch skills say "standing instructions" where they named Claude Code's CLAUDE.md, which Gemini and pi do not have. `tests/test_stranger_install.py` runs the README's steps in an empty Debian up to a dispatched worker, against a stand-in for the model's API.
- A held Claude run writes where its --writes reaches through a symlink
  Claude Code matches a write against the real path, so a rule naming only a symlinked path refused it. On an Antigravity worker home is a folder of links, so both code-review subagents of the first two agy-built tickets were refused their reports. The write and hide rules of a held Claude run now name the real path beside the given one; a model-runs check holds it, and a live Haiku run wrote through the link with the fix and was refused without it. The merge's check leaves out the two live agy runs, which Gemini's five-hour quota refused.
- The thread reader sees the question beside each answer
  At a pickup it now reads the turn records of the session's page whole, with the question or to-do under each line of max's that answers one, where it had only the last 1,200 characters the agent wrote. On 17 of his sessions, read twice each, it finds 15 of 16 known lost threads instead of 11, with 5 needless instead of 4, for about 2 cents more a pickup. More effort and opening files did no better and are not in it.
- Skills say the user
- An Antigravity worker's shell is a plain one
- The tmux skill is gone, and `job --help` is where a long run is explained
  The skill that taught agents to run long commands is removed; `job`, which it described, stays as it was. AGENTS.md asks for `job --help` before the first `job run` and names what is there: a message only on failure, an earlier reminder, a server, a prompt for max. Three facts that stood only in the skill moved: a driven terminal program gets a tmux server of its own and a session no message reaches waits with `job wait` (AGENTS.md), and one unlock reaches one command, a pane is read through `job log`, and `job` works alone on a host without mx (`job --help`). The skills that pointed to it name `job`.
- The panel on agents' time shows dollars beside the hours
  One switch, hours | dollars, redraws the same weeks and roles by what their tokens cost at list price, split by what the tokens did. Beside each role stands what an agent hour of it cost, and a click on a role in dollars lists its jobs, the dearest first. The prices, their source and day, and that max pays by subscription stand behind `?`. A hub whose `agent-hours` says no dollars draws the panel as before.
- A renewal runs on its session's login

## 1.2.11

- A pickup in the sessions' checks starts no thread reader
  The reader's job ends some seconds after a pickup and wakes the session it ran in, so the next step of the check met a busy session. The release of 28 December was refused by it, in the whole run and alone. Tests alone; one review, no findings on its correctness; the file passed three times in a row.
- Workers stay off a laptop on a slow line
- Steps that need the user's hands are walked in the chat; the wizard skill is gone
  `/mx:walkthrough` replaces `/mx:wizard` and its script template: the agent does all it can first, asks for one thing at a time, checks it, and lets what it finds decide the next step. Several touches in a row still go in one short script that decides nothing. Steps to be followed with no agent there go in a README or runbook, written after they were walked once.
- Ideas max mentions in passing get tickets at a pickup
  When a session starts from a handoff, one call to Sonnet at low effort reads what max typed in the session before, the last thing the agent said before each message, the handoff, and the trackers the session touched, and files an open ticket for each idea that has no home. Such a ticket quotes him as he typed it, carries a priority and the reason for it, and cannot be claimed until an agent has looked whether it belongs there. The new session's page lists what was filed under "threads you left", and below it what was dropped and why. A quote counts as his where the model left out filling words alone; what concerns an employer's work stays out of other projects' trackers. `MX_THREAD_READER=off` turns it off.
- What a command prints, and what a page shows, leads its reader on
  The CLI skill gains a rule, "Each answer leads to the next": an answer holds what decides its reader's next step, and names the command that shows the rest, in the caller's own terms. Principle 3 points to it, and the house style's habit on progressive disclosure says the same of a page: what was left out says how much there is, and a state that needs something done holds the control that does it.
- Job wakes only for what needs it
- Idle sessions keep their cache
- Job stop ends a stopped command
- The hub starts from what it kept again, and requests no longer race
  A hub started anew, or run again on new code, uses the read it kept, where since 27 December it could fail on one session and read every unit first, over a minute at max's size. Looking up whether a page may be served no longer fails while another request opens one. Both tests fail on the code before; the start's own test had passed on it, since the fallback shows the same rail, only later.
- Starter picks the base harness
- The menu that moves a session no longer stays open twice
  The place menu of a session, opened in the row over the sidebar while its session page was still loading, was drawn a second time in the page once that was there, and closing it took only the first away. It now goes along with the page, the keyboard on the row or the chip it was on.
- A change on disk costs the hub 2 to 4 times less
  A round of the disk watch reads again only the units a change touches: what units share (the registry, the trackers, the logs of the agent repos, the look for transcripts) is kept from one round to the next until a notice names something it was read from, and only the changed rows are digested. With 100 running sessions, median processor time per change before and after: a status line drawn 12.2 and 5.0 ms, a session going busy 49 and 19, a ticket written 171 and 62, a commit 279 and 123, on a busy host, so the ratios count. Reading every unit costs what it did.
- 34 bugs of the hub and its page are fixed
  One session whose record held an odd link or a file that is not UTF-8 emptied the rail in every tab; now that unit alone is left out or read around. A session copied from another host or profile while the disk was full stayed cut short for good; now the pages go first and the transcript last, whole or not at all. A key held too long no longer counts as the second press that closes a pane, or sends an answer several times. The hub's tab keeps half-written answers and first prompts through a reload onto new code, a click on the rail survives a redraw under it, and an item of the queue brought back at once stays in hand. A session starts in a directory whose name tmux would expand. The rest concern links, text encodings and dropped files.
- Starter hides other model field
- An Antigravity worker gets a shell and file writes
  The agent file dispatch writes for an Antigravity worker now names its tools: read_file, write_file, edit_file, run_command and search_web. Without a list Antigravity gave the worker only its chat tools, so the first Antigravity worker on a real ticket (dotfiles yoink-fetches-through-a-chain, 2026-12-27) stopped at once, unable to run a command or write a file. agy's own subagents, messages, tasks and schedules stay out, since mx's primitives do that work; agy 1.6.2 adds manage_task by itself. A dispatch check holds the list.
- Question fields take pasted and uploaded files
- The session page's checks read no real session of the machine they run on
  Sessions of other base harnesses are kept under `XDG_STATE_HOME`, which no check of the session page moved, so five of them read this laptop's own. They went red on 2026-12-27, once a Gemini session had a page there, and stopped every release made here.
- Gemini sessions reach the session copies
- Every page of the house takes a colour scheme, picked on a card at its sun or moon
  Colour schemes are a file each, and every page of max's tools can wear any of them: House by day and by night, Soot and Slate by night. A click on the sun or moon opens a card that shows each scheme on the page under the pointer; a pick is kept for that kind of page or used on every page, and `i` switches day and night everywhere. The house style says once what a scheme sets, what is derived from it and where each colour is used, and a check refuses a scheme that leaves a colour out, misses a contrast, or gives a chart two neighbours a colour-blind reader could confuse. diffview, the session page, the board, the hub, the retro report and the demo gave up the colours they held of their own. The session page's small grey text is larger, and darker by day.
- The test suite behaves the same whoever starts it
  A test run drops what tells whose session and which worker it was started from, so a job that a test starts takes nobody for its owner. Before, the full suite was red whenever an agent started it: two tries at the mx release failed on test_a_cleanup_removes_the_jobs_its_worker_left_in_its_worktree_and_no_others, whose jobs were still waiting to tell that agent of their end. Tests alone, reviewed.
- diffview wears the house style, with new keys, an icon bar and a fraction of its old cost The page max reviews changes on takes the house's colours, type and fonts, by day and by night, and its bar is icons with tooltips on one row. `c` comments on what is in hand and `C` on the whole diff, `v` and `V` pick a line and a range, deleting a comment asks first, and any served page without a summary offers to write one. A page carries each file's text once and packed, so one of 83 files went from 8.8 to about 3.1 MB; `--watch` waits for the system's notice of a change instead of asking git every two seconds; the container hub keeps at most 32 MB of pages rendered anew. On every page that uses `keys.js`, a held Ctrl or Ctrl+Alt shows the keys, in columns where the page names groups, and a page put in front in the hub has the keyboard without a click. The history of a page of `A...B` lists only the commits its diff shows. Old pages open on the new template with their comments.
- The tracker loses no ruling to a write beside it, and 26 smaller bugs go
  Two tracker writes at once lost one, and a landing wrote an old ticket over what its sync had brought; a write now waits its turn, up to 120 s. The retro page saves comments past 64 KiB, a placed retro clears its own repo's tree alone, and the rest, a commit each, are in the tracker, the retro, model-runs and the show tools.
- claude-redact-secrets finds what it missed, and five tools have tests
  The tool that takes secrets out of transcripts left a secret at the start of a printed line, or in quotes after its name, and reported success. diffview cut a hunk at a form feed or a lone carriage return, extract-conversation dropped a message holding a Unicode line separator, and `tre --limit` counted two directories as one. The three, session-index and diffview's patch parsing have property tests.
- A command under job finds the session it runs in
  With `job` and mx's session record both on master, no command an agent ran found its session: above it stood the job's runner and tmux, and no Claude Code, Antigravity or pi. A pickup recorded nothing, and a handoff began a second session. The search now goes on from the runner to those above the job's caller, which the job keeps, through an outer job too, so it holds for a run begun in a call that has returned. Which tmux pane a process is in is still asked of its real parents, so no message goes to the pane a job was started from.
- The hub runs no command that a cloned repo names
  A folder in a clone can pose as a repo of its own, with settings that name commands, and git ran them as soon as the hub served a file from it. The hub, and the tracker and diffview it starts, now refuse such folders; for a repo unpacked from an archive, the settings known to run something are off for what the hub reads itself.
- Each plan's use is kept over time, and `plan-use` reads it back
  Every reading of how full a subscription's week or five hours are, which the status line, `clawd quota`, the drain and the quota spender make anyway, leaves a line in `~/.local/state/mx/plan-use.jsonl` where it says something new. `plan-use --since 2026-12-21 --until 2026-12-28` says how many points of each plan a span of time took, over its resets, and from which reading to which it counted.
- Long commands run as jobs on every base harness, and an agent hears of an end once
  Long shell commands of an agent go through one job runner on pi as they do on Claude Code, and the session is told how each ended, also when it was closed meanwhile and is resumed. An end the agent has already read in `job wait`, `job log` or `job probe` is not told again, and a job's message that needs nothing is answered `ok`. A killed runner, a closed password prompt, Ctrl-C at a prompt and a starved machine no longer leave an agent waiting for good or told something untrue; a command that hangs is reported after 5 minutes. The hub shows which jobs a session waits on, read from `job` itself, and does not move a session while one runs. The retro's readers are processes of their own, started with `spawn` and waited on with `job wait`, which costs about 15 % more for the same reading. `job probe` lists a thousand ended jobs in 0.2 s.
- Every session has a record of mx's own, and is called by four signs
  A session gets an id at its first message and keeps it: through a `/clear`, a rename, a crash, a handoff to another program, and a move or a handoff to another machine. It is called by the first four signs of it, such as `k7m4`, in the hub, on its page, in the status line and by `sessions`. One window at a time goes on with a session, in Claude Code, Antigravity and pi: a second one is told as it opens it, with the command that goes to the first, and a message sent there all the same is refused before a model runs and comes back. The hub goes to the window that has a session instead of opening it twice. pi offers a handoff after `/new`.
- A pickup brings what was left open, and the handoff has no fork
  A session that picks up a handoff is given what the one before left open: its questions and to-dos under their numbers, the plan steps not done, and the jobs and workers that still run. The new page holds them from its start, and the old one says in a line where they went and counts none of them. `dispatch` keeps which session started, resumed or waited on each run (`dispatch ps --session`), so workers started from inside a script are found too. The handoff skill asks only for what a handoff alone can carry: for each open thread, what max approved of it and what holds it, and the next context starts what nothing holds. A pickup asks no other host and takes about a second.
- The hub shows what agents' time goes on
  The workflow's model runs now log what each run was for and why it started. Starting a subagent names its purpose (`spawn --kind`), and resuming a worker or continuing a subagent names the reason (`--because`). The hub's homepage breaks the agent hours down by week and by role, keeps the hours that stood still apart, and sorts a sample of runs by purpose at a press. A code review given no starting point begins where the last finished review in the run log ended, and refuses if there is none, so commits carry no `Workflow-stage:` line any more.
- The page reader takes any file
- A notification closes on GNOME

## 1.2.10

- The retro reads how max prompts, and how OptChat's memory evolves
- chore(license): MITNC-1.1, with a notice naming Anthropic
  The license goes from MITNC-1.0, which excluded Anthropic by name, to MITNC-1.1, which excludes any AI lab that restricts the public's research or gates its best models while its own use stays free. Below the unchanged 1.1 text stands a notice that the copyright holder regards Anthropic as such a lab, with the source. Notices for third-party parts stay as they were, and copies released before this stay under MITNC-1.0.
- Session page links open outside the hub too
- A call's output always arrives whole
- A sync that times out ends whole
- A pane that asks max says which session asks
  When a job an agent started waits on max, its pane prints `Asked by session <id>`: above the prompt of a `--tty` job, on a line of its own under the prompt of a command that asked for the terminal itself. The hub's search finds the session by that id. The desktop notification stays as it is; the ticket asks-show-in-the-top-bar replaces it.
- A hub started anew answers at once

## 1.2.9

- Pages load without Google's fonts
- fix(session-page): the Stop hook runs again outside pytest
  The Stop hook puts skills/show on its own sys.path, so it finds cold_stamp when Claude Code starts it. In mx 1.2.8 that import failed at the end of every turn, and no session page was rendered. make check now loads every Python hook in hooks.json outside pytest, whose pythonpath had hidden the missing directory.

## 1.2.8

- Pages show instead of narrating
- What became of a page is on record

## 1.2.7

- A folded rail leaves no strip at the window's edge
  With the rail folded away, 29 px of it stayed in sight at the left edge until the hub tab had drawn its workspace over it, on every reload. A folded sidebar now clips what it holds. A browser scenario holds the hub's first answer and compares the window's edge with its empty middle.
- A tab draws before every detail is read

## 1.2.6

- Two fast tests hold on any host
- Private instructions reach every base harness
- Coverage gate green on master
- The hub restarts without a hang
- Local hub actions never wait on another host

## 1.2.5

- The testing skill says what the suite refuses

## 1.2.4

- A sandbox past its memory raises no notice
- Session copies cost a slow line little
- Merge queue setup that rewrites a tracked file is red

## 1.2.3

- Merge queue check sees the project's environment

## 1.2.2

- The retro tests no longer trip over a crash in tee
  The stand-in for ssh in test_placed.py copies with python in place of uutils tee, which panics on a pipe read in parts.
- What explains a page waits behind a key
  A page of max's is laid out for the days it is used: its keys show at their controls on a held Ctrl, and `?`, with a button beside the day and night toggle, opens a short card on what the page is, its keys, and what lies behind it. The show skill says once what belongs on the page, on Ctrl and behind `?`, and that being done with an item puts it away and takes the next in hand. `house-style/keys.js` is the part a page takes whole: from one list it binds the keys, shows them and fills the card, and refuses the seven a browser keeps for itself on Ctrl. The demo page, the retro report's page and `docs/how-a-ui-behaves.html` wear it; on the retro page comment is `m`, the whole report `f`, day and night `i`.
- A release's checks take under three minutes
- A page is read cold before the user sees it
  Agents that build HTML pages for the user have a command, `cold-read`, that gives the rendered page to a model that did not make it. That model names words the page could lose and controls that do not show what they do, on what a click opens too. The command marks the page as read, and any later edit voids the mark. A turn record that links an agent's page without a valid mark is sent back; a page whose read failed still passes. The show skill holds the rule once, as the strike test, and a code review that touches page files applies it with the house style.

## 1.2.1

- The last slow checks off the network
- A placed retro's failed copy says why
- The slow checks need no good line
- The moved scripts are tested by calls
- Session page links a file the hub refuses to serve
- A placed retro sends only what is missing
- Dispatch brings its own job
- The hub reads the mx it ships with
- The retro probes the dotfiles
- The end hook needs no environment
- The hub's side bar starts with rings, a search and a +
  The rail's top goes from 371 px to 109 on the laptop: each plan's week is a ring beside "hub", grey at rest, sand where much of it is about to lapse, red where it runs out, and a click opens every limit. The headings "orchestrators", "pinned" and "everything" go, and so does the second way to start a session; day and night, the keys and the zoom move to the rail's foot. The start form asks for a profile only where the model picked runs on one.
- The retros run off the laptop
- A reviewer's checkout never empties the worktree
- The hub's queue comes over: the second half of the scripts move
  The queue of what waits on the user landed in the dotfiles' hub (ca7a3021, 62f13325) between the agents half of the scripts move (ff28b583) and its dotfiles half, so the hub in `mx/bin/` lacked it. It is that change, merged onto the moved hub; the hub's settings for each machine stay in the dotfiles.
- The page says now and next, and loses the look list
- Hypervisor ranks what waits on max
- The agent scripts run from the agents repo
  The scripts that serve the agent workflow leave ~/.dotfiles/bin, where they sat only because that directory was on PATH. `mx/bin/` gains the commands agents call (`job`, `diffview`, `container-hub`, `hosts`, `notify`, `ratings`, `gh-asset`, `tre`, `session-index`, `ccx`, `extract-conversation.py`), `mx/services/` what only a timer or a service runs (`session-copies`, `workflow-retro`), and the root `bin/` what only max's machines need (`quota-spender`, `container-hub-address`, `mx-plugin-update`, `claude-redact-secrets`, `hv`). `ccupdate` is gone. A session with the plugin alone now has `job`, `diffview` and `container-hub`, which `tests/plugin-alone.test` holds; a script in the plugin reads no path of the dotfiles.

## 1.2.0

- mx decides in functions its tests call, and a fast test starts no process
  What mx's commands decide is now plain Python that takes values and returns values, apart from the thin part that reads and writes: `dispatch`, the tracker with its board, the retro, the code review, `model-runs`, the install, the handoff and the session page's hooks. `review` and the reading half of `model-runs` were bash and are Python; git's history is read through one module, `history.py`, whose stand-in for tests is held to real git by a generated check. What the commands print and write is the same but for faults fixed on the way: 250 daily commands were compared with master, and three print something else, `retro --help` and the two that list the tools `model-runs` needs. Over the fast suite, 19,902 process starts became 5,755 and 2,289 tests became 2,550, with 290 s of test time in place of 527. A fast test that starts a process now fails unless it is on a list that may only shrink; a new full-path check may start one. Sixteen whole-path tests of `dispatch` run in `make test-full-path` alone, so after a change to `dispatch.py` that target has to run as well.

## 1.1.2

- Gemini reviews write their report on pc
- A Gemini run without a connection ends
- The retro's tests lens collects surviving mutants and hunts for broken properties
- A contained run drops the caller's tmux paths
- The suite runs in a minute
- The end hook budget test holds under load
- Retro reads spaced paths and names each repo once
- An mq check cannot hang on its own queue
- Dispatch touches no tmux session but its own

## 1.1.1

- The bare Antigravity check asks for facts, not for its instructions
  Gemini sometimes declines to quote its instructions, which failed the check at random and stopped a release.
- What a new session is told of earlier ones

## 1.1.0

- mx runs on Google's Antigravity CLI beside Claude Code
  Everything mx knows of a base harness now sits in an adapter of its own under `mx/adapters/`, one file per operation: starting and resuming a session, its transcript, hooks, status line, quota, typing into its terminal, installing, a one-answer run. Claude Code, Antigravity and pi have one each, and no skill, prompt or core module names a base harness's fields or flags. Gemini works as a reviewer, a one-answer helper, a dispatched worker (not tried on a real ticket) and in an interactive session with a session page, a narrator and a critic. `pick-model` says which model takes which work. max's instructions, his permission policy and the model guide are one text each that every base harness loads. Auto mode and its rules are gone: sessions run with permissions bypassed and the policy in their instructions. A shell command past 30 s becomes a `job`, whose end is a message to the session.
- The CLI library lives at the agents repo's root
- The hint about earlier sessions is off until max has ruled on its design
  A session told what was done before it thinks converges on it, which max pointed out on 2026-12-24. It ran in no release. The look for permissions stays on.
- A new session hears who holds its subject

## 1.0.193

- The real critic's check has its files, and a lasting session is a continual one
  The check that runs the real critic and narrator links files it now creates; without them the release of the critic failed. The glossary takes max's word for stressing that a session goes on: continual.
- A critic reads each question before max
- The log shows images, tables clear the rail

## 1.0.192

- A narrator writes the page record
- The hub's usage bar shows the newest answer's limits

## 1.0.191

- Answered questions stay browsable

## 1.0.190

- The breathing-room talk's lines worded into the maxims
- A long message gets its asks read back
- Text is rated one item at a time
- A research finding reaches max as a page
- A merge that needs no judgment lands without max, and the session page shows what shipped

## 1.0.189

- A worker's own tmux server ends with its run where a guard wraps tmux
  It finishes `a-tmux-kill-server-from-a-pane-is-refused`, which max approved on 2026-12-22 (Q1): on zephylux his tmux guard kept the worker's own server alive after the run.
- A tmux kill-server run from inside a pane is refused

## 1.0.188

- mq moves a branch and its checkouts as one step
  mq moved the target branch first and the checkouts that have it out after it. Between the two a checkout sat on the new tip with the old index, and a plain `git commit` there undid the merge without a word: 1 merge of 6 under steady commits on v1.0.186. The new module move_branch.py takes git's index.lock in each of those checkouts first, finds what is in the way, moves the branch, then brings the checkouts along, with ending signals held back meanwhile. A commit at that moment fails on the lock and works when run again. A lock another git holds for more than ten seconds refuses the request, the target unchanged.
- Hub tab staging test holds under load

## 1.0.187

- The design maxims steer the code agents write
- The December reading is kept in the repo and credited
- Dispatch in Python, checks that wait on events, and test runs kept off the user's systemd
  The command that hands tickets to workers on other machines and merges their work, `dispatch`, is now Python in place of bash, with the same subcommands; what a landing decides sits apart from the commands around it, in `landing.py`, and is tested without a repo. The tracker's rules take the history they read as an argument, so they are tested in memory. Tests wait on an event or on a clock the test moves, no longer on real time. Tracker writes of runs going at once take turns, which git could refuse before. A runner of one's own (DISPATCH_RUNNER) has to signal that it has started, or each start waits 15 seconds. A test run can no longer reach the user's systemd session, which on 2026-12-22 took a test's process number for a process of the machine and ended max's tmux server. A stopped `mutate` no longer spins for ever on bash 5.3.9, and `mq`'s own status check can no longer hang the queue that runs it.
- A code reviewer can run the tests it reviews
- Tests review under ten minutes

## 1.0.186

- chore(license): agents moves from MIT to MITNC-1.0, the default for new repos
  The LICENSE becomes MITNC-1.0, MIT terms for everyone except Anthropic, and carries the notices of the projects mx adapts skills from, two of which were missing. The project-setup skill gives new repos MITNC-1.0 in place of MIT, from a template in its assets.

## 1.0.185

- Merges and releases go through a local queue per target branch
  Merges into a shared branch now go through `mq`, which lands one request at a time per target branch and runs different targets in parallel. Each merge is built and checked in a scratch worktree, never in a shared checkout, and the branch moves only by compare-and-swap from the tip the check ran on. `mq status` lists the queues. `make release-*`, `dispatch accept`, `dispatch review --merge` and the tracker's merges all land through it, and the git rules name it as how a merge into a trunk is made. A listed repo now merges into its own trunk whatever branch its checkout has out, and agent/repos.toml can name a repo's own check. A checkout whose uncommitted edits overlap the merge is detached at the old tip rather than overwritten.
- Session page task rows fit a phone: controls under the words
  On a phone a task row's five controls sat beside its words and squeezed a title to a few characters per line; they now take a line of their own under it.
- Session page marks a step under way with the rail's still ring
  A step the plan has under way is now a hollow ring in the second accent, the mark the hub's rail gives a working session, with the same halo while a turn is under way; the spinner and its animation are gone, so nothing on the page moves. Its browser check now asserts the ring, the halo once a turn starts, and no animation at either point.
- Idle hub pages cost next to no CPU

## 1.0.184

- A test run leaves no process behind
  Every test run the Makefile starts (test, test-affected, test-full-path, coverage, check, and so each release) now runs in a PID namespace of its own (bubblewrap, --die-with-parent) under a 2 GiB limit on any file it writes, so whatever it started ends with it, however it ends. The root conftest.py adds a leak check: a test that leaves a process it started still running fails, names the process, and has it killed; it finds them under the test process and by an environment mark an orphan keeps. The 33 tests that leaked are fixed, each by waiting for or ending what its command under test started; two checks that drive `systemctl --user` run outside the namespace in a stage of their own. The testing and project-setup skills say so.

## 1.0.183

- feat(clean-s2t): /mx:clean-s2t turns a dictated draft into a sendable message
  Adds a user-invoked skill (disable-model-invocation) that cleans up a speech-to-text draft in the user's own voice, returns it paste-ready, split to fit the platform's message limit, with every guess listed below it.

## 1.0.182

- feat(show, codebase-design): the established terms max wants used
  The show skill asks for usage scenarios grouped by actor and a component diagram where a command-line tool is shown, and for one-way arrows where a module boundary is. The codebase-design glossary gains separation of concerns with one-way dependencies.

## 1.0.181

- feat(principles): work backwards from the question, never up from the data
  The global CLAUDE.md's guiding principles open with it, and writing-for-agents gains a section: a skill brings the question an expert asks and the agent would not, and leaves the answer to the agent unless it is a fact or a ruling out of reach.
- feat(show): pages are planned from the reader's tasks and checked against the house rules
  Building a page now starts with a task analysis: who reads it, which questions they bring, and for each piece of content whether it is on screen, one click away or cut. The habits on progressive disclosure, on showing kinds in the item and on the order of a page hold for reports too, where they spoke of dashboards only, and a middle dot between facts joins the kit that is ruled out. A phone and a desktop each get the component that suits them. Before a page is shown, the agent goes through the habits and the rules on how a UI behaves one by one on the render. mx/skills/show/examples/ holds pages max called good, starting with the design page of rec, scribe and yoink.

## 1.0.180

- The session page copies the whole session as markdown, with or without metadata
  The session page now has two buttons under its title that copy the whole session as one markdown conversation, oldest turn first: each of the user's messages (and each message another session sent) labelled before the turn record or chat reply that answered it. "markdown" (key Y) copies just that; "+ metadata" (key M) adds the session id, repo and dates, when each turn began and ended, its tokens, and a record's frontmatter beyond its date. Y used to join session.md and the records as written, with no user messages, times or tokens, and no button reached it. A turn's own copy button and y are unchanged.

## 1.0.179

- Retro take-ups reach a worker without max

## 1.0.178

- Retro entries read like a short RFC
- Retro digest skips local commands
- sembr keeps only its hint

## 1.0.177

- docs(domain-modelling): ADRs shaped after Earendil's RFCs, superseded ones deleted
  The ADR format now asks for a title that states the decision, an opening sentence saying what is decided, then Problem, Decision, Non-goals, Alternatives, Costs and a dated Changes log, each section left out when empty, so a three-sentence decision stays one paragraph. A section on voice names Earendil's public RFCs as the tone reference. An amendment rewrites the body in place; a decision that no longer holds is deleted and named by the ADR that replaces it, so decisions/ holds only what binds now, and numbering counts deleted ADRs.
- The real-reviewer check passes on a machine whose claude logs in from its config dir
  The check of rule 57 against the real reviewer gave the reviewer's claude the test's empty config dir, so on zephylux it could not log in and failed open; only the reviewer's process now gets the config dir the run started under, and the check asks a question its status line answers. 5 of 5 runs on zephylux.
- Agents finish what their tools reach
- Session page pairs messages by turn
- Tests pass inside a worker session
- Session page hooks skip Bash calls

## 1.0.176

- dispatch push no longer runs a repo's pre-push hook
  A push to a worker host ran the pushing repo's own pre-push hook, and the knowledge-base's syncs the vault and publishes mwolf.dev. dispatch's pushes now pass --no-verify, with a test that a pre-push hook stays unrun.
- Session page pairs a record however it was written

## 1.0.175

- Master tests stay green under load

## 1.0.174

- Session pages stop logging 404s while no turn runs
  The Stop hook no longer deletes live-calls.js as a turn ends; it writes `window.liveCalls = null` there, under the lock the live hook holds. The page's log loads that file every two seconds, so every open page of an idle session logged a 404 and a failed script every two seconds, which max saw as a console full of errors in the hub tab. A late tool result still starts no turn, now because the file says none is under way.
- Session records commit without the network

## 1.0.173

- Two rulings from the rule audit's second batch are made
  writing-for-agents loses the sentence saying a pointer lists its branches, which the section's opening sentence and its bullets already say; the definition of a branch that sentence held moves to the bullet that first needs it. In code-review's list of smells, Swiss-Army Tool becomes a case under Divergent Change, with its example of a mode flag.
- Merge remote-tracking branch 'origin/master'
- Prose keeps one sentence per line

## 1.0.172

- Prose keeps one sentence per line

## 1.0.171

- Session log: the size glyphs hold one place per column
  The tool-call log's wrote and read glyphs no longer shift with the width of their counts: each count is now left-aligned after its glyph instead of right-aligned in its column. Right-aligning only the number, glyph pinned, was tried and dropped: the gap made the read glyph read as part of the wrote count.

## 1.0.170

- P1 test of bare calls runs behind the claude token wrapper
- Bare model calls strip Claude Code in one place

## 1.0.169

- Nineteen audited skill rules cut or reworded
  Seventeen of the nineteen changes max accepted on the rule audit's rating page (2026-12-10) are made: fifteen to mx/skills/session-page/RULES.md, which goes from 9,784 to 8,257 characters, and two to mx/skills/code-review/SKILL.md, from 6,070 to 5,787. Each cuts or shortens a rule another place already states or a hook already enforces.
- Controls hold their place as content changes
- Session page wait-what key
- Session rules load where a page is read

## 1.0.168

- A plan step's long job label no longer runs over the step's words
  The session page's tasks column drew a plan step's `job` label on the step's row and never wrapped it, so a long one squeezed the step's words to one per line and was drawn over them. The label now sits on its own line under the words and wraps anywhere.

## 1.0.167

- The pdf skill's chromium launch carries its run
- A pdf skill names the local tool for each kind of PDF job
  New mx skill `pdf`: chromium print-to-pdf for designed HTML, pandoc into it for Markdown, xelatex for paper-grade text, qpdf for merge, split and encrypt, ghostscript for PDF/A. It warns that qpdf merges and gs PDF/A drop Chromium's tag tree. Chosen over a Gotenberg service (session Q1).
- Session page notes keep their new lines
  The note field on a task or card is a growing textarea instead of a one-line input, so a pasted multi-line note (a review's comments) keeps its new lines, shows them under the card, and clears its item once sent. Enter keeps the note, Shift+Enter breaks the line.

## 1.0.166

- The session page's and the board's tooltips wait 750 ms of hover
  Both pages now hold a tooltip back for the 750 ms the house style gives: the session page waited 500 ms, and the tracker board showed its tooltips the moment the pointer arrived. The board's wait is a zero-length CSS animation with a 750 ms delay on the tooltip's pseudo-element, seen holding in headless Chromium (hidden at 300 ms, visible at 900 ms).

## 1.0.165

- The house style's keys show on a held Ctrl instead of Alt
  The keys beside each control now show once Ctrl (Cmd on a Mac) is held alone for 400 ms, and any other key or a pointer press hides them; Alt no longer shows them. SKILL.md's rule, the living demo in docs/how-a-ui-behaves.html and house-style/demo.html all change together.

## 1.0.164

- A tooltip shows after 750 ms of hover
  The house style's rule "Every action has a tooltip" gave one second of hover; it now gives 750 ms, and states the keyboard-focus delay as 500 ms beside it. The living demo in docs starts at 750 ms with that pill active in its delay picker, and the house style's own demo waits the same.

## 1.0.163

- The house style's UI rules have a living demo in docs, and six of them say what building it found
  docs/how-a-ui-behaves.html shows each rule of the house style's "How a UI behaves" as a live pair, the same small piece of UI against the rule and following it. It is its own source, links tokens.css, and is linked from the README and from the rules; docs/test_how_a_ui_behaves.py, in make check, fails when a rule is changed on the page or in the house style alone. Six rules are reworded, each in one commit with its pair: icons and tooltips are for actions (a pill, a switch, a select and a field are none); a tooltip waits a second of hover or half a second of keyboard focus; the key rule names the keys left to the browser and where a list's keys show; a dropdown is right again from about seven options; a click acts before the server confirms, and a refusal puts the thing back and says why; focus and the 700px width are two rules, the second defining "works". house-style/demo.html follows them: its worded buttons are actions with an icon, a tooltip and a key, the scheme toggle has both, and search moved from / to s.

## 1.0.162

- The session page's title lines are icons with values, and a turn's meta stacks in its left column
  On the session page, each turn's left column now stacks its number (or "chat"), the time it ended with the date on hover, how much the user sent, and the tokens it used. These used to sit in a date column on the right. The line under the title and the links to previous, following and forked sessions now show icons in place of words, with tooltips saying what each item is. A fork's tooltip also gives when its copy was pulled.

## 1.0.161

- A fuzzy idea gets its expert words before it gets options

## 1.0.160

- Five audited skill rules are cut or rewritten as max ruled them
  The first five proposals of the rule audit, each ruled by max on its card on 2026-11-29 after seeing what a fresh agent produced with the rule as it read and as proposed. session-page's rules lose the bullet saying a card carries everything it leans on, which the turn review's card check and the reader's refusal of a card that points at a turn already enforce; its one clause nothing else said, that a card's link is written as a Links item is, moved into the Links bullet. They also lose the sentence moving an open question to a ticket when a session ends, which /mx:wrap does; wrap now names grilling's route for a grilling's open questions, the one case it lacked. code-review's Speculative Generality keeps its two cases and its fix and loses its two lists of examples. writing-for-agents no longer assumes every document carries a passage a leading word could collapse. writing-for-humans loses its open-ended last pass for whatever still reads as AI written.

## 1.0.159

- A Bash command whose pkill -f would kill its own shell is refused
  A new check now runs before every shell command Claude issues and refuses a `pkill -f` whose pattern appears in that same command line, including one nested inside `bash -c` or `ssh`. Such a command matches the shell running it, kills that shell (exit 144), and takes every later chained step with it. The refusal message suggests stopping the process by its job handle or saved process ID, or writing the pattern in bracket form so it cannot match itself.

## 1.0.158

- Show and the house style are one skill, and the look is stated once
  house-style is no longer a skill of its own: its files live at mx/skills/show/house-style/, and show/SKILL.md is an index that names the file each job opens (style a UI, decide what to show, a figure, a Mermaid diagram, a Struktogramm, a figure for GitHub, a page, a demo), keeping only the two sections that bind every job. The rest of the old SKILL.md moved unchanged into WHAT-TO-SHOW.md and DEMOS.md. Every sentence in show that said how something looks was cut as a copy or moved to the house style, the look of figures included (house-style/FIGURES.md), so show points at the look and the look points at nothing. The rules any UI of max's follows (a control looks like one, an icon per action, a tooltip, a key, focus) left PARTS.md for a section of the house style named "How a UI behaves", and PARTS.md keeps how each part looks. The board, the retro report page and the README figures read or link tokens.css where each carried a pasted copy; a page links the house and redeclares after it what it changes, and a check in make check rejects a copied token. show's description covers both halves, naming the house style as the default look.

## 1.0.157

- `dispatch review --merge` merges a child ticket into its parent's branch itself
  The tick's step 1 had the orchestrator merge a child's branches --no-ff into the parent ticket's branch by hand, run the project's verification, and run `dispatch review` again. `review --merge` now runs the merge path `dispatch accept` got in 1.0.145: each unmerged branch merges into the branch out, under the ticket's H1 with a `Ticket: <slug>` trailer, each repo's check runs (`--verify <cmd>`, else the Makefile's check or test), and nothing commits until all are green; a conflict, a red check, or a ticket not yet in review refuses with nothing merged. A `--merge` on a round with no code behaves as before. The help folds accept's merge description into review's, to stay inside its 600-word budget.

## 1.0.156

- The turn review reads each card on its own and flags a change told where a render would show it
  When an agent writes a turn record for its session page, a second model review now runs alongside the existing prose review. It reads each question and to-do card on its own, as the user sees it in a dialog, and flags any card the user could not decide from without context. It also flags a record that describes a visible change or explains how parts fit without linking a render. Each review fails open independently, and the rules now ask cards to say what the thing is and what each option changes.

## 1.0.155

- Agents read a retired artefact from the agent repo's history
  The always-loaded prompt and the worker prompt now say that retiring a finished tree takes its tickets, research, prototypes and show out of the tree but not out of the agent repo's history, and give the two git commands that find and read a path that no longer opens.
- The text-measuring checks set their pages in two bundled fonts
  The rendering checks for the page linter now set their test pages in two fonts bundled with them, Newsreader and IBM Plex Mono, instead of the host's generic serif and monospace. Those generic fonts differ between machines, so a test page could pass on one host and fail on another. The board-row checks now run in both fonts. A new check measures a line of text against each font file's own character widths, which fails if a font did not load and the host's font was used instead. The fonts' licence texts ship alongside them.

## 1.0.154

- A host reset or a locked home loses no work
  A fetch of a ticket's branches no longer overwrites this machine's copies. It now moves them to the remote host's tip, so a worker's rebase still arrives, but if that would drop a commit made here, it names the commit and moves nothing. Respawning a ticket now pushes the local branches to the host first, so the new worker starts from this machine's work. Cleanup deletes branches only on hosts, never here. The probe now reports runs on a host with a locked encrypted /home as `locked` (naming `hosts unlock`), and runs whose host lost its home as `gone`.

## 1.0.153

- render-lint asks Chromium what a reader sees of each text
  The page checker that reports clipped and overlapping text now asks the browser which parts of each text it paints, by hit-testing points over it, instead of working out clips from CSS rules. It now handles boxes that paint past their edge (`overflow-clip-margin`), text the pointer passes through, and transparent overlays. It measures each cut to the pixel. It treats text that a modal dialog leaves behind, or that the page makes inert, as hidden.
- A forked session's page links to the session it forks
  When a session is a fork of one pulled from another host, its session page now shows a "forks" line under the title, beside the previous and next handoff links. The line gives the forked session's title (or its short id) and host, and links to the copy of its page that the forking host keeps. A missing, unparseable or relative-path fork record leaves the line out. When the session ends, the fork record is committed with its other records. A fork quit before writing anything commits nothing.
- A parent's accept finds its tree's branches in the listed repos
  Accepting a parent ticket whose work was built only in separate listed repos, with nothing in the main code repo, used to fail because the tracker demanded the parent's branch in the code repo. Now it looks for that branch in the code repo and in every listed repo any ticket of the tree names, and accepts once at least one holds it and each holding repo has merged it. Repos are now picked up when named only in a recorded diff range, which covers a child whose branch was deleted after merging. Refusals name the repo still unmerged.
- The README figures re-render only where a source changed
  The script that renders the README's figures now redraws only the figures that need it: a PNG is missing, it has no record of its sources, or a source changed. The renderer script now counts as a source, so editing it redraws every figure. It writes records only after a figure's images are done, so an interrupted run picks up next time. The board screenshot builder now exits with an error when `diffview` is missing, where it used to build partial shots and delete the review-page image. It also builds each time in a fresh directory, which it keeps and prints, where it used to wipe a fixed one.
- A refused push names the host's reason, and workers check a base out detached
  When a spawn or push to a remote host fails, dispatch now passes the host's git output through and names the reason the host gave, such as "branch is currently checked out." The old message wrongly said the host had no base branch to cut from. Workers are now told to check out branches they don't own as detached worktrees. A worktree on the branch itself makes that host's repo refuse every push of the branch, including later spawns.
- A check holds that board --watch stops on TERM, its model run included
  This adds only a test, with no behaviour change. It starts the tracker board's watcher and stops it the way the job runner's stop command does, by sending TERM to the watcher's process group. The watcher must exit within five seconds, and so must the model run it started for its briefing. That run sits in a separate process group because `timeout` launches it, so it is the likeliest to be left running and keep a session open on a shared host.
- The dispatch checks share one uv environment for the tracker
  The dispatch tool's test setup no longer copies the tracker script into each test's scratch directory. It writes a small shell wrapper that runs the original script instead. The tool that runs the script (uv) builds one environment per script path, so every copy installed a fresh environment for each test. A helper file the setup used to copy alongside the tracker is no longer copied.

## 1.0.152

- The session page's title scrolls away with the turns, and its copy-resume button is gone
  The session page no longer has a "copy resume command" button or an R key that copied `cd <repo> && claude --resume <id>`; the hub's message box already offers "resume" exactly when the session has ended, and the session id in the bar stays copyable. The title and its line of turn count and dates now sit inside the turns pane, so they scroll away with the turns instead of holding two lines of height on screen.

## 1.0.151

- fix(changelog): drop a 1.0.151 section a merge commit swept in from another session's staged release
- The retro report orders its entries by what they cost max
- Fifteen cuts to the skills, from the comparison with pstack's pruning

## 1.0.150

- To-dos ask first what they assume max has
  The session page's To do line gains a sentence: a to-do that needs something of the user's (a thing they own, an access, a step they may have taken already) asks for it first, as a question. From the workflow retro of 2026-11-13, F53: six sessions in four days handed max steps resting on a premise about him the agent never checked.
- A retro stage survives a home-manager switch
- One-off procedures stay out of repo docs
- Split the tyro-cli skill into a CLI skill with a page per language
- Branch coverage in the agents repo, and a coverage target in the other repos

## 1.0.149

- The whole suite is the default, a sample is the flag, and test output is shaped for an agent
- Six test smells live in the testing skill alone, and the reviewer of a test reads the whole skill
  Six entries of the test-smell list restated sections of the testing skill. The skill now names the breach of each of those rules in bold, the list keeps the eight smells it alone states, and the review script hands a test's reviewer both files whole instead of cutting the skill's opener out for it. 286 words and the extraction step are gone.
- A session-page test no longer waits out a 60 s deadline and passes anyway
  `opened`, the test helper that waits for the stand-in browser's opens, now fails when its deadline passes instead of returning what landed, and the one test that asked for three opens where the hook makes one asks for one. Its file runs in 3.5 s, was 62 s. The suite's wall time did not move: dispatch's tests set it.

## 1.0.148

- The tracker finds a merge by its Ticket trailer, and dispatch accept writes the subject that says what landed
  Once a ticket branch is deleted, the tracker found the merge that brought it in only by a subject naming ticket/<slug>, which is git's own "Merge branch" subject. It now also takes a first-parent merge whose body carries `Ticket: <slug>`, whatever the subject says. `dispatch accept` commits its merge with the ticket's H1 as the subject and that trailer in the body, and dispatch's skill asks for the same of a child's merge and of a parent's close-out merge. So the merge subject can follow the global git rule (what the branch delivered, no "Merge branch" marker) without the tracker losing the merge, which settles the contradiction between dispatch's "git's own subject" and claude/CLAUDE.md.

## 1.0.147

- Skill texts stop contradicting themselves in fourteen places
  Two plain errors, ten contradictions and three drifted passages across the mx skills are settled, one commit per row, as max ruled them row by row (2026-11-28). The github skill's publishing gate goes by who reads the repo: a text for a repo outside max's account and organizations waits for his yes, his own and his organizations' are filed without asking, a PR as a draft. A question offers the options on the Pareto frontier of the space an expert would map, in grilling, the session page's rules and PRINCIPLES.md 6, where each said "options you would defend"; a handed-off question carries no recommendation. Theoretical Dependabot alerts stay open. House style no longer prescribes a title, meta and lead to open a page, labels are sentence case with no lowercase exception, and its Tailwind block states the rule that derives the token lines instead of listing them. The restore-sessions skill is deleted with its scanner and the scanner's test, which nothing else ran. Smaller: code-review no longer says reports die with the worktree, retro names improve-codebase-architecture's Grilling step, dispatch's unrecoverable-session case drops "context-exhausted", a cross-cutting bar gets one dashed arrow, the changelog example is past tense, tracker says trunk.

## 1.0.146

- A session-page card keeps a wide table inside itself
  A to-do's or question's card whose Recap holds a wide table drew the table past the card, over the tasks column and the timeline. The opened card now grows to the width its table needs, up to the window, and past that the cells wrap, so every column stays in view at 2000 px and at phone width. Only the shown card grows, and a Recap's text beside the table keeps its reading width. Cause: the house style's `.prose > table { max-width: 100% }` misses a table nested under a list item, and the card was an inline-size container, so it could not follow its content; the option table's stacking moved from that container query to a media query at the same threshold.

## 1.0.145

- `review` picks the commit it reviews from, and `dispatch accept` merges, checks and commits a ticket itself
  Two command sequences the skills spelled out for the agent to run by hand now live in the scripts. `review` with no fixed point reviews since the nearest of the last `Workflow-stage: review` commit, the upstream and the merge-base with the default branch, among those that leave a diff, and prints the one it took. `dispatch accept` on a ticket with no children merges each unmerged ticket branch --no-ff (code repo, and listed repos whose work is no `gh:` PR), runs each repo's check (`--verify <cmd>`, else the Makefile's check or test), and commits only once all are green; a conflict, a red check, a ticket not in review or an unlisted repo refuses with nothing merged, and the message names the resume. code-review's step 1 and dispatch's Accept shrink to pointers at them.
- A dispatched worker lists only the mx skills a worker can use
  run-worker.sh now gives each worker a per-run view of the mx install: every file linked, less the SKILL.md of each skill that mx/skills/dispatch/worker-skills does not name. A worker's skill list holds the 24 skills on that file instead of all of mx, and a skill added to mx stays off it until named there. Only SKILL.md is left out, so the hook scripts and reference files inside a hidden skill's folder (session-page's hooks, handoff's checkpoint, grilling/DESIGN.md that tracker links to) still resolve. The runner refuses to start on a host whose mx has no worker-skills file. The worker prompt names no skill a worker cannot load; the artefact table in both prompts drops its /mx:retro pointer for that reason.
- feat(session-page): a to-do is only what max alone can do, and holds up only what depends on it
  The session page's To do line now holds what only the user can do: a review whose call is theirs (a design, a change to architecture or infrastructure), a message only they can send, a secret only they can type. Such a to-do holds up only the work that depends on it, so a turn ends on one only once nothing else is left, and a step the agent's tools reach (a CLI, a browser, data it can make, a login in with-secrets, a sudo through job run --tty) is the agent's. Rule 34 of the prose catalogue loses "a step the rule leaves to the writer is done and reported", whose catches deleted asks or posted under max's name.

## 1.0.145

- A dispatched worker lists only the mx skills a worker can use
  run-worker.sh now gives each worker a per-run view of the mx install: every file linked, less the SKILL.md of each skill that mx/skills/dispatch/worker-skills does not name. A worker's skill list holds the 24 skills on that file instead of all of mx, and a skill added to mx stays off it until named there. Only SKILL.md is left out, so the hook scripts and reference files inside a hidden skill's folder (session-page's hooks, handoff's checkpoint, grilling/DESIGN.md that tracker links to) still resolve. The runner refuses to start on a host whose mx has no worker-skills file. The worker prompt names no skill a worker cannot load; the artefact table in both prompts drops its /mx:retro pointer for that reason.
- feat(session-page): a to-do is only what max alone can do, and holds up only what depends on it
  The session page's To do line now holds what only the user can do: a review whose call is theirs (a design, a change to architecture or infrastructure), a message only they can send, a secret only they can type. Such a to-do holds up only the work that depends on it, so a turn ends on one only once nothing else is left, and a step the agent's tools reach (a CLI, a browser, data it can make, a login in with-secrets, a sudo through job run --tty) is the agent's. Rule 34 of the prose catalogue loses "a step the rule leaves to the writer is done and reported", whose catches deleted asks or posted under max's name.

## 1.0.144

- Skills state outcomes and what those outcomes keep, not the moves that reach them
  The guidance for agents now says a goal names what has to survive the work, not only the target: PRINCIPLES 2 gains that clause, from Ben Vinegar's agent that sped up preview builds by deleting the source-map uploads (State of Agent Coding 12, 59:21). dispatch's Redo and Reject now describe the end state a discarded build leaves, including the landing's show that still presents the other tickets, instead of a command list. diagnosing-bugs names its loop techniques in one sentence, drops "Tighten the loop" (its completion criterion already demands fast and deterministic), and turns the five-step regression-test recipe into its red-then-green criterion.

## 1.0.143

- The orient skill is deleted; its routing is in the always-loaded prompt
  mx/skills/orient is gone. The workflow block of claude/CLAUDE.md now routes every intent itself: grill what is too unclear to say what to build, prototype rival shapes, build a single one, and build when unsure; delegate the build to a worker through a ticket, with the two reasons for delegating; build without waiting for max to ratify a call, and show each landing as what was built, why, its strengths and weaknesses and the alternatives. The worker prompt carries a worker's part of it: where fog and rival shapes go, that the open calls are its own, that its report argues for the build. Orient's step rules moved to the skill that owns each step or were cut where it already said them; dispatch gained a QA section, and tracker, grilling and prototype a sentence each. A session carries 120 more words than before, a worker 44.

## 1.0.142

- Every mx skill is reworded down to the rules it carries
  A second pass over all 46 skills under mx/skills, after the pass that deleted whole sentences: this one rewrites a sentence down to its rule, taking skill text from 70,948 to about 68,580 words (3.3% less). Four whole rules are cut, each in a commit of its own that gives its reason (a second ask for prototype's shared switcher, struktogramm's standard-library note, a duplicate pointer in gh-stack, and the writing-for-agents no-ops bullet this pass contradicts). writing-for-agents' Pruning gains "The test a sentence passes to stay", with three before-and-after pairs from these skills, which is how the two passes cut. Twelve skills had nothing to gain and are unchanged. The branch was rebased twice onto a moving master; in every conflict the sentences master added or changed stand as master wrote them.

## 1.0.141

- Merge branch 'ticket/retro-runs-after-ten-merges'
  A retro now runs when it is due, checked nightly: `retro --after-merges N` starts a run once the trunks of the project's repos took N merges since its last committed run, or 14 days passed with any commit, and never more than once a calendar day or three times in seven days. A merge is a merge commit on a trunk's first-parent line, local or at origin, so branch commits count for none. The workflow retro counts the agents repo's trunk alone. `--if-active` and its activity check are removed with their only callers, and a check that skips logs why as its last line. The dotfiles' timers and list change in the same step (their branch of the same name), since either half alone breaks the nightly runs.

## 1.0.140

- Agents put pages on the hub with `container-hub open`, and a hubless session page opens with xdg-open
  The agent instructions name `container-hub open` in place of claude-browser, which dotfiles reduced to a stub (max's Q10 a). The Stop hook, which opens a session's page only where no hub answers, now hands it to xdg-open. RULES.md no longer claims the Stop hook hands links to the hub; the page lists them under "to look at". make check and make test (1150) pass on the branch, whose tree the merge result is.

## 1.0.139

- Grilling maps the solution space; the smell list names parse-don't-validate and the hidden dependency; a technique is named, never taught
  Four sentences. The grilling skill treats the options the user named as points in the solution space, never its edges, and maps the space before choosing options. The smell list's fix for needless guards opens on "parse, don't validate", and it gains Hidden Dependency: logic that reaches for the clock, the network, the disk or a child process itself, fixed by passing it in, however large the refactor. PRINCIPLES.md says a technique is named, never taught, and that a list of names is not the boundary.

## 1.0.138

- fix(retro): the page test's browser carries its run
- feat(retro): the report's page is built by script, takes max's comments, and the run's why moves to its commit
  Each retro run now builds `retro/report.html` with `mx/skills/retro/report_page.py` in place of a model-drawn page, and commits it with the report and max's comments file, `report.html.state.json`. The page opens on every entry grouped, with its area and every state it names. It derives What changed entry by entry from the report's previous committed version, and shows each entry's State across every committed version in its sheet, beside any artefact an entry's **Artefacts** field names. Comments typed in a sheet save through the container hub, and the next run reads the open ones. REPORT.md says a comment weighs as a message of max's in a session: a verdict only where it clearly rules, the newer of the two counting. The run answers each comment in its entry's History, and drops no entry carrying an unanswered one. The report loses its What changed prose: synthesize writes the why of each change to `changes.md`, which becomes the run's commit body. Every key the page answers to is declared in a `page-keys` block, which its `?` list and the hub's ctrl+alt+? list read, and its copy holds no em dash. Entries carry an **Area** written by the run.

## 1.0.137

- Merge branch 'ticket/coverage-trial-on-mx'
  `make coverage` measures the fast suite's line coverage of mx's Python, the scripts its tests start as their own processes included, and stands at 100%. Getting there added about 200 tests, most holding a refusal or a failure path, and made the code that reaches for a browser, a clock, a timeout or a model call take it as an argument (render-lint, the page cache, the struktogramm layout checker, change-summary, the plugin-update hook), so fast tests reach it with a stand-in. Dead guards and two callerless retro subcommands are deleted; transcript lines are parsed once at the boundary in scan_sessions. The testing skill gains a Coverage section and the worker's instructions name it: a change reaches its review with every line the fast suite can run, run; a line no clean, fast test reaches is answered by a refactor; an exclusion is for what the measurement cannot see.

## 1.0.136

- The turn review keeps the session's plan honest, flagging only a step the records contradict
  Each turn record's review now also reads the session's plan and sends back at most one finding where the records contradict it (a step still open that shipped, a step waiting on an answered question, an open question or running work with no step), so a stale plan is caught when it goes stale and a correct one costs nothing. max's pick (Q4 a). On this session's own history it flagged the stale plan of turn 08 and passed the current one twice; make check and make test (1008) pass on the branch, whose tree the merge result is.

## 1.0.135

- Every question and to-do card says the hour and minute it was put
  Where the transcript shows no write of a turn's record, its cards fell back to the day alone; they now take the record file's own time. Asked for by max, who ruled merging; make check, make test (1007) and the 42 browser tests pass on the branch, whose tree the merge result is.

## 1.0.134

- The session page's tasks column labels its sections and dates its cards
  The "Tasks" heading gave way to three section labels: "waiting on you" (questions and to-dos), "to look at" (artefacts) and "the agent's plan" (the session's own steps, the open circles max asked about); the count of what waits sits on the play icon. Each question's and to-do's card now says when its turn's record was written. Asked for by max, who ruled merging; make check, make test (1007) and the 42 browser tests pass on the branch, whose tree the merge result is.

## 1.0.133

- The session page in a narrow hub pane no longer leaves an empty black column
  With the tasks folded, a session page narrower than 44rem (a phone, or a narrow pane in the hub) split into a 170px column and an empty one, since the folded tasks' grid rule outranked the phone layout's single column. It is one column again. Reported by max on a screenshot; the 42 browser tests pass on the branch, whose tree the merge result is.

## 1.0.132

- The session page's log opens and closes all its steps from an icon
  The log drawer's "open all" / "close all" text became one icon (chevrons apart to open every step, together to close them), whose tooltip names it and its key, O. Asked for by max, who ruled merging. make check, make test (1007) and the 42 browser tests pass on the branch, whose tree the merge result is.

## 1.0.131

- The session page's tool-call log shows the newest step on top, with its time
  The log drawer and the tasks' box of the turn under way now list steps newest first, and each log row ends on the clock time the step started. Its columns (failed, sizes, duration, time) line up down the list, what the step acted on is cut with an ellipsis, and the verb moved into the icon's tooltip. On a narrow drawer the sizes give their room to the subject; durations past an hour read in hours.

## 1.0.130

- The session page's timeline folds to a strip, giving the turns its width
  The timeline gets a chevron in its head, and the key Q, that folds it to a strip of its controls; with the tasks folded too (q), the whole side is two thin strips and the turns take the width, which is what max asked for when the session page shares the hub with an artefact. On a narrow window the folded timeline leaves its head under the tasks, which take the column's height. A reload keeps the fold; a phone's timeline sheet does not fold.

## 1.0.129

- A bug is fixed once a run shows it, a review fix corrects or removes, and the retro's architecture lens reads what its tests lens found
  A correctness finding now names the run that shows the bug, and the branch's owner makes that run before fixing: the failing test stays as the regression test, or the lightest run that can show it stands in. A fix corrects or removes; one that would add a guard, an abstraction or a test for behaviour the spec does not name is filed as a proposed ticket, as is a bug no run shows and a module boundary. The tests reviewer answers a surviving mutation with deleted code or a sharper existing test before a new one. In the retro's lens pass the architecture lens starts once the tests lens has written its findings, and reads them.

## 1.0.128

- Comments only for outside-forced behaviour; a new test's red; the testing repertoire by name; state-diagram labels
  The agent instructions now allow a code comment or docstring only for behaviour forced from outside (a dependency, platform, vendor or protocol), with a link to its issue where one exists. Anything else has another home: a property in a test or assertion, a decision in an ADR or the commit message, a hack in a ticket. The rule replaces the style block's comment sentence, its copy in the worker prompt, and the reviewer's Narrating Comments entry. The artefact table no longer sends a leftover fact into a code comment, and a timer kept where no event exists says why in its name. A new test is seen red before it is kept. The testing skill names its repertoire (property, metamorphic, model-based and differential tests, deterministic simulation, mutation) without explaining it, and no longer rests the standard on who reads the tests. show labels a state diagram in the reader's words.

## 1.0.127

- attack-the-premise loses two lines; pstack baseline moves to e1cc031
  The skill keeps only the case it exists for, a premise the evidence contradicts. The upstream-sync baseline for pstack moves to e1cc031 with the rejections recorded in its commit (max's rulings, Q15/Q16 in the prompt-audit session).

## 1.0.126

- The session page dismisses an artefact, and folds its tasks to a slim strip
  On the session page's tasks, an artefact under "to look at" can now be dismissed, by its ✕ or `x`, instead of only marked seen: the batch tells the agent `<path>: dismissed`, it shows struck through, and choosing seen or dismissed clears the other. Folded beside the timeline, the tasks are a narrow strip of their buttons with no heading, and the count of what waits on the user sits as a superscript on the play icon. A test now guards the to-do card ids that faca732a fixed.
- fix(session-page): the live log keeps a running turn's calls when a message arrives
  The live hook no longer empties live-calls.js on a prompt that arrives before the turn ended (a message sent mid-turn, a background agent reporting back, a cross-session message, or the prompt after an Esc). The Stop hook deletes the file when a turn really ends, so a prompt that finds it continues the turn under way and keeps its calls and first prompt. Previously the drawer lost every call of the running turn until the Stop render.

## 1.0.125

- The session page opens a to-do's card from the tenth to-do on
  The timeline's row for turn N and the card of to-do AN shared the id `aN` once both numbers reached ten, so the page opened the wrong element for A10: an empty strip in place of the card. Timeline rows take the prefix `tl`. Asked for by max on a screenshot ("broken a10 window -- pls fix"); make check and make test pass on the merge result, and the session page's 42 browser tests pass on the branch. Left: a test that builds a session past ten turns and ten to-dos.

## 1.0.124

- The gh-stack skill matches upstream v0.3.0
  The vendored skill is re-copied from github/gh-stack at v0.3.0 (2a49e67) and pruned again, with the local additions put back. What it now says that the v0.1.1 copy got wrong: every worktree of a clone shares one stack catalog, so an agent in a worktree runs the same commands as in the main checkout and finds a branch held elsewhere with --print-path, where the old text sent it to `gh stack link`; pushes are atomic unless --no-atomic; the lock files sit in the common dir; checkout has a flag; the unstack recovery path has its init step. One section is local, because upstream's skill leaves the case out: what to do when GitHub moved a stack to a new base (--accept-base-change).

## 1.0.123

- The artefact table is always loaded, and orient holds the flow alone
  Where each artefact of the workflow lives (glossary, ADR, ticket, board, research, prototype, show, handoff, retro) is now a table in claude/CLAUDE.md's workflow block and, word for word, in the worker prompt; make check fails when the two differ or either holds a second table. It replaces the Durable docs paragraph and costs about 450 tokens a session. Orient loses its table and the sections that described other skills and is 1710 words of flow from intent to merge. Skills that spelled out a path name the artefact instead, and the commit-trailer rule names artefacts where it listed paths.

## 1.0.122

- Skills drop what a current model does unprompted
  Every skill under mx/skills was read whole and cut by deletion, one commit per skill: opening summaries, "read X first", worked examples of work whose steps are obvious, slogans after a rule, generic lists. Skill text goes from 74,707 to about 70,100 words. A rule that a commit shows was added after an observed failure stays unless its case is covered elsewhere; one such line was cut (tmux, a taken session name). writing-for-humans' rule 31 is rewritten, not cut: a precise technical term the reader holds is the plain word and is never paraphrased, and rules 33 and 55 agree with it. The failure behind it: a Slack draft that turned "the service is now idempotent" into a sentence of paraphrase.

## 1.0.121

- The struktogramm fixture test passes on any font set
  The full-path test that holds the checker to the original render's faults named the block the dead space sits in, which differs between the worker host's fonts and the laptop's; it now asks only that dead space is found. This unblocks the mx release max approved, whose full-path run failed on the laptop for this reason alone (219 of 220 passed).
- Skills keep their knowledge apart from the mx workflow, and the README lists them by kind
  A skill's SKILL.md now holds what is true in any chat with any model; text about this setup's machinery (tickets, the session page, dispatch, forks) is cut where another file already states it, and what is particular to a skill sits in a WORKFLOW.md beside it. Four skills keep one (show, grilling, improve-codebase-architecture, project-setup); prototype, research and testing needed none. One sentence in claude/CLAUDE.md and the worker prompt points at these files, and make check holds the two copies equal and every named WORKFLOW.md section real. The convention and its test are in writing-for-agents' SKILL-MECHANICS.md. General facts that had no home got one in orient's artefact table and tracker's board paragraph. Mermaid moves inside show, as struktogramm is, and leaves the skill listing. mx/README.md is rewritten around mx's parts, its layout and its skills in three tables.
- Struktogramm is one of show's media, repaired and importable into claude.ai
  The user's Nassi-Shneiderman skill comes into mx/skills/show/struktogramm/ as a folder complete as a skill (one SKILL.md, scripts, examples), reached by one bullet in show's Media craft and not listed by Claude Code. The renderer is rewritten so a diagram has no dead space, one line per boundary, no line through text and no word split across lines (the diagram widens instead); the case fan and the two-way branch are drawn the right way up; colours follow the reader's scheme or a host page's variables. The checker reads the painted pixels and fails the original renders on each fault. An early-exit block is new, and four optional extensions outside DIN 66261: an inputs block, a duration on a node, return and raise as kinds of exit, and a named resource on a parallel track.
- The session page's tasks show the live turn's newest steps, and the log covers the right side
  While a turn is running, the tasks column shows a box with that turn's step count and its four newest tool calls, the running one's time moving, in place of the one-line "A turn is running" notice, which only repeated the hub's "working on it" block. A click on the box opens the log on the running turn, even with another turn picked. The log drawer starts at the tasks' left edge and covers the tasks and the timeline whole at every layout, where it used to cut the tasks in half. log.js alone polls the live hook's file now, every 2 s while the page is in view. The running turn's label is "live" instead of "under way".
- Skills and reviewers ask for the fix at the cause, never the smallest fix
  Several agent instructions now ask for a fix at the cause where they asked for the smallest one. The bug-diagnosis skill says the fix goes where the wrong state is made, however far that is from where the bug showed. The workflow retro proposes the fix at the traced cause that leaves the least to keep up. The grug reviewer no longer asks for a cut-down "80/20" version, only whether something already at hand does the job. The spec reviewer counts requirements plain from what the work is for, and reports speculative generality where it reported any behaviour that was not asked for.
- Pele draws every diagram mx draws, validates or teaches
  The board's graph, the mx:mermaid validator and /mx:show move from mermaid.js to Pele 1.13.0, which reads the same Mermaid syntax. The board loads one script pinned by hash, inks its nodes from the stylesheet by status class (a scheme switch redraws nothing), and loses the colour probe, the ELK import map and the undrawn-chunk path. The validator runs Pele in Node, no browser, from a lockfile pinned by hash, and reports errors at line and column. The reasons for Pele live in mx:mermaid alone.

## 1.0.120

- feat(session-page): a change staged in another browser shows without a reload
  When the session page sits inside a container hub tab, it now picks up changes another browser makes to the staged answers without a reload: the hub tab calls its waitingChanged, and the page waits for its own pending saves, fetches the hub's copy and redraws. If the reader changes something here in the meantime, that newer change wins and goes to the other browser instead. A note the reader is typing stays as typed, though the other browser's choice on that item is still taken. Before, a second open browser held a stale copy, and its next pick wrote that copy over the first browser's picks.

## 1.0.119

- Session page cards read their recap as body text, not as a quote
  The card's recap loses its left rule and indent (page.css), so a question's or to-do's content no longer looks like a blockquote; the rule now only marks text that is actually quoted, the user's own echoed words. Checked against a rendered card before and after; make check, make test and the session page's browser tests pass.
- show: a figure in a GitHub README wears the house ink on a transparent ground
  The GitHub skin in mx/skills/show is rewritten. A figure embedded in a markdown file GitHub renders now takes the house style's ink tokens, surfaces as washes mixed with transparent, and ships as a light and a dark PNG embedded through <picture>, in place of the grey-and-orange Geist skin that covered the dark theme alone. SVG-FIGURES.md's pointer names it the default for such a figure.

## 1.0.118

- Session page's timeline links fit beside the hub's dot, and cards and artefacts open by key
  The hub puts a status dot before each timeline link, and the type icon had pushed the link into a sliver, so the icon and link are now one cell. In an open card, 1 to 9 open its links, which show their numbers. O opens an artefact in a browser tab of its own.

## 1.0.117

- Session page shows turns, tasks and timeline side by side, the tasks drawn from a plan
  The session page is three columns where they fit, each scrolling on its own: the turns, the tasks and the timeline. The tasks read what needs the user, what to look at, what is in flight and what is next, drawn from a plan file the agent keeps in the session's directory. A question clears when the plan step naming it is done. Every question put to the user is a session Q, with its ticket handle beside it. Options are marked as nobody's pick and show what each leads to, gives and costs. Question and to-do cards carry their recap and links. Artefacts open only when the user opens them, and leave when marked seen, commented on, or retired by a turn record.

## 1.0.116

- Review asks what should not exist, and the architecture scan runs without a report
  Code review's read reviewer gains a fourth pass asking what in a diff should not exist. /mx:improve-codebase-architecture stops after writing its candidates down, builds its HTML report or grills only when the user asks, and its scan, which the periodic retro inherits, also asks what could be removed whole. Its report rules become five conditions a page must meet, with the card layout and module-depth figures moved to /mx:show. /mx:bloat-audit counts superfluous tests among its deletions and points at both smell lists. test_following_draws_what_ps_prints no longer compares the seconds of an age, which ticked between its two reads under load and failed two release runs.
- Session page sizes show the token types billed differently
  A turn's size is now three token counts by how each is billed, cached input, uncached input and output, behind their own icons. A prompt is its bytes alone, and a tool call shows the bytes the model wrote, then the bytes it read. The download and upload arrows are gone, since max found them misleading on bytes.
- maybe useful, maybe not
- a bit less slop

## 1.0.115

- Session page sizes drawn as icons and counts
  Sizes on the session page are a count behind an icon, down for what the model consumed and up for what it produced, replacing text like "in ≈3 tok 10 B · out ≈17 tok 65 B". Turns show the API's exact tokens; prompts and tool calls show exact bytes. Hovering half a second opens a styled tooltip with both figures, drawn above panes that would clip it. Multi-message prompts show their count behind a messages icon.
- Session page copies any link or code on c
  On the session page the c key now copies any link or code under the pointer or any link focused with Tab, where it used to copy only file paths. A web link copies its URL, a link to a local file its path, and code its text. The "c copy" hint appears on everything copyable.
- A resumed dispatch worker keeps its round's effort
  When the dispatch tool resumes a worker, the worker now keeps the effort of its previous round instead of falling back to medium. An explicit --effort or DISPATCH_EFFORT still overrides it, and that level carries into later resumes. Fresh spawns default to medium, as do resumes of runs started before the manifest recorded effort.

## 1.0.114

- feat(house-style): the UI principles from max's steering, for anything drawn for him
  Sixteen principles mined from weeks of max's steering on dashboards, boards and hubs now live in /mx:house-style and /mx:show: habits that hold for anything drawn, rules for apps in PARTS.md (controls behave like controls, nothing moves unless the user moved it, direct controls, answer at once, keyboard first with keys shown on demand), icons for actions with styled tooltips, an "on" switch filled, labels in sentence case, and a page that opens on what it is for. The agent drives what it built the way max would before showing it, and a UI change is shown running or deployed. render-lint gains a `--narrow` flag for a narrow and a 150% zoom render, off by default because it costs more than a couple of seconds.

## 1.0.113

- feat(workflow): tickets cut by independent context, workers hand off at 400k, review is two reviewers
  Large work now stays with one worker unless a part is independent of the rest, because each split loses context and needs coordinating. A worker whose context passes 400k tokens commits a handoff and stops, and the orchestrator resumes it or starts a fresh worker from the handoff. Code review drops its four separate reviewers and light mode for two reviewers: one reads the diff for correctness, spec and standards, and one mutates code and runs the tests. Scripts using the old review options switch to `--reviewers` or `--effort`.
- fix(model-runs): a run with no result says why and never passes for an answer
  The wrapper that runs Claude and logs each call now exits 1 when Claude exits 0 without reporting a result. Before, plain text such as "Not logged in" came back as a successful answer. Log entries for runs with no result keep the last 2 KB of Claude's stdout and stderr; callers see Claude's stderr only once it has ended.

## 1.0.112

- dispatch and tracker accept rounds merged through team PRs, reset rounds, re-cut parents and no-code tickets
  Four bookkeeping bugs behind the refused accepts in helferline's 2026-11-05 batch are fixed. A merge-commit PR from the team's own `feature/<slug>`, which carries copies of the ticket's commits, now records the copy's range and lets the ticket branch go once GitHub holds each of its patches. A range a later round reset away leaves `diff:` as that round lands, while a range already on the branch the round merges into stays. A parent that ran a round of its own before it had children gets that round's agent branch merged by its accept, with its report imported first as `land` would. A ticket the user is in the loop for, with no round, is accepted as done. `merged_tip` also finds a merge from any branch ending in `/<slug>`, and `tracker set field=` drops the field.

## 1.0.111

- feat(session-page): prompts, turns and tool calls show their size; o, O and k reach every turn and step; Ctrl+Alt shows the keys
  Each prompt on the session page shows its size in bytes, its tokens on hover, and each turn and tool call shows the tokens and bytes it consumed and produced. `o` opens or closes every turn, Enter one, and `O` every step in the open log; `k` past the newest turn reaches the turn under way, so the log's "under way" and close buttons are gone. Holding Ctrl+Alt shows each control's key over it, and the controls drop their key text.

## 1.0.110

- board speed held by tests: a render asks git each question once and reads new transcripts
  Two tests at the board's `read` seam guard the 1.0.107 speed work: a git shim on PATH sees no command repeat in one render over a parent with siblings in review, and a transcript written between two renders is listed by the second. The first caught one repeat, the board's own repo-root lookup beside the tracker's memoised one, which now shares it.

## 1.0.109

- The hub box's Enter sends what the session page's review shows while it is open
  The session page now tells a hub tab whether its review of staged answers is open (waitingReviewing). The hub's box asks it on Enter: while the review is open, Enter in the box sends the batch with the box's words below it, as the review shows, instead of the words alone. The hub half is the dotfiles commit "the box's Enter sends what the session page's review shows while it is open".

## 1.0.108

- A chat turn's reply lays out like a turn record's Details, wide tables included
  On the session page, a chat turn (one that ended on a plain chat reply instead of writing a turn record) now shows `chat` in the rail where a record shows its number. The user's messages sit at the top, and the reply goes below them in the column a record's Details use, at the same size and without `overflow-wrap: anywhere`. Wide tables in a chat reply now spread past the text as they do in a record, instead of squeezing columns to a few letters a line.

## 1.0.107

- tracker board renders fast, dispatch stops waiting on it, and done subtrees leave open umbrellas
  Finished subtrees can now leave the ticket tracker while their parent ticket stays open, as long as that parent is an umbrella: no branch of its own in the code repo and no close-out review. A parent being built keeps its done children for its close-out, which reads every one. Tickets that wait on a retired one keep the edge and read it from git history as done, and a new ticket cannot reuse a retired ticket's slug. Dispatch draws the board in the background, so `review` and `accept` no longer wait on a render. Repeated read-only git calls are memoised per render, cutting 2,240 git processes to about 240, and the board reuses its markdown converters and lists transcripts once.

## 1.0.106

- feat(session-page): the review's preview follows the hub box as it is typed
  When the session page sits in a hub tab, its review of the batch now keeps up with what the user types into the hub's message box. The page exposes waitingWords(), which the hub calls on each change to the box, and redraws only the message preview, leaving the rest of the review (an open "not answered" list) alone. Before, the preview held the box's words as they stood when r opened the review, so later typing was sent unseen. The hub half is the dotfiles commit "the box tells its session page each change to its words".

## 1.0.105

- tyro-cli: a flag whose value is optional
  PATTERNS.md gains a section showing a PrimitiveConstructorSpec with nargs="*" as a flag taken alone or with one value, the help hint that hides an empty default, and the case where the flag takes the word a positional needed; SKILL.md's pointer names the branch.

## 1.0.104

- feat(workflow): the retro's top proposals of 2026-11-02 — workers cut their own diff, architecture is the user's, answers settle where they land
  Workers now trim their own branch before review, and their taste block matches the global one again. Agents ask the user before a build rests on an architecture call the user has not made, and decide everything else themselves. A question whose options look different is asked with a render of each, and a UI is shown running. On the session page, a reply line such as "Q7: a" settles its question as the user sends it, marked "answered in your message", with no record needed. A parent's accept no longer marks its tree's open questions as answered. Merges into the trunk are staged with `--no-commit`, checked, then committed with `git commit -F -` or aborted. Releases refuse, before bumping the version, when nothing under mx/ changed since the last one.

## 1.0.103

- A paged turn ends on its record, and the terminal shows its headline
  When an agent turn writes its answer to the session page, it no longer ends with a short summary in the chat, so each answer is written only once. The Stop hook's message in the terminal takes its place: it opens with the record's headline, then gives the page link and the open questions and to-dos. Send-backs from both hooks now tell the agent to end without a chat message.

## 1.0.102

- What waits on you: questions, to-dos and links to open, one card at a time, sent as one batch
  A session page's top band now holds everything waiting on the user: open questions, to-dos, and files linked since they last spoke. It shows one card at a time, with a strip of ticks that groups the cards by kind. The user answers each with a key, and the review screen sends every staged answer as one message through the hub's box; outside the hub, the review copies the batch instead. Turn records gain a `## To do` section whose items persist until a later record clears them, and an option can carry `Gives:` and `Costs:`, shown as a table that stacks in a narrow card. The chat recap no longer lists action items. The hub keeps staged answers in a file per session, so a crash loses none, counts open to-dos as needing the user, and says at its box what stays staged.
- Seams go where interaction is weak: near-decomposability and cohesion in the design skills
  codebase-design said where a seam goes is its own decision and gave no rule for it. Its glossary gains near-decomposability (Simon, The Architecture of Complexity, 1962) and cohesion, and its principles gain one: cut where interaction is weak, the traffic across a seam sparse, slow and summarised in a few values, what changes for the same reason on one side, measured by the commit history. improve-codebase-architecture's scan asks which files of two modules keep changing in the same commits, with the counts in the candidate. The Duplicated Code smell extracts only copies that change for the same reason, and says how to undo the wrong abstraction.
- Session pages open a record's show/ links from the session's own directory
  A turn record's path under show/ now resolves from the session's directory, where /mx:show puts session work's artefacts, instead of from the repo root, where it pointed at nothing: in a turn's Links, in its prose and code spans, and in what the Stop hook hands the hub. RULES.md says so. The write hook also sends back a record whose Links name a file that does not exist.
- Agents wait on the event, not the clock: a taste rule and two review smells
  claude/CLAUDE.md's taste table gains Polling | Events, with a rule beside the ladder: a process with nothing to do costs nothing, code and tests wait on the event, a clock is for what nothing can tell (a deadline on a wait that may never end, a backstop, a remote host with no push) and says which, and the minimum code is the least the system does at runtime. The code-review baselines gain Clock Where an Event Exists (SMELLS.md) and Clock-Waiting Test (TEST-SMELLS.md).

## 1.0.101

- A secret only max can type runs as one --tty job he switches to
  The tmux skill gains a section for a step that needs a password, a passphrase or a 2FA code: the whole task runs as one `job run --tty`, max switches to its pane to type only the secret, and the agent waits with a deadline and reads the pane through job, which now redacts secret-shaped tokens. claude/CLAUDE.md points at the skill in one line under "Don't ask me to do things that you could do yourself".
- Merge branch 'ticket/session-successors-read-once' into session-page/c-yaml
  When the session page tool builds a page, it finds which sessions continued from this one by reading the previous file in each neighbouring session. Reading N sessions in one process read each of those files N times; now each is read once per version of the file, checked by one stat. A file changed in the last two seconds is always read again, since a coarse filesystem clock can hide a rewrite. A network filesystem whose clock runs more than two seconds behind can still return a stale answer. 300 chained sessions: 2.96 s -> 0.57 s.

## 1.0.100

- mx: model-runs, dispatch through hosts, and the session bar naming the account it runs on
  The tool that logs each model run's cost and time is renamed from run-log to model-runs, and its log-path variable is now `MODEL_RUNS_LOG`, so it no longer shares a name with dotfiles' run-log, which shadowed it on max's PATH. Dispatch now places and lists workers through dotfiles' `hosts` command (`hosts place`, `hosts targets`) instead of worker-hosts; without it, a spawn asks for an explicit host. The auto-mode rule covers those `hosts` subcommands and its view, never `hosts unlock`. The session page names the account a session runs on, taken from `CLAUDE_ACCOUNT` where the wrapper exported one, since a profile can run on another account's token.

## 1.0.99

- The session page's tool-call log can be walked and opened from the keyboard
  The session page's tool-call drawer, which lists the steps a turn took, can now be driven from the keyboard. With it open, Tab or a click on a step moves the keys into the drawer. There, j and k walk the steps, g g and G jump to the first and last, o or Enter opens one, and O opens or closes them all. A highlight marks the current step. Tab, or a click outside, hands the keys back to the turns, where j and k move between turns as before and the log follows. The drawer's header also gains an "open all" button. Esc still closes the log in one press.

## 1.0.98


## 1.0.97

- The session page's log shows the turn under way's tool calls as they happen
  The session page's tool-call log now shows the current turn's calls as they happen; before, it showed a turn only once that turn had ended. A new async hook (live_hook.py) records each prompt, call start, result and failure in live-calls.js beside the page, and the open log reloads that file every two seconds. With no turn picked, the log shows the running turn with a pulsing dot and ticking timers; from another turn, an "under way" button returns to it. When the turn ends, the stop hook deletes the file. Subagent calls and sessions without a page are ignored. The step helpers moved to a stdlib-only steps.py so the hook runs in ~40ms.
- The session page reader parses frontmatter with libyaml, 8 times faster
  The reader now loads every record's frontmatter with PyYAML's CBaseLoader, libyaml's, where PyYAML was built with it, and BaseLoader otherwise; both give every scalar as written. The same data on all 660 records under ~/.claude*/session-pages on zephylux, 8 times faster. The container hub reads every unit's session through this reader on its first read after a start: page_says there went 4.44 s -> 2.39 s on zephylux's 287 units.

## 1.0.96

- dispatch names the machine it runs on by user@host, as it names every host
  dispatch called the machine it runs on `local`, in run records, messages and --host, while placement and every other host used user@host. One host had two names, and an `is_here` check against `id -un`@`uname -n` now stands where `= local` was compared. Run records that still say `local` are renamed the first time they are read, so runs in flight keep working. `--host local` is refused, and the message names the host to use instead.

## 1.0.95

- Rule 54 says what a headline is for: a title names its subject, a status line states where things stand
  Rule 54 of the prose catalogue now splits headlines by their job. A title is there to be found, so it names what the thing is about, never what was done to it; a status line or a report's headline says where things stand, so its verdict, finding or state is the point. Hooks, counts or bare ids where names belong, and figurative wording fail either kind. The turn review, the code review's standards axis and /mx:writing-for-humans all read the rule.
- pull references out of prompt

## 1.0.94

- wrap opens on its verdict, so the hub shows whether a session can close
  wrap's answer now opens the turn headline and the chat recap on a fixed verdict, Closable: <subject>, <what landed> or Open: <what keeps it open>, followed by three fixed Details lines (Landed, Stopped, Waits on you). The hub shows the newest headline as a session's status, so the verdict reads from a phone without opening the page. RULES.md names the headline as that status line and treats a skill-fixed opening as shape, so the turn review stops flagging it.
- Merge branch 'ticket/show-a-turns-tool-calls-on-demand'

## 1.0.93

- feat(dispatch): the spawn places its worker, and each machine caps and shares its workers
  Starting a worker no longer requires naming a machine. Without a host, the spawn goes to the machine under least CPU pressure that has a free slot and offers what the ticket needs; the orchestrator passes those needs, and the account to run on (DISPATCH_ACCOUNT from a project's .envrc, else personal), as flags. Each machine caps how many workers it runs: a spawn or resume tries the next machine, or waits and retries every minute while all are full. A time-critical ticket can ask for a larger CPU share with --cpu-weight. Workers on hosts marked isolated bypass permissions by default. Placement and slots live in dotfiles' worker-hosts --place and host-slots; the pytest process cap is gone.

## 1.0.92

- session-page: the bar names the account the session runs under
  The session page's bar now ends its left part with the Claude Code account the session runs under (personal for ~/.claude, <x> for ~/.claude-<x>), in accent text, so a glance at the page, alone or in the hub's sidebar, tells a work session from a personal one. It is read off where the session's directory sits; a directory under no account shows none. The bar's separators before the short name and the account are vertical bars.

## 1.0.91

- session-page: the Stop hook leaves the session page to the hub, and claude-browser puts pages on the hub
  Where a container hub answers, the Stop hook no longer hands the session page to claude-browser at a turn's end: the hub finds the page on disk and reloads it once rewritten, and nothing opens a hub tab any more. Without a hub the first render still opens it as a tab. The global CLAUDE.md and the session page RULES now say claude-browser puts a page on the hub rather than opening it in max's browser.

## 1.0.90

- The effort-forwarding check can fail again now that workers default to medium
  The remote-host check for DISPATCH_EFFORT forwarding sent medium, which became the worker default in b21459f1, so it could no longer tell a forwarded level from the host's fallback; it sends low now.
- Prompt audit against Opus 5.5: plain-volume instructions, workers at medium effort
  Workers that dispatch spawns now run at medium effort by default instead of high, steered by --effort alone (low for trivial tickets, high for hard reasoning or extra rigour), with no Sonnet tier; the models index in CLAUDE.md says the same. CLAUDE.md's "How you work" block, the amend rule and the defuddle line say what they said at normal volume, once, and "bd" asks for a re-derivation via /mx:sharpen instead of "think harder". Orient now says /mx:wrap is typed by the user, writing-for-agents fixes a weak word by naming what it must cover rather than by a louder one, the hypervisor's prompt stops restating its tool list, tell_session describes what happens after delivery, and the board briefing loses its 150-word cap.

## 1.0.89

- fix(tests): dispatch's tmux checks pass from a shell started before the last Home Manager switch
  Dispatch's two tmux checks that failed on zephylux now pass whatever environment runs them: the shells a check starts read no zsh config of the user's, which could put back the user's PATH and tmux socket directory and send the checks to the real claude and the user's own tmux server. All 127 full-path checks of the dispatch, session-page and board files pass.
- perf(workflow): run-log counts each run once; short claude -p runs and mechanical subagents cost less
  Resumed worker sessions are no longer counted more than once in the run log's cost reports. A resumed Claude run reports the session's running total, so the log now records each run's own cost and API time, keeps the totals alongside, and reads older lines the same way when reporting; on the real log workers fall from $11,281 to $6,069 for Sep 27 - Oct 23, which matches their transcripts. The code reviewers, the change summarizer and the turn reviewer now write their prompt cache at the 5-minute rate, 1.25x input instead of 2x: a reviewer's calls come seconds apart and every one of these runs ends within minutes. The retro's readers, its report builder and the /mx:show artifact builders now run at medium effort instead of inheriting the session's high.

## 1.0.88

- feat(retro,triage): read max's TODO files as context
  The retro and triage skills now read the TODO files at the root of each repo, where max jots quick thoughts and which are mostly untracked by git. A retro run copies every file named TODO or todos (any case, any extension) as it stands at collect time. Its stages treat these as context: they steer which code the lens pass reads and get quoted as his notes, but never count as his verdict on a finding. Triage uses them as context and never files tickets from them. It puts stale lines to the user as one call before cutting any, because a cut in an untracked file cannot be undone.

## 1.0.87

- feat(workflow): merges into the trunk open with change-summary's paragraph, and /mx:changelog writes from it
  Merges into the trunk open their body with a paragraph on what the whole branch changed, drafted by `change-summary` from the three-dot diff and corrected by the agent. `/mx:changelog` reads the trunk's first-parent history and writes each branch's entries from that paragraph, reading a branch's own commits only where the paragraph leaves a change unclear. `change-summary`'s prompt describes a set of changes rather than assuming a pull request.
- Agent sessions from any device: session records outside every checkout, two main checkouts kept in step
  The agents side of the dotfiles tree agent-sessions-from-any-device. A running session's page records live under the account (~/.claude*/session-pages/<id>/) and are committed into the agent repo as the session ends, so a checkout synced between two machines never carries another session's half-written files. `tracker sync` and the hooks `tracker hook` installs push the agent repo's main checkout after every commit, merging what the other machine pushed first; a tracker write during a stopped merge is staged and goes in with its resolution. The Stop hook finds the container hub on its unix socket.

## 1.0.86

- docs(dispatch): each comment in the dispatch scripts says what its code does
- test(dispatch): the scripts' text functions, remote failures and the zsh quoting under test

## 1.0.85

- feat(tracker): land takes a round whole, and every tracker write commits

## 1.0.84

- feat(wrap): /mx:wrap checks a session for what is left, then cleans it up to close
- fix(tests): flaky checks wait on what they check, and dispatch fixes a flaky check at once
- fix(code-review): review writes its reports outside every working tree
- test(render-lint): the board-row collision page becomes two fixtures
- Revert "test(render-lint): the board-row collision page becomes two fixtures"
- test(render-lint): the board-row collision page becomes two fixtures

## 1.0.83

- docs(dispatch): the worker contract's scratch sentence moved beside the listed-repo rule
- feat(workflow): project instructions live in AGENTS.md, landed again on max's word
- docs(dispatch): the worker contract calls ignored files in a worktree scratch

## 1.0.82

- better safe than sorry
- feat(dispatch): every round reads its ticket from a context staged for it
- revert: hold agents-md-instead-of-claude-md back from the release
- feat(session-page): session-page prints where the next record goes, and session.md is its title alone
- feat(dispatch): the probe retires the run of every done or untracked ticket whose work merged
- feat(tracker): check refuses a session turn a ticket cites without quoting it
- refactor(board): the page is a module of its own and the layout probes are scripts
- fix(board): the layout check fails on any text a box cuts that its own .clip did not, and render-lint names every box that cuts
- fix(skills): mermaid and code-review load in claude -p in the default permission mode
- feat(dispatch): a worker reviews its branch once per ticket
- chore(figures): ticket-life's figure record matches its HTML on master
- feat(figures): make check fails on a README image whose sources changed since its render
- feat(code-review): review says which reviewer died and why, and names the fixed point's order
- fix(dispatch): dispatch-ctl --help back within its 400-word budget after two accepted builds
- fix(dispatch): cleanup refuses over work no spawn put in the ticket worktree
- fix(dispatch): the runner resumes a worker that stops early, and the prompt says how to wait
- feat(triage): the agent applies the bookkeeping and puts only design calls to the user
- feat(prototype): variants offered for a pick differ at rest and are each whole, with no fixed count
- test(board): the demo tracker carries a question cut at the copy cap
- fix(session-page): a block under a question's options is refused and pointed at Details
- fix(board): proposed rows ask for a triage, copy-all counts what is on show, the graph name shows whole, the keep-alive says what it guards
- fix(dispatch): a host's stale git remote is repointed or refused, and a spawn names its setup's source
- fix(dispatch): DISPATCH_EFFORT reaches the worker on every host
- feat(workflow): project instructions live in AGENTS.md, which Claude Code and Codex both load

## 1.0.81

- feat(workflow): fewer workflow concepts: no hinge, no loose work, no gate, debrief or review session; trunk; qualified, linked tags
- feat(tracker): the hinge retired; no child ticket is ruled alone

## 1.0.80

- feat(session-page): the line under a turn names each open question by its headline, and the recap stops listing them

## 1.0.79

- feat(mx): /mx:pickup starts a session from a handoff's path

## 1.0.78

- "Brief" means a ticket's, and what an agent is handed is its prompt

## 1.0.77

- The retro proposes auto mode entries in both directions, checked by the critique
- A tracker's first retro reads eight weeks back, set by --first-weeks
- pstack's benchmark-checklist and attack-the-premise join mx, and the agents repo is MIT

## 1.0.76

- The board watcher's test counts the cadence from the run's own clock
- One retro per tracker, its sessions read for max's corrections and their cause

## 1.0.75

- proposed tickets are more general; codebase arch report has more creative freedom
- bloat begone

## 1.0.74

- Session page drops its brief; grilling shows a ticket's brief as it moves

## 1.0.73

- /mx:sharpen replaces /mx:expert and wf, and is the one home of grilling's expert bar
- fix(house-style): code comments recede, quotes match, ALL_CAPS names stay plain

## 1.0.72

- feat(session-page): turns and whole sessions copy as their markdown
- feat(house-style): Flexoki at half chroma as the house's colour source, and a darker night ground

## 1.0.71

- fix(session-page): local slash commands are no longer shown as something the user said

## 1.0.70

- pstack takeaways: uv and fd rules cut, /mx:transcript deleted, agent-contributor scan, growing figures in show

## 1.0.69

- fix(session-page): the open question keeps room to be read in a crowded questions band

## 1.0.68

- feat(handoff): a session's first context checkpoint is at 500k

## 1.0.67

- feat(session-page): a wider text column, centred in a wide pane, with tables that spread past it instead of wrapping

## 1.0.66

- feat(session-page): c copies the path under the pointer, as the turn shows it

## 1.0.65

- feat(retro): a repo planned from another project's tracker gets its repo retro there
- docs(github): change-summary drafts the PR's opening, the agent adapts it

## 1.0.64

- feat(session-page): a copy button in each code block's top right corner

## 1.0.63

- feat(retro): a weekly retro per repo keeps one living report, and the workflow retro reads every session
- docs(readme): the workflow map, a ticket's life and the story page, in the house style at mx 1.0.62

## 1.0.62

- fix(dispatch): dispatch --help back within its word budget
- feat(dispatch): ps puts running workers first and folds exited ones to fit the screen

## 1.0.61

- feat(session-page): the page's top, timeline and copy redesigned, and the turns' end times the hub reads

## 1.0.60

- fix(session-page): clickable links, and a reload that follows a new turn when you were caught up

## 1.0.59

- feat(tracker): proposed tickets wait off the frontier for a triage the user starts

## 1.0.58

- docs(git): commit subjects are conventional commits, the outcome sentence opens the body

## 1.0.57

- feat(grilling): blind questions for taste decisions, rendered by blind-test

## 1.0.56

- house-style: a quieter night accent, centred button labels, a muted select arrow
- house-style: five series colours for a chart with three or more series
- dispatch ps --follow: one ssh login per host for as long as it follows
- board: the watcher restarts on new code, says a failing pass once, and marks an open board stale
- tracker: the Board briefing hands its prompt to claude on stdin

## 1.0.55

- mx: a session moved to a newer mx hears what changed, from a changelog each release writes

