#!/bin/sh
# Hand agy_message.py the calls that may message another session. Antigravity waits for a hook, and a shell lets every
# other command through before Python would have started.
given=$(cat)
case $given in
    *send_message* | *agentapi*) printf %s "$given" | ./adapters/agy/agy_message.py ;;
esac
