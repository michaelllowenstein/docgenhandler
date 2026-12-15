#!/usr/bin/env bash
# One-time setup on the laptop (WSL) or any Linux/macOS host.
#   scripts/setup.sh                          # online (PyPI)
#   scripts/setup.sh /path/wheels             # offline, from a wheel folder
#   DGH_CA_BUNDLE=/path/corp-root.pem scripts/setup.sh    # behind a TLS-inspecting proxy
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$root"
# a copy through Windows or a zip tool can drop the exec bit; restore it on the launchers and scripts
chmod +x bin/dgh scripts/*.sh tools/*.sh 2>/dev/null || true
python3 -c 'import sys; assert sys.version_info >= (3, 11), sys.version'
pyver="$(python3 -c 'import sys; print(f"{sys.version_info[0]}.{sys.version_info[1]}")')"
[ -d .venv ] || python3 -m venv .venv

pipargs=(install --disable-pip-version-check)
[ -n "${DGH_CA_BUNDLE:-}" ] && pipargs+=(--cert "$DGH_CA_BUNDLE")
log="$(mktemp)"

hinted=""
tls_hint() {
  [ -n "$hinted" ] && return 0
  hinted=1
  cat >&2 <<HINT

TLS verification failed (CERTIFICATE_VERIFY_FAILED): a corporate proxy is inspecting HTTPS and
WSL does not trust its root CA, even though Windows does. Any one of these fixes it:

  1. Point pip at the corporate root CA (export it from Windows: certmgr.msc > Trusted Root
     Certification Authorities > the proxy's CA > All Tasks > Export > Base-64 .cer), then:
       DGH_CA_BUNDLE=/mnt/c/certs/corp-root.cer scripts/setup.sh
  2. Trust it system-wide in WSL:
       sudo cp /mnt/c/certs/corp-root.cer /usr/local/share/ca-certificates/corp-root.crt
       sudo update-ca-certificates
       pip config set global.cert /etc/ssl/certs/ca-certificates.crt
  3. Let Windows (which already trusts the proxy) download Linux wheels, then install offline:
       PS>  py -m pip download --only-binary=:all: --platform manylinux2014_x86_64 --python-version ${pyver} -d C:\\dgh-wheels-linux lxml pypdf setuptools wheel
       WSL$ scripts/setup.sh /mnt/c/dgh-wheels-linux
HINT
}

# pip_step LABEL optional|required ARGS... : prints pip output, explains TLS failures
pip_step() {
  local label="$1" mode="$2"; shift 2
  echo "== $label"
  if .venv/bin/python -m pip "${pipargs[@]}" "$@" 2>&1 | tee "$log"; then return 0; fi
  if grep -qE 'CERTIFICATE_VERIFY_FAILED|SSLError' "$log"; then tls_hint; fi
  if [ "$mode" = optional ]; then echo "   (optional step failed; continuing)"; return 0; fi
  echo "$label failed" >&2; exit 1
}

if [ $# -ge 1 ]; then
  src=(--no-index --find-links "$1")
  pip_step "install lxml" required "${src[@]}" lxml
  pip_step "install pypdf" optional "${src[@]}" pypdf
  pip_step "install setuptools" optional "${src[@]}" setuptools wheel
  pip_step "editable install" optional --no-index --no-deps --no-build-isolation -e .
else
  pip_step "install lxml" required "lxml>=5"
  pip_step "install pypdf" optional pypdf
  pip_step "editable install" optional --no-deps -e .
fi
rm -f "$log"
# the editable install puts dgh in .venv/bin; if it failed, bin/dgh still works
doctor_rc=0
.venv/bin/python -m docgenhandler doctor || doctor_rc=$?
.venv/bin/python -m unittest discover -s tests -t .
if [ "$doctor_rc" -ne 0 ]; then
  echo "Tests ran, but dgh doctor reported a problem above (exit $doctor_rc). Fix that first." >&2
  exit "$doctor_rc"
fi
echo "Done. Use bin/dgh, or just/make (just guide). Export DGH_MASK_SALT in your shell profile (value from the team vault, never committed)."
