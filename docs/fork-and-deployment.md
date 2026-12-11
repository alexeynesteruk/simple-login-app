# Fork status and deployment runbook

This fork (`alexeynesteruk/simple-login-app`) is a public GitHub fork of
`simple-login/app` (forks inherit the parent's visibility; it cannot be made
private while remaining a fork). It carries the full upstream history plus
locally merged upstream pull requests that were still open upstream at sync
time. Production runs on an Oracle Cloud ARM64 VM (`rescue-instance`,
`app.31415926.xyz`).

## Syncing with upstream

```bash
git remote add upstream https://github.com/simple-login/app.git   # once
git fetch upstream master
git merge --ff-only upstream/master   # or a regular merge once diverged
git push origin master
```

As of 2026-12-11 the fork is ~97 commits ahead of upstream (24 merged PRs +
2 fork-branch commits + fix commits) and 0 behind. Re-triage newly opened
upstream PRs before merging; several candidates need small fixes (see git
history for the pattern: cherry-pick, apply the fix as a follow-up commit,
run the targeted tests).

### CI note (fork gate)

`.github/workflows/main.yml`'s `build` job pushes images to Docker Hub with
upstream-only secrets (`DOCKER_USERNAME` / `DOCKER_PAT_TOKEN`). It is gated
with `github.repository == 'simple-login/app'`, so on this fork only `lint`
and `test` run. Without the gate every `master` push fails in
`docker/login-action` with "Username and password required".

## Production deployment (ARM64 VM + managed MySQL)

Target layout after the PostgreSQL → MySQL migration:

- Database: the existing free OCI MySQL HeatWave instance in
  `oraclebusload742` (`MySQL.Free`, private endpoint `10.0.1.187:3306`),
  schema `simplelogin`, application user `sl_app`, Postfix user
  `sl_postfix` (SELECT-only on `custom_domain`). Provisioning template:
  `scripts/oci-mysql-provisioning.sql`. The instance's only accepted
  ingress must be TCP 3306 from the `rescue-instance` VNIC.
- Containers: `sl-app` (127.0.0.1:7777), `sl-email` (127.0.0.1:20381),
  `sl-job-runner`, `sl-cron` (yacron, `/home/ubuntu/simplelogin-crontab-selfhost.yml`).
  There is no `sl-db` container after cutover. All app containers on network
  `sl-network`, `--restart always`, image `simplelogin/app:<short-sha>`.
- Mounts: `~/simplelogin.env` → `/code/.env` (root-owned 0600),
  `~/dkim.key` / `~/dkim.pub.key`, `~/sl` → `/sl`, `~/sl/upload` → `/code/static/upload`.
- Build tree: `~/simplelogin-build-<short-sha>` (plain tree, no `.git`).

One-time PostgreSQL → MySQL cutover:

1. Restore the frozen dump into a disposable PostgreSQL database.
2. Run `scripts/oci-mysql-provisioning.sql` as the managed-instance admin
   (replace the password placeholders locally; never commit real secrets).
3. Add the single-host NSG/security-list ingress rule for TCP 3306 and
   verify reachability from `rescue-instance` plus a negative test from an
   unauthorized VCN host.
4. Run `scripts/pg_to_mysql_transform.py --apply` with `SOURCE_PG_DSN` and
   `TARGET_MYSQL_DSN` in the environment. It builds the checked-in MySQL
   Alembic baseline, copies normalized rows, resynchronizes every
   AUTO_INCREMENT from PostgreSQL sequence floors, and validates checksums
   and generated columns.
5. Install the templates in `scripts/postfix-mysql-*.cf` as
   `/etc/postfix/mysql-*.cf` (mode `0640 root:postfix`), point Postfix at
   `proxy:mysql:` maps, and verify with `postmap -q` as the `postfix` user.
6. Point `DB_URI` at the managed endpoint with TLS
   (`mysql+pymysql://sl_app:***@<managed-fqdn>:3306/simplelogin?ssl_ca=/etc/ssl/oci-mysql-ca.pem&ssl_check_hostname=true`),
   recreate the four app containers, and run the verification in step 5.
7. Keep the stopped PostgreSQL container/data for at least 14 days with
   restart disabled, then retire it after a final archived dump.

### 1. Backup (always first)

```bash
TS=$(date -u +%Y%m%dT%H%M%SZ); BK=~/backups/pre-<sha>-$TS; mkdir -p $BK
DBU=$(sudo grep "^DB_URI" ~/simplelogin.env | sed -E "s#.*://([^:]+):.*#\1#")
DBP=$(sudo grep "^DB_URI" ~/simplelogin.env | sed -E "s#.*://[^:]+:([^@]+)@.*#\1#")
sudo docker exec -e PGPASSWORD="$DBP" sl-db pg_dump -U "$DBU" -d simplelogin -Fc > $BK/db.dump
sudo tar czf $BK/config.tgz -C ~ simplelogin.env dkim.key dkim.pub.key simplelogin-crontab-selfhost.yml
sudo docker exec -i sl-db pg_restore -l < $BK/db.dump | head   # verify TOC
```

Copy `db.dump` + `config.tgz` off-host before continuing.

### 2. Build native ARM64 image

Clone the fork on the VM, then adapt the Dockerfile for ARM (the committed
Dockerfile pins `--platform=linux/amd64` and an x86_64 uv tarball):

```bash
git clone https://github.com/alexeynesteruk/simple-login-app.git ~/simplelogin-build-<sha>
cd ~/simplelogin-build-<sha>
sed -i "s|FROM --platform=linux/amd64 ubuntu:22.04|FROM ubuntu:22.04|" Dockerfile
sed -i "s|FROM node:10.17.0-alpine AS npm|FROM node:18-alpine AS npm|" Dockerfile
sed -i "s|uv-x86_64-unknown-linux-gnu.tar.gz|uv-aarch64-unknown-linux-gnu.tar.gz|g; s|/tmp/uv-x86_64-unknown-linux-gnu/|/tmp/uv-aarch64-unknown-linux-gnu/|g" Dockerfile
# set ARG UV_HASH to the aarch64 tarball hash for the pinned UV_VERSION
docker build -t simplelogin/app:<sha> .
```

Smoke-test the image with the full production mounts (env file, DKIM keys,
`/sl` — omitting any of them breaks imports):

```bash
sudo docker run --rm --network sl-network \
  -v /home/ubuntu/simplelogin.env:/code/.env:ro \
  -v /home/ubuntu/dkim.key:/dkim.key:ro \
  -v /home/ubuntu/dkim.pub.key:/dkim.pub.key:ro \
  -v /home/ubuntu/sl:/sl \
  simplelogin/app:<sha> python -c "import email_handler, server; print('imports OK')"
```

### 3. Migrate

```bash
sudo docker run --rm --network sl-network <same mounts> \
  simplelogin/app:<sha> alembic upgrade head
sudo docker run --rm --network sl-network <same mounts> \
  simplelogin/app:<sha> alembic current   # expect: <head> (head)
```

### 4. Recreate containers

Capture current params first (`docker inspect <c>` for Cmd, binds, ports,
network). Stop and **rename** the old containers to
`<name>-pre-<sha>` (rollback path), then `docker run -d` new ones with
identical params on the new image.

> **Restart-policy trap:** renamed rollback containers keep
> `--restart always`. On the next VM reboot they auto-start and steal ports
> 7777/20381 from the new containers (mixed-version mail handling).
> Always `docker update --restart=no <old>` before rebooting the VM.

### 5. Verify

```bash
curl -fsS https://app.31415926.xyz/health        # -> success
curl -fsS https://app.31415926.xyz/auth/login     # -> 200, SimpleLogin page
sudo docker exec sl-app python scripts/smtp_probe.py health --host sl-email --port 20381
sudo docker exec sl-app python scripts/smtp_probe.py ready  --host sl-email --port 20381
sudo docker logs --since 2m sl-app sl-email sl-job-runner | grep -iE "traceback|CRITICAL"
```

`/version` and `/git` show `dev` unless `app/build_info.py` is stamped at
build time (cosmetic only).

## VM package maintenance

- Ubuntu 22.04 LTS (supported to 2027-04), kernel `6.8.0-1071-oracle` or newer.
- `unattended-upgrades` is enabled (security origin; auto-reboot off), so
  security patches land automatically but **kernels accumulate a
  reboot-required flag**. Reboot every few months:
  `sudo apt-get upgrade -y && sudo reboot`, then re-verify per step 5 above.
- Docker Engine tracks the latest `docker-ce` jammy build. The managed
  MySQL instance provides its own platform backups (1-day automatic
  retention on the free shape); keep encrypted manual `mysqldump` copies
  off-host as the longer recovery point.

Last full VM/app update before the MySQL migration branch: 2026-12-11
(app `a5a9ea7b`, PostgreSQL alembic `c18048c40ed9`, Docker 29.10.2,
kernel 6.8.0-1071-oracle). The MySQL branch replaces the PostgreSQL
Alembic history with baseline `c3099496d35c` after the one-time transform;
do not run the PostgreSQL (`versions_pg`) and MySQL (`versions`) histories
against the same database.
