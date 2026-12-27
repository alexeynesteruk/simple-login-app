"""Check the generated dashboard against the app's actual Prometheus exporter."""

import json
import re

import pytest
import yaml
from prometheus_client import CollectorRegistry

from monitor.grafana.generate_alerts import OUT_DIR, build, generate


def test_checked_in_grafana_files_are_current(tmp_path):
    generate(tmp_path)
    for filename in ("simplelogin-overview.json", "simplelogin-alert-rules.yaml"):
        assert (tmp_path / filename).read_bytes() == (OUT_DIR / filename).read_bytes()


def test_default_rules_match_dashboard_and_route_optional_collectors():
    dashboard = json.loads((OUT_DIR / "simplelogin-overview.json").read_text())
    alerts = yaml.safe_load((OUT_DIR / "simplelogin-alert-rules.yaml").read_text())
    assert alerts["apiVersion"] == 1
    panels = {p["id"]: p for p in dashboard["panels"]}
    assert len(panels) == len(dashboard["panels"])
    rules = alerts["groups"][0]["rules"]
    assert len({rule["uid"] for rule in rules}) == len(rules) == 6
    for rule in rules:
        links = rule["annotations"]
        assert links["__dashboardUid__"] == dashboard["uid"]
        panel = panels[int(links["__panelId__"])]
        query, condition = rule["data"]
        assert query["model"]["expr"] == panel["targets"][0]["expr"]
        assert query["datasourceUid"] == panel["datasource"]["uid"]
        assert query["model"]["instant"] and not query["model"]["range"]
        assert condition["model"]["expression"] == query["refId"]
        assert condition["refId"] == rule["condition"]
        assert condition["datasourceUid"] == "__expr__"
        evaluator = condition["model"]["conditions"][0]["evaluator"]
        steps = panel["fieldConfig"]["defaults"]["thresholds"]["steps"]
        assert evaluator["params"] == [steps[1]["value"]]
        assert (steps[0]["color"] == "green") == (evaluator["type"] == "gt")
        expected = "Alerting" if rule["uid"] == "sl-target-down" else "OK"
        assert rule["noDataState"] == expected
        assert rule["execErrState"] == "Error"


@pytest.mark.parametrize("prefix", ["simplelogin", "aliases", ""])
def test_queries_use_exported_metrics(prefix):
    from app.metrics.prometheus_backend import PrometheusBackend

    registry = CollectorRegistry()
    backend = PrometheusBackend(registry, prefix=prefix)
    for name in (
        "number_incoming_email",
        "email_handler_time",
        "smtp_sending_time",
        "nb_db_connections",
        "jobs_to_run",
        "failed_jobs",
        "postfix_incoming_queue",
        "postfix_active_queue",
        "postfix_deferred_queue",
        "sync_events_pending_to_process",
        "sync_events_failed",
    ):
        backend.record_metric(f"Custom/{name}", 1)
    backend.set_gauge("Custom/pgp_sender_key_seconds_until_expiry", 86400)
    backend.record_event("HttpResponseStatus", {"code": 500})
    backend.record_event("SmtpError", {"error": "TimeoutError"})
    backend.record_event("ServiceVersion", {"service": "app", "version": "v1"})
    backend.record_event("JobProcessed", {"job": "test", "result": "success"})
    names = {s.name for family in registry.collect() for s in family.samples}

    dashboard, alerts = build(
        datasource_uid="prom-dev", job="aliases-dev", prefix=prefix, mysql_warning=42
    )
    assert len(alerts["groups"][0]["rules"]) == 7
    db = next(
        rule
        for rule in alerts["groups"][0]["rules"]
        if rule["uid"] == "sl-mysql-connections"
    )
    reading, threshold = db["data"]
    assert "nb_db_connections_sum" in reading["model"]["expr"]
    assert "nb_db_connections_count" in reading["model"]["expr"]
    assert threshold["model"]["conditions"][0]["evaluator"]["params"] == [42]
    assert reading["datasourceUid"] == "prom-dev"
    for panel in dashboard["panels"]:
        for query in panel.get("targets", []):
            assert panel["datasource"]["uid"] == "prom-dev"
            assert 'job="aliases-dev"' in query["expr"]
            used = set(re.findall(r"(\w+)\{", query["expr"]))
            assert used and used <= names | {"up"}


@pytest.mark.parametrize(
    "settings",
    [
        {"job": 'bad"job'},
        {"prefix": "9invalid"},
        {"datasource_uid": "$uid"},
        {"mysql_warning": 0},
    ],
)
def test_invalid_options_are_rejected_before_writing(tmp_path, settings):
    with pytest.raises(ValueError):
        generate(tmp_path, **settings)
    assert not list(tmp_path.iterdir())
