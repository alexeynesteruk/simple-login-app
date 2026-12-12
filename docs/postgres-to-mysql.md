# One-time PostgreSQL to MySQL import

This procedure applies only to a PostgreSQL installation moving to an empty
MySQL schema. VM-alpha completed the import in December 2026. Use the
[deployment runbook](fork-and-deployment.md) for every subsequent release.
Keep the PostgreSQL and MySQL Alembic histories separate.

## 1. Freeze writes and back up

Before the final copy, put the web app into maintenance, hold inbound
delivery at Postfix and stop the app, email handler, job runner and cron.
Keep the current database running for backup. Record the running image
tags, commands, mounts, ports, network and restart policies first. Keep
configuration files, keys and dumps out of Git and Docker build contexts.

Create a private backup directory and capture the environment, scheduler,
keys, Postfix maps and persistent files (including unsent messages).

```bash
set -euo pipefail
umask 077
BK="$HOME/backups/simplelogin-$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$BK"
sudo tar czf - -C "$HOME" simplelogin.env dkim.key dkim.pub.key simplelogin-crontab-selfhost.yml sl \
  -C /etc postfix > "$BK/config.tgz"
tar tzf "$BK/config.tgz" >/dev/null
```

**Before the first cutover**, use the PostgreSQL container's configured
database role and verify that the dump restores into a disposable PostgreSQL 16
database. Check the source Alembic revision (`c18048c40ed9`) and record counts
for users, aliases, mailboxes, contacts and logs.

```bash
sudo docker exec sl-db sh -ec 'pg_dump -U "${POSTGRES_USER:-postgres}" -d simplelogin -Fc' > "$BK/db.dump"
sudo docker exec -i sl-db pg_restore -l < "$BK/db.dump" > "$BK/toc.txt"
```

## 2. Build a pinned image

Use a clean checkout of the chosen revision on the build host. The Dockerfile
selects the native AMD64 or ARM64 uv archive and verifies its SHA-256.
The repository root must contain only build inputs.

```bash
SHA=$(git rev-parse --short=8 HEAD)
scripts/generate-build-info.sh "$(git rev-parse HEAD)" "$SHA"
sudo docker build --platform linux/arm64 -t "simplelogin/app:$SHA" .
```

## 3. Import into an empty schema

1. As the managed instance administrator, substitute the private source IP and
   both passwords in a
   private copy of `scripts/oci-mysql-provisioning.sql` and run it. Leave
   the new schema empty. Test connectivity using the endpoint name on the
   server certificate and the managed CA.
2. From the fork checkout with access to the restored PostgreSQL database,
   export `SOURCE_PG_DSN` and `TARGET_MYSQL_DSN` privately. Use
   `postgresql+psycopg://` and `mysql+pymysql://` respectively, percent-encode
   credentials and use the same MySQL TLS settings as the application.
   Rehearse first with a disposable, empty schema and omit the production flag.
   For the empty `simplelogin` schema, run the following command.

   ```bash
   uv run --locked --with 'psycopg[binary]' python -m scripts.pg_to_mysql_transform --apply --allow-production-schema
   ```

   The transform runs Alembic itself, copies rows in batches, checks
   foreign keys, generated fields and checksums, then advances identity
   counters. It refuses existing tables. If it fails, keep writers stopped.
   MySQL schema changes can persist on failure. Inspect the failed copy and
   retry on a new empty schema. Require `VALIDATION OK` and reconcile counts.
3. On Alpha, follow the [mail routing runbook](fork-and-deployment.md#mail-routing-on-alpha).
   For other Postfix hosts using direct MySQL maps, run
   `scripts/oci-mysql-postfix-grant.sql` as the administrator **after**
   `custom_domain` exists. Install `postfix-mysql` and adapt both
   `scripts/postfix-mysql-*.cf` templates, including host, CA path, password
   and service domain. Use the certificate hostname for the managed endpoint.
   Install as `/etc/postfix/mysql-*.cf` with mode `0640 root:postfix`.
   Configure `proxy:mysql:` maps and verify both with `postmap -q` as the
   Postfix user. Test a configured domain and an unknown domain.
4. Set `DB_URI` in the protected environment file. For example,
   `mysql+pymysql://sl_app:REPLACE@DB_HOST:3306/simplelogin?ssl_ca=/etc/ssl/oci-mysql-ca.pem&ssl_check_hostname=true`.
   Preserve the existing application secrets, DKIM selector and unsent directory.
   Keep the old PostgreSQL container and data stopped with restart disabled for
   the rollback window.

## 4. Verify before switching traffic

Start only the new web and mail handlers with the protected MySQL
configuration. Check readiness, schema revision, row counts and access to
existing aliases. Verify SMTP routing before resuming the job runner and
curated schedule. Restore web access and release deferred delivery.
Monitor both Postfix and the saved-message queue.

If verification fails before enabling new writes, stop all new writers,
restore the old Postfix maps and application configuration and restart the
original PostgreSQL deployment. After the first write on MySQL, reconcile
new data before switching back.
