# Short commands for daily use in bash or zsh (WSL). Load from ~/.bashrc or ~/.zshrc:
#   source ~/work/docgenhandler/scripts/dgh-aliases.sh
# Every function is a thin wrapper over dgh; type the long form whenever you prefer.
# DGH_ROOT may be preset; otherwise it is the repo this file lives in (bash and zsh both supported).
if [ -z "${DGH_ROOT:-}" ]; then
  if [ -n "${ZSH_VERSION:-}" ]; then
    eval '_dgh_src="${(%):-%x}"'
  else
    _dgh_src="${BASH_SOURCE[0]}"
  fi
  DGH_ROOT="$(cd "$(dirname "$_dgh_src")/.." && pwd)"
  unset _dgh_src
fi
export DGH_ROOT
dgh()      { "$DGH_ROOT/bin/dgh" "$@"; }
dgcd()     { cd "$DGH_ROOT" || return; }
dgday()    { dgh today "$@"; }
dgv()      { dgh pf validate "$@"; }
dgdiff()   { dgh pf diff "$@"; }
dgl()      { dgh log "$@"; }
dgcase()   { dgh matrix add --template "$1" --workflow "$2" --scenario "$3" --environment DEV; }
dgset()    { dgh matrix set "$@"; }
dgpend()   { dgh matrix list --status PENDING; }
dgpack()   { dgh sync pack --out "$HOME/dgh-sync-latest.zip"; }
dgunpack() { local z="${1:-$HOME/dgh-sync-latest.zip}"; dgh sync verify "$z" && dgh sync apply "$z" "$DGH_ROOT"; }
