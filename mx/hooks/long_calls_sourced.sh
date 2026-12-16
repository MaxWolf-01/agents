# Sourced, by a shell call long_calls.py rewrote, so that a `cd` in the command carries to the next call as it does
# run in place. $1 is the job's name, $2 the command as the agent wrote it, run by the shell sourcing this.
set -- "$1" "$2" "$(mktemp)" "${BASH_SOURCE[0]:-${(%):-%x}}"
# A call that comes back still running takes $3 away, so the command, ending later, leaves no file behind.
job call "$1" --within 30 --as "$2" -- "${4%/*}/in_place" "${ZSH_NAME:-bash}" "$3" "$2"
set -- $? "$3"
[ -s "$2" ] && cd "$(cat "$2")"
rm -f "$2"
return "$1"
