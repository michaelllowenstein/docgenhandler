# Move code and journals between LOCAL, the CloudPC and the jumpbox. bash and zsh.
# Load AFTER dgh-aliases.sh, with this machine's role set first, e.g. in ~/.zshrc:
#   export DGH_HOST=local        # local | cpc | jump
#   source ~/work/docgenhandler/scripts/dgh-aliases.sh
#   source ~/work/docgenhandler/scripts/xfer.sh
#
# Lanes (one direction each, never mixed):
#   code     LOCAL --git--> origin --git--> CPC WSL --git/zip--> CPC Windows --zip (xpull)--> jumpbox
#   journal  jumpbox --zip (xpush)--> CPC inbox --dgback--> CPC WSL git --push--> LOCAL
#   evidence jumpbox --xgrab/xpush, masked--> CPC inbox. Never into git, never past the CloudPC.
#
#   dgst     where am I: role, version, commit, dirty files, newest zips
#   dgup     bring code to this machine (and, on the CPC, build the zip for the jumpbox)
#   dgship   send this machine's journal/config/code edits one hop toward LOCAL
#   dgback   CPC only: take the newest jumpbox zip into the git repo, then you review and commit
: "${DGH_HOST:?set DGH_HOST=local, cpc or jump before sourcing xfer.sh}"
: "${DGH_ROOT:?source dgh-aliases.sh before xfer.sh}"
XF_WIN="${XF_WIN:-/mnt/c/work}"              # C:\work as WSL sees it (cpc, jump)
XF_OUT="$XF_WIN/outbox"; XF_IN="$XF_WIN/inbox"
XF_WINREPO="${XF_WINREPO:-$XF_WIN/docgenhandler}"

_xf_stamp()  { date +%Y%m%d-%H%M; }
_xf_latest() { ls -t "$1"/$2 2>/dev/null | head -1; }   # dir, glob

# apply a code zip, backing up engagement files it would overwrite (jumpbox-local config survives)
_xf_apply() {
  local z="$1" dest="$2" bk changed
  dgh sync verify "$z" || { echo "zip failed verification: $z" >&2; return 2; }
  changed=$(dgh sync plan "$z" "$dest" | tee /dev/stderr | awk '$1=="changed" && $2 ~ /^engagements\// {print $2}')
  if [ -n "$changed" ]; then
    bk="$dest/.dgh-backup/$(_xf_stamp)"
    while IFS= read -r f; do mkdir -p "$bk/$(dirname "$f")"; cp -p "$dest/$f" "$bk/$f"; done <<< "$changed"
    echo "backed up engagement files the zip overwrites -> $bk (diff them if you had local edits)"
  fi
  dgh sync apply "$z" "$dest" >/dev/null && echo "applied $(basename "$z") -> $dest"
}

dgst() {
  echo "host $DGH_HOST   root $DGH_ROOT"
  grep -m1 __version__ "$DGH_ROOT/docgenhandler/__init__.py"
  if [ -d "$DGH_ROOT/.git" ]; then git -C "$DGH_ROOT" log -1 --format='commit %h %cr  %s'; git -C "$DGH_ROOT" status -s | head -10; fi
  [ "$DGH_HOST" != local ] && { echo "inbox:";  ls -t "$XF_IN"  2>/dev/null | head -3 | sed 's/^/  /'
                                echo "outbox:"; ls -t "$XF_OUT" 2>/dev/null | head -3 | sed 's/^/  /'; }
  return 0
}

dgup() {
  case "$DGH_HOST" in
    local) git -C "$DGH_ROOT" pull --ff-only ;;
    cpc)
      git -C "$DGH_ROOT" pull --ff-only || return
      if [ -d "$XF_WINREPO/.git" ]; then git -C "$XF_WINREPO" pull --ff-only     # CPC PowerShell copy, same commit
      else echo "no git clone at $XF_WINREPO; update it with: dgup in CPC PowerShell"; fi
      mkdir -p "$XF_OUT"
      local z="$XF_OUT/dgh-code-$(_xf_stamp).zip"
      [ -e "$z" ] && { echo "$z already exists; wait a minute and rerun" >&2; return 1; }
      ( cd "$DGH_ROOT" && dgh sync pack --out "$z" >/dev/null ) && dgh sync verify "$z" >/dev/null \
        && echo "jumpbox zip ready: $z  (on the jumpbox, PowerShell: dgup)" ;;
    jump)
      local z; z=$(_xf_latest "$XF_IN" 'dgh-code-*.zip' ; true)
      [ -z "$z" ] && z=$(ls -t "$XF_IN"/*/dgh-code-*.zip 2>/dev/null | head -1)
      [ -z "$z" ] && { echo "no dgh-code-*.zip in $XF_IN: run xpull in jumpbox PowerShell first" >&2; return 1; }
      _xf_apply "$z" "$DGH_ROOT" ;;
    *) echo "DGH_HOST must be local, cpc or jump" >&2; return 2 ;;
  esac
}

dgship() {
  case "$DGH_HOST" in
    local) git -C "$DGH_ROOT" status -s; echo "commit what you mean to ship, then: git push" ;;
    cpc)   echo "on the CPC, the jumpbox's work arrives with: dgback   (then git commit && git push)" ;;
    jump)
      mkdir -p "$XF_OUT"; local z="$XF_OUT/dgh-jump-$(_xf_stamp).zip"
      ( cd "$DGH_ROOT" && dgh sync pack --out "$z" >/dev/null ) && echo "packed $z  -> now run xpush in jumpbox PowerShell" ;;
  esac
}

dgback() {
  [ "$DGH_HOST" = cpc ] || { echo "dgback runs on the CloudPC (WSL)" >&2; return 2; }
  local z; z=$(ls -t "$XF_IN"/dgh-jump-*.zip "$XF_IN"/*/dgh-jump-*.zip 2>/dev/null | head -1)
  [ -z "$z" ] && { echo "no dgh-jump-*.zip in $XF_IN (did the jumpbox run dgship + xpush?)" >&2; return 1; }
  [ -n "$(git -C "$DGH_ROOT" status --porcelain)" ] && { echo "commit or stash first, so the jumpbox changes show on their own" >&2; return 1; }
  dgh sync verify "$z" || return 2
  dgh sync apply "$z" "$DGH_ROOT" >/dev/null || return
  echo "applied $(basename "$z"). Review, keep only what the jumpbox meant to change:"
  git -C "$DGH_ROOT" status -s
  echo "  stale code from an older jumpbox copy:  git restore -- docgenhandler tests tools scripts"
  echo "  then: git add -A && git commit -m 'jumpbox journal $(date +%F)' && git push"
}
