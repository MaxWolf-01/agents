#!/usr/bin/env bash
# Fast path for Claude Code PostToolUse and PostToolUseFailure: exit in pure bash unless unread mail waits for this session.
set -euo pipefail

state="${XDG_STATE_HOME:-$HOME/.local/state}/mx"
mail="$state/mail"
[ -d "$mail" ] && [ ! -e "$mail/stopped" ] || exit 0

shopt -s nullglob
any=("$mail"/*/*.json)
(( ${#any[@]} )) || exit 0

# Read fd 0 directly (Node/Bun passes a socketpair, where /dev/stdin returns ENXIO on Linux), bounded to 4096 chars so
# a large tool response never reads byte-by-byte through bash; fall back to `cat` only if `session_id` is further in.
IFS= read -r -N 4096 head || true
sid_re='(^|[^\\])"session_id"[[:space:]]*:[[:space:]]*"([^"\\]+)"'
rest_read=0
if [[ $head =~ $sid_re ]]; then
    ctx=${BASH_REMATCH[2]}
else
    rest=$(cat; printf x)
    head+=${rest%x}
    rest_read=1
    [[ $head =~ $sid_re ]] || exit 0
    ctx=${BASH_REMATCH[2]}
fi

ids="$state/sessions/ids"
id_re='^[fkmrtwxy][fkmrtwxy24679]{15}$'
follow() {
    local cur=$1 next hops=0
    while (( hops < 16 )) && [[ $cur != */* && $cur != . && $cur != .. ]] && [ -f "$ids/$cur" ]; do
        next=$(<"$ids/$cur") 2>/dev/null || break
        [[ $next =~ $id_re ]] || break
        [ "$next" != "$cur" ] || break
        cur=$next
        (( ++hops ))
    done
    REPLY=$cur
}

# No step brings a letter, which waits until the session opens it. A `"` within a JSON string is escaped, so no body holds this.
letters_alone() {
    local file
    for file; do
        [[ $(<"$file") =~ \"letter\":\ ?true ]] || return 1
    done
}

follow "$ctx"
canon=$REPLY

has_mail=0
for dir in "$mail"/*/; do
    dir=${dir%/}
    name=${dir##*/}
    files=("$dir"/*.json)
    (( ${#files[@]} )) || continue
    letters_alone "${files[@]}" 2>/dev/null && continue
    if [ "$name" = "$canon" ] || [ "$name" = "$ctx" ]; then
        has_mail=1
        break
    fi
    follow "$name"
    if [ "$REPLY" = "$canon" ]; then
        has_mail=1
        break
    fi
done
(( has_mail )) || exit 0

here=${BASH_SOURCE[0]}
[[ $here == */* ]] && here=${here%/*} || here=.
if (( rest_read )); then
    exec "$here/../../hooks/record_hook.py" --mail-only <<<"$head"
fi
{ printf '%s' "$head"; cat; } | "$here/../../hooks/record_hook.py" --mail-only
