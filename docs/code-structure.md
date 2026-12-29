# SimpleLogin code map

The [VM-alpha Compose manifest](../deploy/vm-alpha/compose.yaml) runs four
services from one image. They share the same MySQL schema and persistent
data directory. The web app and email handler accept requests. The job
runner and scheduler process background work.

| Service | Start here | What it does |
| --- | --- | --- |
| `app` | [wsgi.py](../wsgi.py), [simplelogin_app.py](../simplelogin_app.py) | Gunicorn runs Flask for the dashboard, API and OAuth clients. Use [server.py](../server.py) for local development. |
| `email` | [email_handler.py](../email_handler.py), [app/mail_sender.py](../app/mail_sender.py) | Handles inbound SMTP, forwards mail, routes replies and saves failed handoffs for retry. |
| `job-runner` | [job_runner.py](../job_runner.py), [app/jobs](../app/jobs/) | Claims queued jobs and handles retries. Each batch gets its own database session. |
| `cron` | [cron.py](../cron.py) | Yacron runs selected tasks from the mounted production schedule, including the five-minute retry of unsent mail. |

## Where to make changes

- **Sender rules.** Start with the [Settings view](../app/dashboard/views/setting.py)
  and [form](../templates/partials/sender_blocking.html). Exact envelope-domain
  checks use [blocked_domain_utils.py](../app/blocked_domain_utils.py).
  New-contact rules use [sender_blacklist.py](../app/sender_blacklist.py).
  [Sender blocking tests](../tests/dashboard/test_sender_blocking.py) cover
  the path from form submission to mail handling.
- **Dashboard controls.** [Alias switches](../static/js/alias-switches.js)
  handle forwarding, contact blocking, PGP and pinning. [Alias edits](../static/js/index.js)
  keep note, name and mailbox requests in order. The Tabler stylesheet
  works with Bootstrap 5 JavaScript and `data-bs-*` attributes. Keep
  Flask-Admin's Bootstrap 4 templates separate.
- **Theme.** [The base template](../templates/base.html) reads the cookie
  before first paint. [theme.js](../static/js/theme.js) handles the button,
  and [darkmode.css](../static/darkmode.css) defines the palette. Browser
  behavior is covered by [frontend tests](../tests/frontend/).
- **Database.** [Models](../app/models.py) use the [SQLAlchemy session](../app/db.py).
  Add Alembic revisions to [the MySQL chain](../migrations/versions/).
  The PostgreSQL chain is archived. See [migration instructions](../CONTRIBUTING.md#database-migration).
- **OpenID.** [Token signing](../app/jose_utils.py) loads the configured
  private key. The keys in `local_data/` are public development fixtures.
  Use [dedicated signing keys](key-generation.md) for a deployment.

See [local setup and tests](../CONTRIBUTING.md#run-tests) and the
[deployment runbook](fork-and-deployment.md) for operational checks.
