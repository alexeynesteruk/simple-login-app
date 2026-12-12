#!/bin/sh
# Source from run-test.sh and new-migration.sh. Only remove the instance
# created by this invocation, even when multiple checkouts run in parallel.
set -eu
container=$(docker run --rm -d -p 127.0.0.1::3306 \
    -e MYSQL_DATABASE=test -e MYSQL_USER=test -e MYSQL_PASSWORD=test \
    -e MYSQL_RANDOM_ROOT_PASSWORD=yes mysql:8.4)
# Forced removal can bypass --rm's automatic anonymous volume cleanup.
trap 'docker container rm --force --volumes "$container" >/dev/null 2>&1 || true' EXIT
trap 'exit 1' HUP INT TERM

attempt=0
until docker exec -e MYSQL_PWD=test "$container" mysql -h 127.0.0.1 -utest test -e 'SELECT 1' >/dev/null 2>&1; do
    if [ "$(docker inspect --format '{{.State.Running}}' "$container" 2>/dev/null)" != true ]; then
        echo "Disposable MySQL exited during startup. Check Docker storage and memory." >&2
        exit 1
    fi
    attempt=$((attempt + 1))
    if [ "$attempt" -ge 60 ]; then
        echo "MySQL did not become ready" >&2
        exit 1
    fi
    sleep 2
done

binding=$(docker port "$container" 3306/tcp)
SL_TEST_MYSQL_PORT=${binding##*:}
export SL_TEST_MYSQL_PORT
export CONFIG=tests/test.env
export DB_URI="mysql+pymysql://test:test@127.0.0.1:$SL_TEST_MYSQL_PORT/test"
uv run --locked alembic upgrade head
