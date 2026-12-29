# Contributing to the SimpleLogin fork

This fork uses Flask, Python 3.12 and MySQL 8.4. The PostgreSQL migration history in `migrations/versions_pg` is archived.

## General Architecture

<p align="center">
    <img src="./docs/archi.png" height="450px">
</p>

The web app serves the dashboard, API and OAuth clients. The email handler
forwards mail and routes replies. The job runner processes queued work,
and the scheduler runs periodic tasks. The [code map](docs/code-structure.md)
links each service to its entry point.

## Install dependencies

Use Python 3.12 with uv and Node.js 24 for local development. The test
helpers use Docker to start MySQL 8.4. Redis setup is covered under
[Run tests](#run-tests). On macOS, install GnuPG and the native build
dependencies with Homebrew.

```bash
brew install pkg-config libffi openssl uv gnupg
```

Install the locked packages from the repository root. Keep npm install
scripts enabled to build the Sentry browser bundle.

```bash
uv sync --locked
npm ci --prefix static
```

If building [pyre2](https://github.com/andreasvc/pyre2) fails on macOS,
install its native dependencies and retry.

```bash
brew install re2 pybind11
uv sync --locked
```

## Updating dependencies

Check both the direct requirements and the resolved versions from the
repository root. Review changes to version ranges in `pyproject.toml` and
`static/package.json` before updating both lockfiles.

```bash
uv tree --locked --outdated
npm outdated --prefix static
uv lock --upgrade
uv sync --locked
npm update --prefix static
npm ci --prefix static
```

`npm outdated` exits with status 1 when it finds updates. Some transitive
dependencies have upper bounds in their parent packages. Use
`uv tree --locked --invert --package <name>` or
`npm explain --prefix static <name>` to trace those constraints.
Commit the manifests and lockfiles together after the
[checks before pushing](#checks-before-pushing).

## Linting and static analysis

Install the Git hooks to check staged files before each commit.

```bash
uv run --locked pre-commit install
```

## Run tests

Run the dashboard tests with `npm test --prefix static`. The Python suite
uses a local Redis instance with TCP and Unix socket access.
Use a dedicated instance. Skip this setup if one is already listening on both endpoints.

```bash
mkdir -p /tmp/redis
docker run -d --name sl-test-redis --user "$(id -u):$(id -g)" \
  -p 127.0.0.1:6379:6379 -v /tmp/redis:/run/redis redis:8 redis-server \
  --unixsocket /run/redis/redis.sock --unixsocketperm 700 --save ''
```

On Docker Desktop or Colima, a socket created inside the VM might not work from
macOS. In that case run a local Redis server with the same socket path.

```bash
sh scripts/run-test.sh
# Or pass pytest arguments
sh scripts/run-test.sh -q tests/test_email_handler.py
```

The script starts a temporary MySQL 8.4 container on a free loopback port,
migrates it, runs pytest and removes that container, including on test failure.
For repeated runs you can instead keep your own test database on port 13306.
Use this only if the port is available.

```bash
docker run -d --name sl-test-db -p 127.0.0.1:13306:3306 \
  -e MYSQL_DATABASE=test -e MYSQL_USER=test -e MYSQL_PASSWORD=test \
  -e MYSQL_RANDOM_ROOT_PASSWORD=yes mysql:8.4
# Once the server is ready
env -u DB_URI CONFIG=tests/test.env uv run --locked alembic upgrade head
uv run --locked pytest
```

## Run the code locally

After [installing dependencies](#install-dependencies), create a local
configuration if you do not already have one.

```bash
cp -n example.env .env
```

Run the development database on the separate port used by `example.env`.
The following credentials are for local development only.

```bash
docker run -d --name sl-dev-db -p 127.0.0.1:13307:3306 \
  -e MYSQL_DATABASE=simplelogin -e MYSQL_USER=myuser -e MYSQL_PASSWORD=mypassword \
  -e MYSQL_RANDOM_ROOT_PASSWORD=yes mysql:8.4
```

After MySQL finishes initialization, populate a **fresh** development database and start the app.

```bash
uv run alembic upgrade head && \
uv run flask --app server dummy-data && \
uv run python3 server.py
```

then open http://localhost:7777, you should be able to login with `john@wick.com / password` account.

You might need to change the `.env` file for developing certain features. This file is ignored by git.

## Database migration

For model changes that affect the schema, generate an Alembic revision.
The helper starts a disposable MySQL instance and applies the current
migrations before comparing the schema with the models.

```bash
sh scripts/new-migration.sh
```

Review the generated SQL operations and test the migration before committing it.

## Reset database

These commands **erase all data** in their named local containers above.
`scripts/reset_local_db.sh` resets `sl-dev-db` and adds sample data.
`scripts/reset_test_db.sh` resets `sl-test-db` and applies migrations only.

## Code structure

Use the [code map](docs/code-structure.md) to find service entry points,
dashboard templates, sender rules, signing code and the relevant tests.

## Checks before pushing

The fork ships from `main`. Run the [test suite](#run-tests) and the checks
below before publishing application changes. GitHub Actions is paused on
the fork. Use the same checks when preparing an upstream pull request.

```bash
uv lock --check
uv run --locked ruff check
uv run --locked ruff format --check
uv run --locked djlint --check templates
uv pip check
uv audit --locked
npm audit --prefix static
npm test --prefix static
```

For workflow changes, run `actionlint` with ShellCheck installed. The
test workflow runs `uv run --locked pytest -c pytest.ci.ini` to generate
the HTML coverage report and enforce the threshold in `coverage.ini`.

Use `uv run --locked ruff format` for Python and
`uv run --locked djlint --reformat templates` for HTML. Review the diff
before committing.

## Test sending email

[swaks](http://www.jetmore.org/john/code/swaks/) is used for sending test emails to the `email_handler`.

[mailcatcher](https://github.com/sj26/mailcatcher) or [MailHog](https://github.com/mailhog/MailHog) can be used as a MTA to receive emails.

Here's how set up the email handler:

1) run mailcatcher or MailHog

```bash
mailcatcher
```

2) Make sure to set the following variables in the `.env` file

```
# comment out this variable
# NOT_SEND_EMAIL=true

# So the emails will be sent to mailcatcher/MailHog
POSTFIX_SERVER=localhost
POSTFIX_PORT=1025
```

3) Run email_handler

```bash
uv run python3 email_handler.py
```

4) Send a test email

```bash
swaks --to first@ab.cd --from hey@google.com --server 127.0.0.1:20381
```

Now open [http://localhost:1080/](http://localhost:1080/) (or [http://localhost:8025/](http://localhost:8025) for MailHog), you should see the forwarded email.

## Job runner

Some features require a job handler (such as GDPR data export). To test such feature you need to run the job_runner

```bash
uv run python3 job_runner.py
```
