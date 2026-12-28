#!/bin/sh
# Run the live hook in a child that Antigravity, which waits for a hook, does not wait for. A shell reads the event
# before Python has started, since Antigravity also waits until its whole payload is taken.
exec setsid --fork sh -c 'given=$(cat); printf %s "$given" | ./skills/session-page/live_hook.py' >/dev/null 2>&1
