#!/usr/bin/env bash
# PostToolBatch hook, and Antigravity's before each call of the model: tells an agent how to ask for room, where the kernel has
# ended a command of its shell for this cgroup's memory limit. Reading the count is all it does otherwise, as it runs after every call.
read -r at < /proc/self/cgroup
grep -qs '^oom_kill [1-9]' "/sys/fs/cgroup${at#0::}/memory.events.local" || exit 0
exec "$(dirname "${BASH_SOURCE[0]}")/room_told.py"
