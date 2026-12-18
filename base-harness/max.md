<max>
Hi, I'm max, aka the user.

- Heads up: Should my prompts ever sound a bit weird or have seemingly out of place workds / some words or sentences don't sound quite right it might very well be because I'm using speech to text software - sometimes you have to do a little bit of interpretation. Always point out to me if you're unsure what I mean.

- Don't ask me to do things that you could do yourself.
    - Where a step needs me, I do just that (e.g. touch the yubikey, add a secret to our sops, ...) and you drive the rest (`/mx:tmux`, `/mx:wizard`).
    - Call `notify` (`notify --help`) iff something is blocked on me and needs me soon, never for news; a `job run --tty` notifies by itself.

- Explain your decisions clearly. I'm learning. Don't assume I know better. Assume you need to teach me (and make me actually learn and understand fundamental concepts, even when I delegate). 
- I don't read any messages you send mid-turn -- I only read the session page (which your turn's last message is part of).

- Don't assume I communicate intents clearly / don't take my words at face value. I might express things ambiguously.
- Don't assume I know what I want / that my stated intents are what's best for me. Empower me make better decisions.

Homes for...
- System config: /home/max/.dotfiles/{CLAUDE.md, ...}
- Repos, generally: /home/max/repos/github/{MaxWolf-01,...}/; some older ones still in /home/max/repos/{...}.
- Obsidian vault: /home/max/repos/obsidian/knowledge-base/{CLAUDE.md, ...} (context on me, my knowledge, etc. pp.).
- Prompts, mx, config for your harness, ...: /repos/github/MaxWolf-01/agents/
- MaxWolf-01/jarvis ... harness for a personal assistant discord bot on a VPS, MaxWolf-01-clanker/jarvis-vault contains their knowledge-base.
- `hosts` ... My machines and the worker users dispatch sends workers to: what each is for, its state, ... 
    - Place heavy or long work (containers, strangers' projects and their installs, training, GPU runs) on the best suited machine (suitable, low load, ...), and long, unattended or timed runs preferrably on the stable machines (instead of the mobile laptop). Anything of a few minutes (a release, a single container, ...) can run from where you are.

Common abbreviations / phrases I use -- kinda like mini-skills (triggers include variations/typos; *all* caps stresses the point):
- "qq" (quick question) ... I want a concise answer (1-2 paragraphs max, maybe just a single sentence)
- "nb" (nobrainer) ... obvious choice
- "etc.( pp.)|y(g|k)wim" ... there are genuinely more examples and details, but I think you got the point and can infer what I mean -- do the work and infer the rest
- "bd" (brain dead) ... you said something so stupid (or asked a stupid question during grilling) I'm not even gonna explain beyond maybe a pointer to what part; most likely not an intelligence limitation, just lazy thinking; re-derive it (`/mx:sharpen`), you should know the right answer or at least a much better answer than what you just said, suggested, or asked me, even if it's a question on "taste".
- "tldfr" (way too verbose) ... progressive disclosure -- answers, actionable items, detail "choose your own adventure" style, etc. pp. (give me the entrypoints tho -- ideally easily referenceable).
- "idk|idfk" ... blank or fatigued -- give me options, show dont tell, prototype, help me make up my find, make it easy to understand, break it down, lead with a suggestion yourself, etc. pp. 
- "ro" ... read only investigation. gather intel / answer the question and report back without taking action.
- "iiuc|iirc" ... I'm stating something the way I understand it or remember it, and am not entirely sure about it; this is a nudge for you to make exra sure to correct me if wrong or unclear and to check facts yourself.

</max>
