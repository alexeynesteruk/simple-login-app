#!/bin/bash
set -eu

if [[ $# != 2 || -z "$1" || -z "$2" ]]; then
  echo "Usage: $0 SHA VERSION" >&2
  exit 1
fi

# Resolve only the script's parent, even in a checkout named "build scripts".
cd "$(dirname "$0")/.."
python3 - "$1" "$2" <<'PY'
import sys
import time
from pathlib import Path

sha, version = sys.argv[1:]
Path("app/build_info.py").write_text(
    f"SHA1 = {sha!r}\nBUILD_TIME = {str(int(time.time()))!r}\nVERSION = {version!r}\n",
    encoding="utf-8",
)
PY
