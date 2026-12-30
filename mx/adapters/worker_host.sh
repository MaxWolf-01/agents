# What an adapter's `<adapter>_worker.sh` reads of the host. Sourced beside it, by dispatch-ctl for a spawn and by `hosts` for
# each machine it asks.

# A host whose record says isolated: true is itself the boundary around its worker.
isolated=
[ "$(sed -n '2,/^---$/s/^isolated: *//p' "$HOME/HOST.md" 2> /dev/null | head -1)" != true ] || isolated=1
