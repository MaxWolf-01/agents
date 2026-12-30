# Run on another machine by bash before what is asked of it: finds that machine's `job`, and marks on both outputs where the login's own words end.
# A shell that ssh starts for one command may lack the user's own PATH. Where a home is still locked after a boot, the login lands outside it.
PATH="$PATH:$HOME/.local/bin:$HOME/.nix-profile/bin:/etc/profiles/per-user/$(id -un)/bin:/run/current-system/sw/bin"
[ -d "$HOME" ] || { echo "its home is not there, as while it is locked" >&2; exit 1; }
PATH="$PATH:$(ls -dv "$HOME"/.claude/plugins/cache/*/mx/*/bin 2>/dev/null | tail -n 1)"
job=$(type -P job) || { echo "it has no job command" >&2; exit 1; }
PATH="$PATH:$(dirname "$(readlink -f "$job")")"  # where mx's session-message is, which it asks
jobs=$HOME/.local/state/jobs
echo 'job answers' >&2
echo 'job answers'
