# Fork status and deployment runbook

This fork (`alexeynesteruk/simple-login-app`) is a public GitHub fork of
`simple-login/app` (forks inherit the parent's visibility). It carries the full
upstream history plus locally merged pull requests that were still open
upstream at sync time.

## Dashboard build

Development and CI use Node 26.15.1 from [`.node-version`](../.node-version).
Update the pinned Alpine image in the Dockerfile at the same time. Run
`npm ci` and `npm test` in `static/`. Node builds the dashboard assets
and stays out of the Python runtime image. The application currently
requires Python 3.12.x as specified by `pyproject.toml`.

## December 29, 2026 deployment

VM-alpha runs the web app, email handler, job runner and scheduler on
ARM64 image [`simplelogin/app:5f746e8c0d10`](https://github.com/alexeynesteruk/simple-login-app/commit/5f746e8c0d1047cc56952fafa7198943ee62ee70).
The previous image was `2baf72a8b00a`. Production uses the `simplelogin`
schema on shared OCI MySQL HeatWave Free over a private TLS connection.
The release retained the December 27 Alembic revision `14fd8b2a0c73`.
It required no migration or key rotation.

The pre-deployment backup restored successfully in isolated MySQL 8.4.
All four services started automatically after a host reboot. The web and
SMTP readiness checks passed. The scheduler completed its next five-minute
retry job. The public health check returned `success`, and the version and
Git endpoints matched the image. Use the [service checks](#service-checks)
to verify the running build after later documentation commits.

## Mail and web routing

**The migration is complete.** Both `app.31415926.xyz` and
`smtp.31415926.xyz` have DNS-only A records for VM-alpha. The domain's MX
is `10 smtp.31415926.xyz`. The PTR matches the SMTP hostname and the single
SPF record is `v=spf1 mx ~all`. During the December 12 cutover,
forwarding and reverse-alias replies passed SPF, DKIM and DMARC at Gmail.
The former mail host was retired. Recovery depends on verified archives
and current MySQL backups.

Keep the custom-domain instructions in `simplelogin.env` aligned with
the live MX. The trailing dot makes the mail server a fully qualified name.

```dotenv
URL=https://app.31415926.xyz
EMAIL_DOMAIN=31415926.xyz
EMAIL_SERVERS_WITH_PRIORITY=[(10, "smtp.31415926.xyz.")]
DKIM_SELECTOR=dkim2026
```

The web host and the mail host have separate roles. Keep the web URL
unchanged when updating the MX. Recreate the four application containers
after changing the mounted environment file.

For a separate installation still running PostgreSQL, see the
[one-time import procedure](postgres-to-mysql.md). Production has already
completed that import.

## Syncing with upstream

The [changelog](../CHANGELOG) lists the deployed builds. The
[December 27 review](upstream-review.md) lists the selected upstream
changes and the [upgrade checks](upstream-review.md#upgrade-checks)
for installations still on `f19d65bc0c84`.

```bash
git remote add upstream https://github.com/simple-login/app.git   # once
git fetch upstream master
git log --left-right --oneline HEAD...upstream/master
git diff --stat HEAD...upstream/master
```

The December 27 sync includes upstream history through `3e41a968`. Review
future merges for PostgreSQL-only code and migrations. New revisions in
this fork extend the MySQL history under `migrations/versions/`.

### CI note (fork gate)

Both [SimpleLogin actions](../.github/workflows/main.yml) and [Build PR image](../.github/workflows/pr-image.yml) are disabled on this fork. Follow the [local test instructions](../CONTRIBUTING.md#run-tests) before releasing.

If the main workflow resumes, lint and tests can run on this fork. Its publish job requires the upstream repository `simple-login/app`. The separate PR workflow can publish to `simplelogin/app-ci` when a maintainer applies the `build-image` label. Confirm the target registry before enabling it.

## VM-alpha operations

The live Compose manifest is `/opt/simplelogin/compose.yaml` on VM-alpha.
[The repository manifest](../deploy/vm-alpha/compose.yaml) expects the
private Docker bridge `sl-alpha`, the existing shared `vm-alpha-app-edge`
network, a protected `.env` containing `SL_RELEASE` and `SL_MYSQL_IP`, and
the files listed in its volume mounts.
Keep those runtime files outside Git. Use the same bridge and gateway after
a host restart. Only the application network can submit mail on its gateway.

- Web and mail ingress listen on loopback ports 17777 and 20381. The web
  worker and the email handler have separate readiness checks.
- Each application container uses the same pinned native ARM64 image and
  managed MySQL schema. The database certificate name is mapped to its private
  endpoint inside the containers. The current certificate name is
  `MySQL_Endpoint_Server`. Match the hostname in `DB_URI` to the certificate
  and keep CA and identity checks enabled. The application account has
  privileges on the SimpleLogin schema alone.
- OpenID keys live in the persistent data mount. Follow the
  [OpenID setup procedure](key-generation.md#openid-on-vm-alpha) when
  provisioning or recovering a host. Preserve the pair during upgrades.
  The DKIM files have independent read-only mounts.
- The shared Caddy proxy reaches only the web container at `sl-web:7777`.
  [The Caddy site](../deploy/vm-alpha/Caddyfile.fragment) is active and
  can be tested directly with the correct TLS hostname. Certbot on Alpha
  manages a certificate covering both the web and SMTP names. Its
  [deploy hook](../deploy/vm-alpha/deploy-cert) checks both names and the
  key pair, installs the renewed files and reloads Caddy and Postfix.
  Preserve the ACME webroot routes for both names on Alpha. The old
  host's separate renewal for the web name has been retired.
- The scheduler runs daily metrics and the five-minute retry of unsent
  messages. Keep the curated file mounted. The upstream schedule includes
  destructive maintenance such as permanent trash removal.
- All four containers submit to the private bridge gateway on port 25.
  Postfix on Alpha delivers inbound mail to the local email handler on
  loopback port 20381. It sends directly to destination MX servers with
  an empty `relayhost`. Public TCP 25 and 587 are restricted to
  Alpha's VNIC. Submission on 587 requires STARTTLS and authenticated SASL.
- Keep `sl-alpha-relay.service` disabled. Its temporary listener on 2525,
  forwarding key authorization and old Nginx and Postfix routes are retired.
  Recovery archives made before the switch contain the former relay settings.
  Check `postconf relayhost myhostname` after any restore.

### Mail routing on Alpha

Postfix uses the same `hash:/etc/postfix/sl-domains` table for
`relay_domains` and `transport_maps`. The [synchronizer](../deploy/vm-alpha/sync-mail-domains.py)
reads the verified custom domains over TLS using a separate MySQL account
with [SELECT on custom_domain](../scripts/oci-mysql-postfix-grant.sql).
The primary domain is always included. The synchronizer validates the
new table before replacing the active database. A failed query leaves the
last verified routes in use. Check the timer and its last result whenever
domains change.

On a new host, install `postfix`, `python3-pymysql`, `sasl2-bin` and the
Cyrus SASL modules for LOGIN, PLAIN and sasldb. Restore the protected
submission database and chroot copy. Keep port 25 free of SASL and
require TLS before authentication on port 587. Limit trusted clients to
loopback and the private SL bridge. Never add the entire VCN to `mynetworks`.

Map the verified MySQL certificate hostname to the private DB address
in the host's `/etc/hosts`. Install the CA at `/etc/ssl/oci-mysql-ca.pem`.
Substitute the source VM's private IP and unique credentials in a private
copy of [the provisioning SQL](../scripts/oci-mysql-provisioning.sql).
Keep the lookup password in `/etc/simplelogin-postfix/mysql.password`
with root ownership and mode 0600. Run the following from the checkout
as root when installing the domain synchronizer.

```bash
install -D -m755 deploy/vm-alpha/sync-mail-domains.py /usr/local/libexec/sl-mail-domains
install -m644 deploy/vm-alpha/sl-mail-domains.{service,timer} /etc/systemd/system/
systemctl daemon-reload
systemctl start sl-mail-domains.service
postmap -q 31415926.xyz hash:/etc/postfix/sl-domains
systemctl enable --now sl-mail-domains.timer
```

### Service checks

Use the deployed commit when investigating a production issue. A push to
`main` alone does not replace the running image. Run these checks on Alpha
with administrative privileges.

```bash
cd /opt/simplelogin
docker compose config --quiet
docker compose ps
docker compose images
cat release
grep '^SL_RELEASE=' .env
docker exec sl-app python -c 'from app.build_info import SHA1, VERSION; print(SHA1, VERSION)'
docker exec sl-app python -m scripts.http_probe
docker exec sl-email python scripts/smtp_probe.py health
docker exec sl-email python scripts/smtp_probe.py ready
docker exec sl-app alembic current
docker logs --timestamps --since "$(docker inspect -f '{{.State.StartedAt}}' sl-cron)" sl-cron 2>&1 |
  grep -F 'SimpleLogin send unsent emails: reporting success' | tail -1
find data/unsent -maxdepth 1 -type f | wc -l
if test -d data/unsent/failed; then find data/unsent/failed -type f | wc -l; fi
systemctl is-active postfix@- sl-mail-domains.timer certbot.timer
systemctl show sl-alpha-relay.service -p ActiveState -p UnitFileState
systemctl show sl-mail-domains.service -p Result -p ExecMainExitTimestamp
postfix check
postconf myhostname relayhost
postqueue -p
postmap -q 31415926.xyz hash:/etc/postfix/sl-domains
dig +short MX 31415926.xyz
dig +short A smtp.31415926.xyz
dig +short -x "$(dig +short A smtp.31415926.xyz | head -1)"
curl -fsS https://app.31415926.xyz/health
curl -fsS https://app.31415926.xyz/version
curl -fsS https://app.31415926.xyz/git
curl -fsS --resolve app.31415926.xyz:443:127.0.0.1 https://app.31415926.xyz/version
```

Expect the old relay to be inactive and disabled. Postfix should report
`myhostname = smtp.31415926.xyz`, an empty `relayhost`, and the local
transport `smtp:[127.0.0.1]:20381` for the domain. Check that the release
tag reported by `/version` matches `SL_RELEASE` and the image tag for all
four services. The full commit at `/git` should match `SHA1` in the image.
During rollout, `release` retains the previous tag until verification passes.
Wait for a successful retry job since the scheduler last started. Compare
the Postfix queue and retry storage with their pre-release state. The
scheduler skips the `failed/` archive, so count active files separately.

After an OpenID key change, verify a test signature using the public key
at `/jwks` and confirm that the DKIM files are unchanged.

### Backups and restore checks

Keep database credentials, keys, SQL dumps, and uploaded files private.
Before each release, make a consistent encrypted backup of the SimpleLogin
schema and persistent files and verify the restore. Use a protected MySQL
option file with certificate verification for logical backups. Leave the
other schemas on the shared service untouched.

```bash
set -euo pipefail
umask 077
dump="simplelogin-$(date -u +%Y%m%dT%H%M%SZ).sql.gz.gpg"
mysqldump --defaults-extra-file="$HOME/.simplelogin-mysql.cnf" \
  --single-transaction --no-tablespaces --set-gtid-purged=OFF \
  --column-statistics=0 --hex-blob simplelogin | gzip -c | \
  gpg --symmetric --cipher-algo AES256 --compress-algo none --output "$dump"
gpg --decrypt "$dump" | gzip -t
```

Run the example on a backup host with the MySQL client, GnuPG, the private
endpoint mapping, a CA bundle and `ssl-mode=VERIFY_IDENTITY`. Store the
passphrase separately. Keep an encrypted copy of `data/`, both environment
files, signing keys, CA certificate, Compose manifest, `release` and the
curated schedule. Refresh this copy after a key or configuration change.

Restore the database into an isolated MySQL 8.4 instance. Compare its
Alembic revision, table count and alias count with the source at backup
time. Check that the restored signing pair matches and that private files
retain owner-only access. Keep a verified copy off the VM.

### Subsequent releases

Run the [local tests](../CONTRIBUTING.md#run-tests), commit the release on
`main` and push it to the fork. Build from the exact published commit.
The build host needs Bash, Git, Python 3 and tar. Use a clean Git archive
to keep local configuration and untracked files out of the build context.
Set `ALPHA` to the SSH destination for VM-alpha.

```bash
set -euo pipefail
git fetch origin main
test "$(git branch --show-current)" = main
test -z "$(git status --porcelain)"
REV=$(git rev-parse HEAD)
test "$REV" = "$(git rev-parse origin/main)"
SHA=${REV:0:12}
BUILD_DIR=$(mktemp -d)
git archive "$REV" | tar -x -C "$BUILD_DIR"
"$BUILD_DIR/scripts/generate-build-info.sh" "$REV" "$SHA"
```

For a native build on Alpha, stream a gzip-compressed archive over SSH.
Compression lets BuildKit recognize the context even if the archive starts
with macOS extended metadata.

```bash
COPYFILE_DISABLE=1 tar -C "$BUILD_DIR" -czf - . | ssh "$ALPHA" \
  "sudo docker build --platform linux/arm64 --label org.opencontainers.image.revision=$REV -t simplelogin/app:$SHA -"
ssh "$ALPHA" "sudo docker image inspect --format '{{.Architecture}} {{index .Config.Labels \"org.opencontainers.image.revision\"}}' simplelogin/app:$SHA"
```

Confirm `arm64` and the full Git commit. If you build on a separate Docker
host instead, use the same prepared directory and transfer the image.

```bash
docker build --platform linux/arm64 --label "org.opencontainers.image.revision=$REV" \
  -t "simplelogin/app:$SHA" "$BUILD_DIR"
docker image inspect --format '{{.Id}} {{.Architecture}}' "simplelogin/app:$SHA"
```

For a transferred image, compare the ID and architecture with the local
output before proceeding.

```bash
docker save "simplelogin/app:$SHA" | gzip -1 | ssh "$ALPHA" 'sudo docker load'
ssh "$ALPHA" "sudo docker image inspect --format '{{.Id}} {{.Architecture}}' simplelogin/app:$SHA"
```

On Alpha, work as root in `/opt/simplelogin`. Save the previous `.env`,
`simplelogin.env` and `release` in a private backup directory. Retain the old
image. Set `SL_RELEASE` in `.env` to the new 12-character tag. Compare
`docker exec sl-app alembic current` with
`docker compose run --rm --no-deps app alembic heads`. Check for changes to
the Compose manifest, mounts and host services before replacing containers.

**Unchanged schema.** Skip the migration. Recreate one service at a time.
Allow for the 75-second shutdown grace period on each service. Postfix can
queue incoming mail while the handler restarts.

```bash
set -e
cd /opt/simplelogin
for service in app email job-runner cron; do
  docker compose up -d --no-deps --pull never --wait --wait-timeout 120 "$service"
done
docker compose ps
```

Compose checks readiness for the web and email containers. Verify that the
job runner and scheduler stay running without restarts and that the next
five-minute retry job succeeds. If startup fails, restore the previous
`SL_RELEASE` and recreate affected services with the previous image.
Preserve any newly provisioned signing keys and their paths during an image
rollback. Never restore a public development key as a production identity.

**Schema change.** Put the web interface into maintenance and defer SMTP
delivery on the mail host. Run `docker compose stop app email job-runner cron`.
Take and verify a final backup with writes stopped before running the
following commands. Keep restart disabled on any renamed rollback
containers so they cannot reclaim live ports on reboot.

```bash
cd /opt/simplelogin
docker compose config --quiet
docker compose run --rm --no-deps app alembic upgrade head
docker compose up -d app email
docker exec sl-app python -m scripts.http_probe
docker exec sl-email python scripts/smtp_probe.py ready
docker compose up -d job-runner cron
```

**After either path**, run the [service checks](#service-checks). Write the
verified Compose tag to `/opt/simplelogin/release`. Confirm existing aliases
before releasing deferred mail and restoring web access. Check the Postfix
queue, `data/unsent/`, the next retry cycle and a normal forward and reply.

After MySQL accepts writes, switching to the old PostgreSQL snapshot
would discard new activity. Reconcile any new data before rollback.
The older Message-ID unique index can reject valid current rows, and a
downgrade of the metric columns can lose precision.

### Retire the temporary relay

Completed December 12, 2026. This sequence is retained for a future
migration. Routine releases use the direct delivery configuration above.

1. Verify Alpha from an external host. TCP 25 must accept the primary
   domain and reject unauthorized relaying. TCP 587 must require STARTTLS
   and reject unauthenticated clients. Both must present a valid certificate.
   Check the HTTPS login, version and health on both origins.
2. Authorize the old and new public IPs in the single SPF record. Allow
   the prior TTL to expire before changing MX to `10 smtp.31415926.xyz`.
   The new MX hostname must be DNS-only. Retain the original web A record
   while the old IP sends mail because its PTR points to the web hostname.
3. Confirm Alpha's PTR resolves to `smtp.31415926.xyz`, its A record
   returns Alpha's IP, and outbound TCP 25 works. Verify the MX and SPF
   changes from independent resolvers. Check both queues and preserve the
   current relay setting. On Alpha only, run `postconf -X relayhost`,
   `postfix check` and `postfix reload`. Verify the public sender IP,
   forward and reply paths and Gmail authentication results. Restore the
   previous relay setting and reload if delivery fails.
4. Once the old outbound queue has drained, move the DNS-only web A record
   to Alpha. Wait for the previous TTL and check the web, SMTP and
   submission paths again. Confirm no client still depends on the old IP.
   Remove its SPF authorization. Keep the DKIM keys and selector intact.
5. Disable the SSH relay, close its temporary submission port and revoke
   the dedicated forwarding key once no traffic uses the old path.
   Preserve the direct port 25 bridge rule, the new certificate renewal hook,
   and the last verified recovery set. Verify the archive before repurposing
   the previous mail host.
