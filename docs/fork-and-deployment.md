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

## Production deployment (ARM64 VM)

Layout on the VM (`ubuntu@150.136.73.245`):

- Containers: `sl-app` (127.0.0.1:7777), `sl-email` (127.0.0.1:20381),
  `sl-job-runner`, `sl-cron` (yacron, `/home/ubuntu/simplelogin-crontab-selfhost.yml`),
  `sl-db` (postgres:16). All app containers on network `sl-network`,
  `--restart always`, image `simplelogin/app:<short-sha>`.
- Mounts: `~/simplelogin.env` → `/code/.env` (root-owned 0600),
  `~/dkim.key` / `~/dkim.pub.key`, `~/sl` → `/sl`, `~/sl/upload` → `/code/static/upload`.
- Build tree: `~/simplelogin-build-<short-sha>` (plain tree, no `.git`).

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
- Docker Engine tracks the latest `docker-ce` jammy build. Container images
  `postgres:16` / `redis:7-alpine` refresh on weekday pulls if desired;
  database data is dump-backed-up before any such change.

Last full update: 2026-12-11 (app `a5a9ea7b`, alembic `c18048c40ed9`,
Docker 29.10.2, kernel 6.8.0-1071-oracle). Deployed image predates the
CI-only commit `00f2e3c4` (workflow + whitespace; no runtime difference).
