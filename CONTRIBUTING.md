Thanks for taking the time to contribute! 🎉👍

Before working on a new feature, please get in touch with us at dev[at]simplelogin.io to avoid duplication.
We can also discuss the best way to implement it.

This fork uses Flask, Python 3.12 and MySQL 8.4. The PostgreSQL migration history in `migrations/versions_pg` is archived.

## General Architecture

<p align="center">
    <img src="./docs/archi.png" height="450px">
</p>

SimpleLogin backend consists of 2 main components:

- the `webapp` used by several clients: the web app, the browser extensions (Chrome & Firefox for now), OAuth clients (apps that integrate "Sign in with SimpleLogin" button) and mobile apps.

- the `email handler`: implements the email forwarding (i.e. alias receiving email) and email sending (i.e. alias sending email).

## Install dependencies

The project requires:
- Python 3.12 and uv to manage dependencies
- Node 22 for front-end.
- MySQL 8.4, Redis and Docker for integration tests

First, install all dependencies by running the following command.
Feel free to use `virtualenv` or similar tools to isolate development environment.

```bash
uv sync
```

On Mac, sometimes you might need to install some other packages via `brew`:

```bash
brew install pkg-config libffi openssl uv
```

You also need to install `gpg` tool, on Mac it can be done with:

```bash
brew install gnupg
```

If you see the `pyre2` package in the error message, you might need to install its dependencies with `brew`.
More info on https://github.com/andreasvc/pyre2

```bash
brew install -s re2 pybind11
```

## Linting and static analysis

We use pre-commit to run all our linting and static analysis checks. Please run

```bash
uv run pre-commit install
```

To install it in your development environment.

## Run tests

Tests use a local Redis instance with TCP and Unix socket access.
Use a dedicated instance. Skip this setup if one is already listening on both endpoints.

```bash
mkdir -p /tmp/redis
docker run -d --name sl-test-redis --user "$(id -u):$(id -g)" \
  -p 127.0.0.1:6379:6379 -v /tmp/redis:/run/redis redis:7 redis-server \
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

Use Node.js 24 LTS to install the locked npm packages and run the dashboard tests. Keep install scripts enabled to build the Sentry browser bundle.

```bash
npm ci --prefix static
```

To run the code locally, please create a local setting file based on `example.env`:

```
cp example.env .env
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

The database migration is handled by `alembic`

Whenever the model changes, a new migration has to be created.

If you have Docker installed, you can create the migration by the following script:

```bash
sh scripts/new-migration.sh
```

Make sure to review the migration script before committing it.
Sometimes (very rarely though), the automatically generated script can be incorrect.

The migration helper starts a disposable MySQL instance and runs the current
Alembic chain there before generating a revision.

## Reset database

These commands **erase all data** in their named local containers above.
`scripts/reset_local_db.sh` resets `sl-dev-db` and adds sample data.
`scripts/reset_test_db.sh` resets `sl-test-db` and applies migrations only.

## Code structure

The repo consists of the four following entry points:

- `wsgi.py` and `server.py`: the webapp.
- `email_handler.py`: the email handler.
- `job_runner.py`: the job runner.
- `cron.py`: the cronjob.

Here are the small sum-ups of the directory structures and their roles:

- `app/`: main Flask app. It is structured into different packages representing different features like oauth, api, dashboard, etc.
- `local_data/`: contains files to facilitate the local development. They are replaced during the deployment.
- `migrations/`: generated by flask-migrate. Edit these files will be only edited when you spot (very rare) errors on the database migration files.
- `static/`: files available at `/static` url.
- `templates/`: contains both html and email templates.
- `tests/`: tests. We don't really distinguish unit, functional or integration test. A test is simply here to make sure a feature works correctly.

## Pull request

The code is formatted using [ruff](https://github.com/astral-sh/ruff), to format the code, simply run

```
uv run ruff format .
```

Run the linter and check package compatibility before opening a pull request.

```bash
uv run --locked ruff check
uv pip check
uv audit --locked
npm audit --prefix static
npm test --prefix static
```

For HTML templates, we use `djlint`. Before creating a pull request, please run

```bash
uv run djlint --check templates
```

If some files aren't properly formatted, you can format all files with

```bash
uv run djlint --reformat .
```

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
