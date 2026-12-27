# SimpleLogin guides

This fork uses MySQL 8.4. Start with the [deployment runbook](fork-and-deployment.md) for an existing installation.

| Task | Guides |
| --- | --- |
| Find a release | [Fork changelog](../CHANGELOG), [upgrade checks](upstream-review.md#upgrade-checks) |
| Set up a fresh server | [Prerequisites](../README.md#prerequisites), [DNS](../README.md#dns), [Docker](../README.md#docker), [Postfix](../README.md#postfix) |
| Generate OpenID and DKIM keys | [Signing key setup and recovery](key-generation.md) |
| Block unwanted mail or change the theme | [Dashboard settings and examples](dashboard.md) |
| Check a running release | [Container health, mail routing and release identity](fork-and-deployment.md#service-checks) |
| Develop locally | [Code map](code-structure.md), [dependencies](../CONTRIBUTING.md#install-dependencies), [running the app](../CONTRIBUTING.md#run-the-code-locally), [tests](../CONTRIBUTING.md#run-tests) |
| Review upstream changes | [December 2026 ports, follow-ups and upgrade checks](upstream-review.md) |
| Build or upgrade | [Container images](build-image.md), [release procedure](fork-and-deployment.md#subsequent-releases) |
| Import PostgreSQL data into an empty MySQL schema | [One-time migration](postgres-to-mysql.md) |
| Diagnose delivery problems | [Troubleshooting](troubleshooting.md), [Postfix TLS](postfix-tls.md), [SPF enforcement](enforce-spf.md) |
| Connect a client | [API endpoints](api.md), [OAuth](oauth.md) |

The [upstream upgrade notes](upgrade.md) apply to legacy PostgreSQL installations.
