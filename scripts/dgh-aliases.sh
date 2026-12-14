# Short commands for daily use in bash (WSL). Load from ~/.bashrc:
#   source ~/work/docgenhandler/scripts/dgh-aliases.sh
# Every function is a thin wrapper over dgh; type the long form whenever you prefer.
DGH_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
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
