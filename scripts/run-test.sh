# Run tests

# Delete the test DB if it isn't properly removed
docker rm -f sl-test-db

# Create a test DB (MySQL 8.4, matching the managed HeatWave major version)
docker run -d --name sl-test-db -e MYSQL_PASSWORD=test -e MYSQL_USER=test -e MYSQL_DATABASE=test -e MYSQL_ROOT_PASSWORD=testpw -p 13306:3306 mysql:8.4

# Wait for the test DB to accept connections (MySQL init is slower than PG was)
for i in $(seq 1 60); do
  if docker exec sl-test-db mysqladmin ping -h localhost -u test -ptest --silent 2>/dev/null; then
    break
  fi
  sleep 2
done

# migrate the DB to the latest version
CONFIG=tests/test.env uv run alembic upgrade head

# run test
uv run pytest -c pytest.ci.ini

# Delete the test DB
docker rm -f sl-test-db
