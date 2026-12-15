#!/usr/bin/env bash
# Update this docgenhandler folder from a release zip, in place (WSL / Linux / macOS).
#
#   bash scripts/update-in-place.sh /mnt/c/work/docgenhandler-1.1.2.zip
#
# What it does, in order:
#   1. extracts the zip to a temporary folder (python zipfile, so `unzip` is not needed)
#   2. backs up every file it is about to overwrite to .dgh-backup/<stamp>.tgz
#   3. copies every code, test, runbook and script file over this folder (overwrite)
#   4. keeps your engagements/ files: a file that exists here is never overwritten; one that is
#      new in the release is added. Differences from the shipped defaults are listed.
#   5. restores exec bits, then runs `dgh doctor` and the test suite
# It does not touch .venv, journals, reports, samples/raw or git. Afterwards, commit in your own repo
# if you keep one: git add -A && git commit -m "docgenhandler <version>".
set -euo pipefail
zip="${1:?usage: bash scripts/update-in-place.sh /path/to/docgenhandler-X.Y.Z.zip}"
[ -f "$zip" ] || { echo "no such file: $zip" >&2; exit 2; }
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
py="$root/.venv/bin/python"; [ -x "$py" ] || py=python3
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT

"$py" -m zipfile -e "$zip" "$tmp"
src="$tmp/docgenhandler"
[ -f "$src/docgenhandler/__init__.py" ] || { echo "$zip does not look like a docgenhandler release" >&2; exit 2; }
ver="$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$src/docgenhandler/__init__.py")"

update=(); added=(); kept=()
while IFS= read -r -d '' f; do
  rel="${f#"$src"/}"
  case "$rel" in
    engagements/*/journal/*|engagements/*/samples/raw/*) continue ;;
    engagements/*)
      if [ -e "$root/$rel" ]; then cmp -s "$f" "$root/$rel" || kept+=("$rel"); continue; fi
      added+=("$rel") ;;
    *)
      if [ -e "$root/$rel" ]; then cmp -s "$f" "$root/$rel" || update+=("$rel"); else added+=("$rel"); fi ;;
  esac
done < <(find "$src" -type f -print0)

stamp="$(date +%Y%m%d-%H%M%S)"
if [ ${#update[@]} -gt 0 ]; then
  mkdir -p "$root/.dgh-backup"
  (cd "$root" && tar -czf ".dgh-backup/$stamp.tgz" "${update[@]}")
  echo "backup of ${#update[@]} file(s) it replaces: .dgh-backup/$stamp.tgz"
fi
for rel in "${update[@]}" "${added[@]}"; do
  mkdir -p "$root/$(dirname "$rel")"
  cp "$src/$rel" "$root/$rel"
done
chmod +x "$root/bin/dgh" "$root"/scripts/*.sh "$root"/tools/*.sh 2>/dev/null || true

echo "docgenhandler $ver: ${#update[@]} file(s) updated, ${#added[@]} added"
if [ ${#kept[@]} -gt 0 ]; then
  echo "kept your version of ${#kept[@]} engagement file(s) that differ from the $ver defaults:"
  printf '  %s\n' "${kept[@]}"
  echo "  (compare: diff <(unzip -p $zip docgenhandler/<file>) <file>)"
fi

cd "$root"
export DGH_NO_JOURNAL=1
# refresh the editable install's version metadata (quietly; bin/dgh works without it)
[ "$py" = python3 ] || "$py" -m pip install --disable-pip-version-check -q --no-deps -e . >/dev/null 2>&1 || true
rc=0
"$py" -m docgenhandler doctor || rc=$?
"$py" -m unittest discover -s tests -t . || rc=$?
exit "$rc"
