---
name: tmux
description: "Run commands in tmux whenever they might not come back on their own, are worth watching mid-run, or are interactive (sudo prompts, REPLs), locally or on a remote host. Always reach for this instead of a fire-and-forget Bash call in those cases, and before writing any loop or background command that waits for something to finish."
---

# tmux

Run a command in tmux rather than as a blocking Bash call when it might not come back on its own, when its output is worth watching, or when it is interactive. A command that exits or fails on its own, `git status` or `cat`, stays plain Bash.

How long you expect it to take is the wrong test: this exists for the command you thought would take a minute that hangs on a prompt or a dead network.

## Anything you will wait on: `job`

`job --help` is the manual: run it before your first job. Where `job` is not found, install https://raw.githubusercontent.com/MaxWolf-01/dotfiles/master/bin/job into a directory on PATH, executable, and `claude-pane` from beside it in the same directory, which types its messages.

In a main session that runs in a tmux pane a job you start messages you there when it ends (`job --help`, Messages), and that message is the wait: a job, a shell call that came back as one or one you started with `job run`, needs no other. A subagent's job messages its parent's pane, and a `-p` session takes nothing typed, so these wait as below. Elsewhere, run `job wait` as a background task of your session, so its exit wakes you; a foreground call is cut off by the tool's own timeout, whatever `--deadline` says. Where nothing run in the background can wake you, wait in the foreground with a `--deadline` inside any timeout the tool has, and wait again until the job has ended: a wait that ends leaves the job running.

## A secret only the user can type

A password, a passphrase, a 2FA code: the user types that one thing, and you drive the rest. Run the whole task as one job with `--tty`, every step that needs the unlocked state inside its command, since an unlock in one command does not reach the next. Give the user the line that takes them to its pane (`tmux switch-client -t job-<name>` from inside tmux, the attach command otherwise), and `job wait` it with a `--deadline`. What `job` prints from the pane has secret-shaped tokens redacted; read the pane only through it.

## A pane you drive yourself

A REPL, a wizard, a sudo prompt, an app you poke at while watching it. Nothing here ends, so `job` has nothing to wait on.

- One session per job, named for the activity: `tmux new-session -d -s <activity>`.
- Kill only what you created: `tmux kill-session -t <name>`. Never `kill-server`; that server holds the user's shells, editors and every other agent. A throwaway server for a test gets its own socket, `tmux -L <label> ...`, and dies with `tmux -L <label> kill-server`. Inside a pane `$TMUX` already names the socket and beats `TMUX_TMPDIR`.
- Send: `tmux send-keys -t <session> -l 'command'`, then `tmux send-keys -t <session> Enter`.
- Read: `tmux capture-pane -p -J -t <session> -S -50`.
- Poll before you type: `timeout 30 sh -c 'until tmux capture-pane -p -J -t <session> | grep -qF -- "<prompt>"; do sleep 0.5; done'` returns once the prompt is on screen and exits 124 when it never came. Racing it sends input into nothing.

## Remote

Quote the whole tmux command so spaces survive the remote shell, one command per ssh call. A chained remote command that starts the tmux server holds the call open until it times out.

```
ssh host "tmux send-keys -t <session> -l 'command'"
ssh host "tmux send-keys -t <session> Enter"
ssh host "tmux capture-pane -p -J -t <session> -S -50"
```

Wait on a remote job with `job` on that host, read over ssh. Never `tmux wait-for`. Suspend the laptop and the ssh call dies while the remote waiter lives on, the signal wakes that orphan, and the next waiter on the channel hears nothing. `-o ServerAliveInterval=15 -o ServerAliveCountMax=2` collapses dead connections fast.

## Attaching

Give the user the command, not the session name: `tmux attach -t job-<name>`, `tmux attach -t <session>` for a pane you made yourself, or `ssh host -t "tmux attach -t <session>"` for either on a remote host.
