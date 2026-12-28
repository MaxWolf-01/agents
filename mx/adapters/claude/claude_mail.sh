#!/usr/bin/env bash
# Fast path for Claude Code PostToolUse and PostToolUseFailure: exit in pure bash unless unread mail waits for this session.
set -euo pipefail

state="${XDG_STATE_HOME:-$HOME/.local/state}/mx"
mail="$state/mail"
[ -d "$mail" ] && [ ! -e "$mail/stopped" ] || exit 0

shopt -s nullglob
any=("$mail"/*/*.json)
(( ${#any[@]} )) || exit 0

# Read fd 0 directly: Node/Bun passes a socketpair for hook stdin, where opening /dev/stdin returns ENXIO on Linux.
IFS= read -r -d '' payload || true
[[ $payload =~ (^|[^\\])\"session_id\"[[:space:]]*:[[:space:]]*\"([^\"\\]+)\" ]] || exit 0
ctx=${BASH_REMATCH[2]}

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

follow "$ctx"
canon=$REPLY

has_mail=0
for dir in "$mail"/*/; do
    dir=${dir%/}
    name=${dir##*/}
    files=("$dir"/*.json)
    (( ${#files[@]} )) || continue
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
exec "$here/../../hooks/record_hook.py" --mail-only <<<"$payload"
