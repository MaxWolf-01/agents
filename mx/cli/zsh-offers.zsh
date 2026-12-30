#!/usr/bin/env zsh
# Prints what zsh offers when Tab is pressed after a command line, one candidate per
# line, and any variable a completion function prints over the prompt: an interactive zsh on a pty, with the completion functions of a directory loaded.
# Usage: zsh-offers.zsh FPATH_DIR 'hosts pl'
zmodload zsh/zpty
home=$(mktemp -d)
trap 'rm -rf $home' EXIT
cat > $home/.zshrc <<RC
PS1='<PROMPT>'
fpath=($1 \$fpath)
autoload -Uz compinit; compinit -u -d /dev/null
compadd() {
  # A call that fills an array (-O, -A, -D) is a helper asking; the others add candidates.
  if [[ \${@[1,(i)(-|--)]} == *-(O|A|D)\ * ]]; then builtin compadd "\$@"; return; fi
  local -a offered; builtin compadd -O offered "\$@"
  print -l -- "<OFFER>"\${^offered}"</OFFER>"
}
bindkey "^I" complete-word
zstyle ":completion:*" completer _complete
RC
zpty probe "ZDOTDIR=$home zsh -i"
zpty -r -m probe out '*<PROMPT>*'
zpty -w -n probe "$2"$'\t'
# The marker is split in the command so that only its output, never its echo, reads as the end.
zpty -w probe $'\025print "<DO""NE>"'
zpty -r -m probe out '*<DONE>*'
print -r -- "$out" | grep -oE '<OFFER>[^<]*</OFFER>|(state|line)=.*' | sed 's/<[^>]*>//g' | sort -u
zpty -d probe
