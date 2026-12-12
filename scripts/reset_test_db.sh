#!/bin/sh
# Only reset the explicitly named local development container.
set -eu
cd "$(dirname "$0")/.."
test "$(docker port sl-test-db 3306/tcp)" = "127.0.0.1:13306" || {
    echo "Expected sl-test-db on 127.0.0.1:13306 (see CONTRIBUTING.md)" >&2
    exit 1
}
docker exec -e MYSQL_PWD=test sl-test-db mysql -utest -e 'DROP DATABASE IF EXISTS test; CREATE DATABASE test CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;'
CONFIG=tests/test.env DB_URI=mysql+pymysql://test:test@127.0.0.1:13306/test uv run --locked alembic upgrade head
