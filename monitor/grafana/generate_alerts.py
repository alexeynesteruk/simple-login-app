"""Generate Grafana's overview and linked alerts from the same PromQL.

Adapted from simple-login/app@3cf77897 for the fork's Prometheus backend.
Run with the project's development dependencies. See docs/grafana.md.
"""

import argparse
import json
import re
from dataclasses import dataclass
from pathlib import Path

import yaml

DASHBOARD_UID = "simplelogin-overview"
OUT_DIR = Path(__file__).resolve().parent


@dataclass(frozen=True)
class Alert:
    uid: str
    threshold: int
    duration: str
    summary: str
    op: str = "gt"
    severity: str = "warning"
    no_data: str = "OK"


@dataclass(frozen=True)
class Panel:
    id: int
    title: str
    expr: str
    legend: str = "{{instance}}"
    unit: str = "short"
    alert: Alert | None = None


def panels(job, prefix, mysql_warning):
    selector = f'job="{job}"'
    namespace = f"{prefix}_" if prefix else ""

    def metric(name, labels=""):
        match = selector + (f",{labels}" if labels else "")
        return f"{namespace}custom_{name}{{{match}}}"

    def mean(name):
        # record_metric emits histograms, even for quantities such as queue
        # lengths. A counter rate alone would measure collection frequency.
        total = metric(name + "_sum")
        count = metric(name + "_count")
        return f"rate({total}[5m]) / (rate({count}[5m]) > 0)"

    versions = metric("event_serviceversion_total")
    http = metric("event_httpresponsestatus_total")
    errors = metric("event_httpresponsestatus_total", 'code=~"5.."')
    db_alert = (
        Alert(
            "mysql-connections",
            mysql_warning,
            "10m",
            "Check the shared MySQL connection budget and idle clients.",
        )
        if mysql_warning is not None
        else None
    )

    yield (
        "Deployment",
        [
            Panel(
                10,
                "Prometheus scrape health",
                f"up{{{selector}}}",
                alert=Alert(
                    "target-down",
                    1,
                    "3m",
                    "Check target reachability, the metrics listener and bearer token.",
                    op="lt",
                    severity="critical",
                    no_data="Alerting",
                ),
            ),
            Panel(
                11,
                "Reporting targets by release",
                f"count by (service, version) ({versions}) / on (service) group_left "
                f"count by (service) ({versions})",
                "{{service}} · {{version}}",
                "percentunit",
            ),
        ],
    )
    yield (
        "Web and mail",
        [
            Panel(
                20,
                "Web requests per second",
                f"sum by (code) (rate({http}[5m]))",
                "HTTP {{code}}",
                "reqps",
            ),
            Panel(
                21,
                "HTTP 5xx responses · 5 min",
                f"sum(increase({errors}[5m]))",
                "5xx",
                alert=Alert(
                    "http-errors",
                    5,
                    "2m",
                    "Check the web application and reverse proxy logs.",
                ),
            ),
            Panel(
                22,
                "Incoming messages per second",
                f"sum(rate({metric('number_incoming_email_count')}[5m]))",
                "Incoming",
                "ops",
            ),
            Panel(
                23,
                "Mean email handling time · 5 min",
                mean("email_handler_time"),
                unit="s",
            ),
            Panel(
                24, "Mean SMTP send time · 5 min", mean("smtp_sending_time"), unit="s"
            ),
            Panel(
                25,
                "SMTP errors · 5 min",
                f"sum by (instance) (increase({metric('event_smtperror_total')}[5m]))",
                alert=Alert(
                    "smtp-errors",
                    3,
                    "2m",
                    "Check SMTP connectivity and saved messages awaiting retry.",
                ),
            ),
        ],
    )
    yield (
        "Background jobs and MySQL",
        [
            Panel(
                30,
                "Job attempts · 5 min",
                f"sum by (result) (increase({metric('event_jobprocessed_total')}[5m]))",
                "{{result}}",
            ),
            Panel(
                31,
                "Mean MySQL connections · 5 min",
                mean("nb_db_connections"),
                alert=db_alert,
            ),
            Panel(32, "Mean runnable jobs · 5 min", mean("jobs_to_run")),
            Panel(
                33,
                "Mean failed jobs · 5 min",
                mean("failed_jobs"),
                alert=Alert(
                    "failed-jobs",
                    0,
                    "5m",
                    "Inspect failed jobs and their attempt counts.",
                ),
            ),
        ],
    )
    yield (
        "Optional collectors",
        [
            Panel(
                40, "Mean active Postfix queue · 5 min", mean("postfix_active_queue")
            ),
            Panel(
                41,
                "Mean deferred Postfix queue · 5 min",
                mean("postfix_deferred_queue"),
                alert=Alert(
                    "mail-deferred",
                    10,
                    "15m",
                    "Inspect the Postfix queue and upstream delivery errors.",
                ),
            ),
            Panel(
                42,
                "Mean pending sync events · 5 min",
                mean("sync_events_pending_to_process"),
            ),
            Panel(43, "Mean failed sync events · 5 min", mean("sync_events_failed")),
            Panel(
                44,
                "Mean incoming Postfix queue · 5 min",
                mean("postfix_incoming_queue"),
            ),
            Panel(
                45,
                "PGP signing key lifetime",
                metric("pgp_sender_key_seconds_until_expiry") + " / 86400",
                unit="d",
                alert=Alert(
                    "pgp-expiry",
                    30,
                    "5m",
                    "Renew the PGP sender signing key before it expires.",
                    op="lt",
                ),
            ),
        ],
    )


def graph(panel, datasource, x, y):
    defaults = {
        "unit": panel.unit,
        "color": {"mode": "palette-classic"},
        "custom": {
            "lineWidth": 2,
            "fillOpacity": 7,
            "showPoints": "never",
            "spanNulls": False,
        },
    }
    if alert := panel.alert:
        color = "red" if alert.severity == "critical" else "orange"
        base, above = ("green", color) if alert.op == "gt" else (color, "green")
        defaults["thresholds"] = {
            "mode": "absolute",
            "steps": [
                {"color": base, "value": None},
                {"color": above, "value": alert.threshold},
            ],
        }
        defaults["custom"]["thresholdsStyle"] = {"mode": "line"}
    return {
        "id": panel.id,
        "type": "timeseries",
        "title": panel.title,
        "gridPos": {"h": 8, "w": 12, "x": x, "y": y},
        "datasource": datasource,
        "targets": [
            {
                "refId": "A",
                "datasource": datasource,
                "expr": panel.expr,
                "legendFormat": panel.legend,
                "range": True,
            }
        ],
        "fieldConfig": {"defaults": defaults, "overrides": []},
        "options": {
            "legend": {
                "displayMode": "list",
                "placement": "bottom",
                "showLegend": True,
            },
            "tooltip": {"mode": "multi", "sort": "desc"},
        },
    }


def alert_rule(panel, datasource):
    alert = panel.alert
    comparison = "above" if alert.op == "gt" else "below"
    return {
        "uid": "sl-" + alert.uid,
        "title": "SimpleLogin · " + panel.title,
        "condition": "B",
        "data": [
            {
                "refId": "A",
                "relativeTimeRange": {"from": 600, "to": 0},
                "datasourceUid": datasource["uid"],
                "model": {
                    "refId": "A",
                    "datasource": dict(datasource),
                    "expr": panel.expr,
                    "instant": True,
                    "range": False,
                },
            },
            {
                "refId": "B",
                "relativeTimeRange": {"from": 0, "to": 0},
                "datasourceUid": "__expr__",
                "model": {
                    "refId": "B",
                    "datasource": {"type": "__expr__", "uid": "__expr__"},
                    "type": "threshold",
                    "expression": "A",
                    "conditions": [
                        {"evaluator": {"type": alert.op, "params": [alert.threshold]}}
                    ],
                },
            },
        ],
        "for": alert.duration,
        "noDataState": alert.no_data,
        "execErrState": "Error",
        "labels": {"service": "simplelogin", "severity": alert.severity},
        "annotations": {
            "summary": f"{panel.title} {comparison} {alert.threshold} for {alert.duration}.",
            "description": alert.summary,
            "__dashboardUid__": DASHBOARD_UID,
            "__panelId__": str(panel.id),
        },
    }


def build(
    *,
    datasource_uid="prometheus",
    job="simplelogin",
    prefix="simplelogin",
    mysql_warning=None,
):
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,40}", datasource_uid):
        raise ValueError("Invalid Grafana data source UID")
    if not re.fullmatch(r"[a-zA-Z0-9_./:-]+", job):
        raise ValueError("Invalid Prometheus job name")
    if prefix and not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]*", prefix):
        raise ValueError("Invalid Prometheus metric prefix")
    if mysql_warning is not None and mysql_warning < 1:
        raise ValueError("MySQL warning level must be positive")

    datasource = {"type": "prometheus", "uid": datasource_uid}
    charts = [
        {
            "id": 1,
            "type": "alertlist",
            "title": "Active alerts",
            "gridPos": {"h": 5, "w": 24, "x": 0, "y": 0},
            "options": {
                "dashboardAlerts": True,
                "showInstances": True,
                "viewMode": "list",
                "stateFilter": {
                    "firing": True,
                    "pending": True,
                    "noData": True,
                    "error": True,
                    "normal": False,
                },
            },
        }
    ]
    rules = []
    y = 5
    for row_id, (title, row) in enumerate(panels(job, prefix, mysql_warning), start=2):
        charts.append(
            {
                "id": row_id,
                "type": "row",
                "title": title,
                "collapsed": False,
                "panels": [],
                "gridPos": {"h": 1, "w": 24, "x": 0, "y": y},
            }
        )
        y += 1
        for index, panel in enumerate(row):
            charts.append(
                graph(panel, datasource, (index % 2) * 12, y + (index // 2) * 8)
            )
            if panel.alert:
                rules.append(alert_rule(panel, datasource))
        y += ((len(row) + 1) // 2) * 8
    dashboard = {
        "uid": DASHBOARD_UID,
        "title": "SimpleLogin operations",
        "tags": ["simplelogin", "prometheus"],
        "timezone": "utc",
        "graphTooltip": 1,
        "refresh": "1m",
        "schemaVersion": 39,
        "time": {"from": "now-6h", "to": "now"},
        "panels": charts,
    }
    group = {
        "orgId": 1,
        "name": "simplelogin",
        "folder": "SimpleLogin",
        "interval": "1m",
        "rules": rules,
    }
    return dashboard, {"apiVersion": 1, "groups": [group]}


def generate(output, **settings):
    dashboard, alerts = build(**settings)
    output.mkdir(parents=True, exist_ok=True)
    (output / "simplelogin-overview.json").write_text(
        json.dumps(dashboard, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    (output / "simplelogin-alert-rules.yaml").write_text(
        "# Generated by monitor/grafana/generate_alerts.py\n"
        + yaml.safe_dump(alerts, sort_keys=False, allow_unicode=True, width=150),
        encoding="utf-8",
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=OUT_DIR)
    parser.add_argument("--datasource-uid", default="prometheus")
    parser.add_argument("--job", default="simplelogin")
    parser.add_argument("--prefix", default="simplelogin")
    parser.add_argument(
        "--mysql-warning",
        type=int,
        help="Alert above this many mean MySQL connections for 10 minutes",
    )
    args = vars(parser.parse_args())
    try:
        generate(args.pop("output"), **args)
    except ValueError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
