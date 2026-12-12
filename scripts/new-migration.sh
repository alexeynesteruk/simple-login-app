#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
. ./scripts/with-test-mysql.sh
uv run --locked alembic revision --autogenerate "$@"
