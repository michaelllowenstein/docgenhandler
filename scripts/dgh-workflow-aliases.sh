# Workflow aliases for dgh in bash or zsh (WSL). Load from ~/.bashrc or ~/.zshrc, after dgh-aliases.sh:
#   source ~/work/docgenhandler/scripts/dgh-workflow-aliases.sh
# Every alias in dgh-workflow-aliases.txt becomes a lower-case shell function:
#   validatepolicyprintxml corpus/candidate-inputs/T001.xml      runs it
#   validatepolicyprintxml -h                                    the reminder: purpose, workflow, arguments
#   validatepolicyprintxml                                       too few arguments: the reminder, exit 2
#   dghaliases            every alias, grouped by workflow
#   dghaliases batch      only those matching a word (name, workflow, ticket, dgh command)
# Each run prints the dgh command it expands to (on stderr) before running it.
if [ -z "${DGH_ROOT:-}" ]; then
  if [ -n "${ZSH_VERSION:-}" ]; then
    eval '_dgwf_src="${(%):-%x}"'
  else
    _dgwf_src="${BASH_SOURCE[0]}"
  fi
  DGH_ROOT="$(cd "$(dirname "$_dgwf_src")/.." && pwd)"
  unset _dgwf_src
fi
export DGH_ROOT

_dgwf() {
  local py=python3
  [ -x "$DGH_ROOT/.venv/bin/python" ] && py="$DGH_ROOT/.venv/bin/python"
  "$py" "$DGH_ROOT/scripts/dgwf.py" "$@"
}
dghaliases() { _dgwf list "$*"; }

while IFS= read -r _dgwf_name; do
  eval "${_dgwf_name}() { _dgwf run ${_dgwf_name} \"\$@\"; }"
done <<_DGWF_NAMES_
$(sed -n 's/^\([a-z][a-z0-9]*\)|.*/\1/p' "$DGH_ROOT/scripts/dgh-workflow-aliases.txt")
_DGWF_NAMES_
unset _dgwf_name
