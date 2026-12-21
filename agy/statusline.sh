#!/usr/bin/env bash
# Antigravity CLI (agy) status line: reads the session JSON on stdin, prints two rows,
# and caches the raw payload in ~/.cache/agy-statusline/.
#   row 1: session id │ [host] user in dir with model (effort) │ git │ session duration
#   row 2: mode │ ctx bar │ gemini quota │ claude/3p quota
input=$(cat)
now=$(date +%s)
D='\e[90m' N='\e[0m'

# \x1f separates the fields: a tab would collapse an empty field, like a missing effort.
IFS=$'\x1f' read -r sid model effort mode cwd tp ctx_pct ctx_tokens < <(jq -r '[
  (.conversation_id // .session_id // ""),
  (.model.display_name // .model.id // ""),
  (.model.effort // .effort.level // ""),
  (.cycle_mode // .permission_mode // .mode // ""),
  (.workspace.current_dir // .workspace.project_dir // .cwd // ""),
  (.transcript_path // ""),
  (.context_window.used_percentage // 0 | floor),
  (
    (
      (.context_window.current_usage.input_tokens // 0) +
      (.context_window.current_usage.cache_read_input_tokens // 0) +
      (.context_window.current_usage.cache_creation_input_tokens // 0)
    ) as $cur
    | if $cur > 0 then $cur else (.context_window.total_input_tokens // 0) end
  )
] | map(tostring) | join("\u001f")' <<<"$input")

dir=${cwd##*/}
[ -n "$dir" ] || dir=$(basename "$PWD")

# Cache raw stdin payload for inspection / tooling. Failures stay silent.
save_input() {
  local key=${sid:-latest}
  local cache_dir=$HOME/.cache/agy-statusline tmp
  mkdir -p "$cache_dir" || return
  tmp=$(mktemp "$cache_dir/.tmp.XXXXXX") || return
  if jq --argjson at "$now" '. + {written_at: $at}' <<<"$input" >"$tmp"; then
    mv -f "$tmp" "$cache_dir/$key.json"
  else
    rm -f "$tmp"
  fi
  find "$cache_dir" -maxdepth 1 \( -name '*.json' -o -name '.tmp.*' \) -mtime +7 -delete
}
save_input 2>/dev/null

# Tells mx what the session is doing, which no hook of agy's says of a cancelled turn or an open prompt.
"$(dirname "$(readlink -f "$0")")/../mx/adapters/agy/agy_registry.py" <<<"$input" 2>/dev/null

# Fallback transcript path if the payload's path doesn't exist (agy reports ~/.gemini/antigravity/
# even when the CLI writes under ~/.gemini/antigravity-cli/).
if [ ! -f "$tp" ] && [ -n "$sid" ]; then
  candidate="$HOME/.gemini/antigravity-cli/brain/$sid/.system_generated/logs/transcript.jsonl"
  [ -f "$candidate" ] && tp=$candidate
fi

# Wall time from the transcript's first to last timestamped entry.
duration() {
  [ -f "$tp" ] || return
  local t1 t2 ts1 ts2 s
  t1=$(grep -m1 -E '"(created_at|timestamp)":"' "$tp" | jq -r '.created_at // .timestamp // empty' 2>/dev/null)
  t2=$(tail -50 "$tp" | grep -E '"(created_at|timestamp)":"' | tail -1 | jq -r '.created_at // .timestamp // empty' 2>/dev/null)
  [ -n "$t1" ] && [ -n "$t2" ] || return
  ts1=$(date -d "$t1" +%s 2>/dev/null) || return
  ts2=$(date -d "$t2" +%s 2>/dev/null) || return
  s=$((ts2 - ts1))
  ((s < 0)) && return
  if ((s >= 3600)); then echo "$((s / 3600))h$((s % 3600 / 60))m"
  elif ((s >= 60)); then echo "$((s / 60))m"
  else echo "<1m"; fi
}

# Branch, ahead/behind upstream, and staged/modified/untracked counts.
git_info() {
  local git_dir=${cwd:-$PWD}
  [ -d "$git_dir" ] || git_dir=$PWD
  local branch ab ahead behind div="" status counts=""
  branch=$(git -C "$git_dir" --no-optional-locks branch --show-current 2>/dev/null)
  [ -n "$branch" ] || return
  local out=$branch
  if ab=$(git -C "$git_dir" --no-optional-locks rev-list --left-right --count '@{u}...HEAD' 2>/dev/null); then
    read -r behind ahead <<<"$ab"
    ((ahead > 0)) && div="↑$ahead"
    ((behind > 0)) && div+="↓$behind"
    [ -n "$div" ] && out+=" $div"
  fi
  status=$(git -C "$git_dir" --no-optional-locks status --porcelain 2>/dev/null)
  if [ -n "$status" ]; then
    local staged modified untracked
    staged=$(grep -c '^[MADRC]' <<<"$status")
    modified=$(grep -c '^.[MD]' <<<"$status")
    untracked=$(grep -c '^??' <<<"$status")
    ((staged > 0)) && counts="+$staged"
    ((modified > 0)) && counts+="${counts:+ }~$modified"
    ((untracked > 0)) && counts+="${counts:+ }?$untracked"
    [ -n "$counts" ] && out+=" $counts"
  fi
  echo "$out"
}

# Six-cell line bar in half-cell steps: ━ used, ╸ half, ─ left.
bar() {
  local pct=$1 colour=$2 halves full i out
  ((pct < 0)) && pct=0
  ((pct > 100)) && pct=100
  halves=$(( (pct * 12 + 50) / 100 )); ((halves > 12)) && halves=12
  full=$((halves / 2))
  out=$colour
  for ((i = 0; i < full; i++)); do out+="━"; done
  ((halves % 2)) && { out+="╸"; full=$((full + 1)); }
  out+=$D
  for ((i = full; i < 6; i++)); do out+="─"; done
  printf '%b' "$out$N"
}

pct_colour() {
  local pct=$1
  if ((pct < 50)); then printf '\e[32m'
  elif ((pct < 75)); then printf '\e[33m'
  else printf '\e[31m'; fi
}

# Colour by pace: green while usage trails the share of the window already elapsed.
pace_colour() {
  local used=$1 reset_in=$2 window=$3 elapsed
  elapsed=$(( (window - reset_in) * 100 / window ))
  if ((used <= elapsed)); then printf '\e[32m'
  elif ((used <= elapsed + 15)); then printf '\e[33m'
  else printf '\e[31m'; fi
}

fmt_seconds() {
  local s=$1
  ((s < 0)) && s=0
  if ((s >= 86400)); then echo "$((s / 86400))d"
  elif ((s >= 3600)); then echo "$((s / 3600))h"
  else echo "$((s / 60))m"; fi
}

tokens() {
  if (($1 >= 1000000)); then awk -v t="$1" 'BEGIN { printf "%.1fM", t / 1e6 }'
  elif (($1 >= 1000)); then echo "$(($1 / 1000))k"
  else echo "$1"; fi
}

# Row 1
[ -n "$sid" ] && printf "$D%s │$N " "$sid"
printf "\e[36m[\e[37m%s\e[36m]$N \e[37m%s$N \e[32min$N \e[33;1m%s$N" \
  "$(hostname -s)" "$(whoami)" "$dir"
if [ -n "$model" ]; then
  printf " \e[32mwith$N \e[36m%s$N" "$model"
  # Avoid duplicating effort if display_name already carries "(High)", etc.
  if [ -n "$effort" ] && [[ "${model,,}" != *"(${effort,,})"* ]]; then
    printf " $D(%s)$N" "$effort"
  fi
fi
g=$(git_info); [ -n "$g" ] && printf " $D│$N \e[35m%s$N" "$g"
d=$(duration); [ -n "$d" ] && printf " $D│$N \e[37m%s$N" "$d"
echo

# Render a single quota bucket (label + bar + optional reset countdown).
render_bucket() {
  local label=$1 used_pct=$2 reset_in=$3 window=$4 qc
  if ((window > 0 && reset_in > 0 && reset_in <= window)); then
    qc=$(pace_colour "$used_pct" "$reset_in" "$window")
  else
    qc=$(pct_colour "$used_pct")
  fi
  printf "${D}%s$N $(bar "$used_pct" "$qc")" "$label"
  ((reset_in > 0)) && printf " $D↻%s$N" "$(fmt_seconds "$reset_in")"
}

# Render a named quota group (e.g. "gemini" for gemini-*, "claude" for 3p-*).
render_quota_group() {
  local title=$1 title_colour=$2 prefix=$3
  local printed=0 bucket used_pct reset_in label window
  while IFS=$'\x1f' read -r bucket used_pct reset_in; do
    [ -n "$bucket" ] || continue
    if ((printed == 0)); then
      printf " $D│$N %b%s$N " "$title_colour" "$title"
      printed=1
    else
      printf "  "
    fi
    label=${bucket#"$prefix"}
    window=0
    case "$bucket" in
      *5h*)     label="5h"; window=18000 ;;
      *weekly*) label="wk"; window=604800 ;;
    esac
    render_bucket "$label" "$used_pct" "$reset_in" "$window"
  done < <(jq -r --arg p "$prefix" '
    (.quota // {}) | to_entries
    | map(select((.key | startswith($p)) and (.value | type) == "object" and (.value.disabled // false) != true and .value.remaining_fraction != null))
    | sort_by(if (.key | test("5h")) then 0 elif (.key | test("weekly")) then 1 else 2 end)
    | .[]
    | [
        .key,
        (((1 - .value.remaining_fraction) * 100) | round),
        (.value.reset_in_seconds // -1 | floor)
      ]
    | map(tostring) | join("\u001f")
  ' <<<"$input" 2>/dev/null)
}

mode_colour() {
  case "${1,,}" in
    default)                      printf '\e[90m' ;;
    plan)                         printf '\e[36m' ;;
    accept-edits|acceptedits)     printf '\e[33m' ;;
    auto)                         printf '\e[32m' ;;
    *bypass*|*skip*|*yolo*|*danger*|turbo) printf '\e[31;1m' ;;
    *)                            printf '\e[37m' ;;
  esac
}

# Row 2: mode │ context window │ gemini quota (left) │ claude / 3p quota (right)
if [ -n "$mode" ]; then
  printf "%b%s$N $D│$N " "$(mode_colour "$mode")" "$mode"
fi
c=$(pct_colour "$ctx_pct")
if ((ctx_tokens > 0)); then
  printf "${D}ctx$N $(bar "$ctx_pct" "$c") $D%s%% %s$N" "$ctx_pct" "$(tokens "$ctx_tokens")"
else
  printf "${D}ctx$N $(bar "$ctx_pct" "$c") $D%s%%$N" "$ctx_pct"
fi

render_quota_group "gemini" '\e[36m' "gemini-"
render_quota_group "claude" '\e[35m' "3p-"

# Any other non-gemini / non-3p quota buckets
while IFS=$'\x1f' read -r bucket used_pct reset_in; do
  [ -n "$bucket" ] || continue
  printf " $D│$N "
  render_bucket "$bucket" "$used_pct" "$reset_in" 0
done < <(jq -r '
  (.quota // {}) | to_entries[]
  | select((.key | startswith("gemini-") | not) and (.key | startswith("3p-") | not))
  | select((.value | type) == "object" and (.value.disabled // false) != true and .value.remaining_fraction != null)
  | [
      .key,
      (((1 - .value.remaining_fraction) * 100) | round),
      (.value.reset_in_seconds // -1 | floor)
    ]
  | map(tostring) | join("\u001f")
' <<<"$input" 2>/dev/null)
echo
