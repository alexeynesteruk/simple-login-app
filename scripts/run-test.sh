#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
. ./scripts/with-test-mysql.sh
uv run --locked pytest -c pytest.ci.ini "$@"
