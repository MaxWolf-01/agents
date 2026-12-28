#!/bin/sh
# agy's `statusLine` command: mx draws the line and, beside it, notes what the session is doing, which no hook of agy's
# says of a cancelled turn or an open prompt.
adapters=$(dirname "$(readlink -f "$0")")/../mx/adapters
payload=$(cat)
printf '%s' "$payload" | "$adapters/agy/agy_registry.py" 2>/dev/null &
printf '%s' "$payload" | "$adapters/status-line"
wait
