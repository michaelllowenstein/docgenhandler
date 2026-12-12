#!/usr/bin/env bash
# Download Windows wheels for an offline jumpbox/CloudPC install (run on a machine with internet).
#   scripts/wheels.sh OUT_DIR [PYTHON_VERSION]     e.g. scripts/wheels.sh ~/dgh-wheels 3.12
set -euo pipefail
out="${1:?usage: wheels.sh OUT_DIR [3.12]}"; ver="${2:-3.12}"
python3 -m pip download --only-binary=:all: --platform win_amd64 --python-version "$ver" -d "$out" "lxml>=5" pypdf setuptools wheel
echo "copy $out to the target and run: scripts\\setup.ps1 -Wheels <that folder>"
