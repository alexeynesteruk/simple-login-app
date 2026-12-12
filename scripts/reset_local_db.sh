#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
test "$(docker port sl-dev-db 3306/tcp)" = "127.0.0.1:13307" || {
    echo "Expected sl-dev-db on 127.0.0.1:13307 (see CONTRIBUTING.md)" >&2
    exit 1
}
docker exec -e MYSQL_PWD=mypassword sl-dev-db mysql -umyuser -e 'DROP DATABASE IF EXISTS simplelogin; CREATE DATABASE simplelogin CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;'
export DB_URI=mysql+pymysql://myuser:mypassword@127.0.0.1:13307/simplelogin
export CONFIG=example.env
uv run --locked alembic upgrade head
uv run --locked flask --app server dummy-data
