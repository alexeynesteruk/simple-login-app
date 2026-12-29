# SimpleLogin upstream review, December 27, 2026

The comparison starts at fork commit `69ff9754` and ends at
[upstream master at 3e41a968](https://github.com/simple-login/app/commit/3e41a968).
The common ancestor was `b946e9ff`. Git counted 104 fork-only commits and
18 upstream-only commits. The fork adapted these changes for MySQL and merged the upstream history
through `3e41a968` so future merges start from this sync.

The fork had one branch and no open pull requests. Upstream had 78 branch
heads and 65 open pull requests at review time.

## December 29 follow-up

The upstream default branch still pointed to `3e41a968`. The fork already
contained that commit. The [maintenance changes](../CHANGELOG) leave the
MySQL revision at `14fd8b2a0c73`.

## Included from upstream master

| Change | Source | Fork behavior |
| --- | --- | --- |
| Contact searches | [#2922](https://github.com/simple-login/app/pull/2922) | Filter before counting messages. Keep MySQL case-insensitive searches and break timestamp ties by log ID so a contact appears once. |
| Contact creation limit | [#2923](https://github.com/simple-login/app/pull/2923) | The API and dashboard share a budget of 100 attempts per user every six hours. Set `CONTACT_CREATION_LIMIT` to override it. |
| Monitoring | [#2924](https://github.com/simple-login/app/pull/2924), [#2925](https://github.com/simple-login/app/pull/2925) | Export signing key expiry and choose collectors with `MONITOR_*`. Keep MySQL connection counts. UpCloud reporting requires explicit opt-in. |
| Domain cleanup | [#2933](https://github.com/simple-login/app/pull/2933) | Audit automatic domain deletion and MX deactivation. Preserve the fork's DKIM and DMARC checks. |
| Mail loops | [#2934](https://github.com/simple-login/app/pull/2934) | Treat equivalent sender addresses as a potential loop. |
| Mobile sign-in | [#2937](https://github.com/simple-login/app/pull/2937) | Preserve the empty host in `auth.simplelogin:///` redirects. |
| Alias quota | [#2926](https://github.com/simple-login/app/pull/2926) | Warn only when the domain would otherwise create the alias. |
| Pricing | [#2930](https://github.com/simple-login/app/pull/2930) | Remove an expired 2024 promotion and its broken timestamp comparison. |

## Additional fixes

- [#2939](https://github.com/simple-login/app/pull/2939) checks both the state and the action before a Proton token exchange.
- [#2941](https://github.com/simple-login/app/pull/2941) honors explicit false values of `NOT_SEND_EMAIL`. Check this setting before rolling out.
- [#2927](https://github.com/simple-login/app/pull/2927), closed upstream, identified a race in scheduled deletions. The fork rechecks the due date under a MySQL row lock before deleting each account.

## Additional integrations adapted for this fork

| Change | Source | Fork behavior |
| --- | --- | --- |
| Signing keys | [#2938](https://github.com/simple-login/app/pull/2938) | The [setup script](key-generation.md) creates missing signing keys on request, preserves existing pairs and prints DNS records for the configured selector. |
| Dark mode | [#2597](https://github.com/simple-login/app/pull/2597) | Apply the saved preference before first paint. The header button works with a keyboard and leaves browser shortcuts available. |
| Sender blocking | [#2384](https://github.com/simple-login/app/pull/2384) | [Sender blocking](dashboard.md#sender-blocking) combines existing exact envelope-domain blocks with a new-contact option backed by sender patterns. Existing rules stay in place. |
| Job polling | [#2932](https://github.com/simple-login/app/pull/2932) | Reuse the worker app and release each batch's session before sleeping. Idle reads end with a commit. Failed jobs still roll back their uncommitted work. |

None of these integrations requires a schema change. The MySQL migration chain
remains separate from PostgreSQL fixes such as [#2929](https://github.com/simple-login/app/pull/2929).

## Branches worth tracking

| Upstream branch at review | Recommendation |
| --- | --- |
| [email-log-purge-hourly](https://github.com/simple-login/app/commit/2ca01e50) | Consider an hourly email-log task if the daily cleanup causes a load spike. Keep this fork’s MySQL ordered batch deletes. The branch uses PostgreSQL statement timeouts and changes the schedule for other cleanup work too. |
| [perf/mailbox-domain-index](https://github.com/simple-login/app/commit/d26293b2) and [contact indexes](https://github.com/simple-login/app/commit/49771e5b) | Already covered by the MySQL baseline. Check `ix_mailbox_verified_email_domain`, `ix_contact_user_id_id` and `ix_domain_deleted_alias_email` before considering changes. |
| [S3 IAM role support](https://github.com/simple-login/app/commit/57b0f29d) and [quarantine ownership on transfer](https://github.com/simple-login/app/commit/3ada906a) | Both behaviors already exist in the fork. |

The fork also already carries sender blocklists, Redis socket support, configurable DKIM selectors, the alias detail page, optional pricing and login footer settings. Its mail handler preserves automatic-response headers and rewrites message IDs in replies, covering [#2862](https://github.com/simple-login/app/pull/2862) and [#2866](https://github.com/simple-login/app/pull/2866).

## Upgrade checks

Compare the current database revision with the new image's Alembic head
using the [release procedure](fork-and-deployment.md#subsequent-releases).
The initial December 27 sync required the migration below. The follow-up
integrations use the same revision. Review mail settings and backups before
replacing services.

- Revision `14fd8b2a0c73` gives OAuth identifiers, registered redirects, partner IDs and selected tokens exact comparisons, including trailing spaces. Event and abuse archive payloads use MySQL `MEDIUMBLOB`. Allow time for table changes. Downgrading to `BLOB` cannot preserve payloads over 65,535 bytes.
- `NOT_SEND_EMAIL=true`, `1`, `yes`, `on` or an empty value suppresses delivery. **False, 0, no, off or an unset variable enables delivery.** Invalid values stop startup.
- Configure writable, persistent `SAVE_UNSENT_DIR` storage shared by the handler and retry job, or use `UNSENT_EMAIL_STORAGE=s3` with working job processing. When SMTP handoff and retry storage both fail, the handler asks Postfix to retry with 421. A retry covers the entire envelope and can repeat a successful recipient's delivery.
- Pending API logins using an old MFA key must restart after the upgrade. New MFA keys expire after five minutes. Existing API keys are unaffected.
- Users should reload any open security-key prompts after upgrading. New challenges last two minutes. Stored credentials retain their existing format. New passwords over 72 normalized UTF-8 bytes use Werkzeug PBKDF2-SHA256. Existing bcrypt passwords remain valid. An older application image will not recognize newly stored PBKDF2 passwords.
- Rebuild static assets with `npm ci` in `static/` with install scripts enabled. The install builds the browser Sentry bundle. The December 29 dashboard uses Bootstrap 5 JavaScript and jQuery 4. Rebuild the image with the matching templates, styles and scripts. Flask-Admin supplies its own Bootstrap 4 theme.
