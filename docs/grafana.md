# SimpleLogin monitoring with Grafana

The [overview dashboard](../monitor/grafana/simplelogin-overview.json) and
[Grafana-managed alert rules](../monitor/grafana/simplelogin-alert-rules.yaml)
share the same queries. The dashboard combines the service, release, mail and
alert panels from [upstream's Grafana branch](https://github.com/simple-login/app/commit/3cf77897)
with this fork's MySQL metrics. Installing the app alone leaves monitoring off
unless you configure Prometheus.

## Enable the collectors

Set these values in the protected application environment for services that
Prometheus will scrape. Replace the token with a random secret. Keep the same
token in a private file readable by Prometheus.

```dotenv
METRICS_BACKENDS=prometheus
PROMETHEUS_METRIC_PREFIX=simplelogin
PROMETHEUS_METRICS_TOKEN=replace-with-a-random-secret
METRICS_SERVER_PORT=9108
```

- The web app serves `/metrics` on its existing port. Gunicorn combines the
  workers' metrics automatically. Use `METRICS_BACKENDS=newrelic,prometheus`
  to retain an existing New Relic integration.
- The email handler, job runner and optional monitor each serve `/metrics` on
  port 9108 in their own containers. Every target requires a bearer token.
  Keep the worker ports private and restrict access to the web metrics path
  at the reverse proxy. Use TLS when crossing networks.
- The [VM-alpha manifest](../deploy/vm-alpha/compose.yaml) runs the web, mail,
  job and cron services. Cron has no persistent scrape target. The monitor
  is optional and supplies the MySQL, queue, sync, job backlog and PGP panels.

To run the optional collector, add the following service under `services` in
a private copy of that manifest. The `*sl` anchor is defined in the same file.
Recreate affected services after updating their environment.

```yaml
  monitoring:
    <<: *sl
    container_name: sl-monitoring
    command: ["python", "monitoring.py"]
    environment:
      MONITOR_POSTFIX: "false"
      MONITOR_DB_CONNECTIONS: "true"
      MONITOR_JOBS: "true"
      MONITOR_SYNC_EVENTS: "true"
      MONITOR_UPCLOUD_DB: "false"
```

Postfix runs on the host in this deployment. Enable `MONITOR_POSTFIX` only
where the collector can read the actual spool directories and run `ps`.
An inaccessible spool can look like an empty queue. Keep mail contents and
host process access out of the application containers.

## Configure Prometheus

Add a job like this to `scrape_configs`. The names assume Prometheus can
resolve the internal service addresses. Use your private targets and remove
the optional monitor entry if you do not run it. Assign a separate job to
each installation so metrics from other deployments stay separate.

```yaml
- job_name: simplelogin
  scrape_interval: 30s
  metrics_path: /metrics
  authorization:
    type: Bearer
    credentials_file: /etc/prometheus/secrets/simplelogin-token
  static_configs:
    - targets: ["sl-app:7777", "sl-email:9108", "sl-job-runner:9108"]
    - targets: ["sl-monitoring:9108"]  # optional
```

Check that `up{job="simplelogin"}` returns 1 for every configured target.
A 401 suggests a missing or mismatched token. A 404 on the web app can
indicate that Prometheus is disabled or the token is unset.

## Install the dashboard and alerts

The checked-in files use Grafana organization 1, Prometheus data source UID
`prometheus`, scrape job `simplelogin` and metric prefix `simplelogin`.
If your settings differ, generate both files together from the checkout.
The following example also enables the optional MySQL alert for a server
where 40 connected clients warrants investigation.

```bash
uv run --locked python monitor/grafana/generate_alerts.py \
  --datasource-uid my-prometheus --job simplelogin --prefix simplelogin \
  --mysql-warning 40 --output /tmp/simplelogin-grafana
```

1. Import `simplelogin-overview.json` through **Dashboards → New → Import**.
   Keep the UID `simplelogin-overview` so alerts link to the right panels.
2. Review thresholds before enabling notifications. Install
   `simplelogin-alert-rules.yaml` in Grafana's `provisioning/alerting/`
   directory and reload provisioning or restart Grafana. The rules go in
   the **SimpleLogin** folder. Route alerts by `service=simplelogin` and
   `severity=critical` or `severity=warning` using your notification policies.
3. Check **Alerting → Alert rules** and open a linked panel. Allow at least
   two collector samples for averages. The monitor samples once per minute.
   To change thresholds, edit the [generator](../monitor/grafana/generate_alerts.py)
   and regenerate both files. Provisioned resources use fixed UIDs, so
   use distinct UIDs before installing a second copy in the same Grafana org.

| Signal | Default alert condition | Duration |
| --- | --- | --- |
| Scrape availability | Target down or no targets reporting | 3 min |
| HTTP 5xx | More than 5 responses over 5 minutes | 2 min |
| SMTP handoff errors | More than 3 attempts with errors per instance over 5 minutes | 2 min |
| Failed jobs | Five-minute mean above zero | 5 min |
| Deferred Postfix queue | Five-minute mean above 10 messages | 15 min |
| PGP sender key | Fewer than 30 days remain | 5 min |
| MySQL connections | Five-minute mean exceeds `--mysql-warning`, disabled by default | 10 min |

MySQL reports server-wide `Threads_connected`, including clients from other
schemas. Set a threshold based on the shared server's connection budget.
Queue and connection metrics are histograms. Dividing the rate of their sum
by the rate of their sample count gives a rolling mean.

The release chart counts reporting targets per service and version. The web
app emits its version after handling traffic. Missing event counters, disabled
collectors and signing keys without an expiry can leave a panel blank. Only
the availability rule alerts on missing data. An SMTP handoff error can be
followed by a successful retry, so check the delivery logs before intervening.
