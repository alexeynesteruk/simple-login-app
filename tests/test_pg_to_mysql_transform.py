from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest
import sqlalchemy as sa

from app.db import Session
from app.models import Base, Job
from scripts import pg_to_mysql_transform as transform


@pytest.mark.parametrize(
    "dsn",
    [
        "postgresql://localhost/test",
        "mysql://localhost/SYS",
        "mysql://localhost/MySQL",
        "mysql://localhost/not-valid",
        "mysql://localhost/SimpleLogin",
        "mysql://localhost/test?database=simplelogin",
    ],
)
def test_transform_rejects_unsafe_target(dsn):
    with pytest.raises(transform.MigrationError):
        transform.mysql_target(dsn, False)


def test_transform_target_uses_pymysql_and_keeps_encoded_credentials():
    url = transform.mysql_target(
        "mysql://user:p%40ss@localhost/simplelogin?ssl_ca=ca.pem", True
    )
    assert url.drivername == "mysql+pymysql"
    assert url.password == "p@ss"
    assert url.query["ssl_ca"] == "ca.pem"


def test_transform_never_replaces_an_existing_database(monkeypatch):
    server = MagicMock()
    conn = server.begin.return_value.__enter__.return_value
    conn.execute.return_value.first.return_value = ("users",)
    monkeypatch.setattr(sa, "create_engine", lambda *args, **kwargs: server)
    run = MagicMock()
    monkeypatch.setattr(transform.subprocess, "run", run)
    url = transform.mysql_target("mysql://localhost/simplelogin", True)
    with pytest.raises(transform.MigrationError, match="not empty"):
        transform.build_target_schema(url)
    run.assert_not_called()
    assert all("DROP" not in str(call.args[0]) for call in conn.execute.call_args_list)


def test_transform_requires_complete_source_before_building_target(monkeypatch):
    source = MagicMock()
    source.execute.return_value = []
    build = MagicMock()
    monkeypatch.setattr(transform, "build_target_schema", build)
    with pytest.raises(transform.MigrationError, match="Unexpected PostgreSQL schema"):
        transform.migrate(source, sa.make_url("mysql://localhost/test"), 1)
    build.assert_not_called()


def test_transform_detects_unmapped_columns():
    source = {
        (table.name, column.name)
        for table in Base.metadata.tables.values()
        for column in table.columns
        if column.computed is None
    }
    source.add(("alias", "ts_vector"))
    transform.check_source_schema(source)
    source.add(("alias", "unexpected"))
    with pytest.raises(transform.MigrationError, match="unexpected"):
        transform.check_source_schema(source)


def test_transform_framing_and_timezones():
    digest = transform.checksum_row
    assert digest({"a": "a|b", "b": "c"}) != digest({"a": "a", "b": "b|c"})
    assert digest({"a": "<NULL>"}) != digest({"a": None})
    created = datetime(2026, 1, 1, 12, tzinfo=timezone(timedelta(hours=-5)))
    assert transform.normalize(created, Job.created_at) == datetime(2026, 1, 1, 17)


def test_transform_json_roundtrip_in_batches(flask_client):
    # Simulate the raw JSON text selected from PostgreSQL, then read back
    # from real MySQL inside the same rollback-only transaction as the suite.
    source = MagicMock()
    rows = source.execute.return_value.__enter__.return_value
    now = datetime(2026, 1, 1)
    payloads = ['{"b":[true,2],"a":1}', '"true"', "null", None]
    batches = []
    for i, payload in enumerate(payloads, 1):
        values = dict(
            id=i,
            name="job",
            created_at=now,
            payload=payload,
            attempts=0,
            state=0,
            priority=50,
            taken=False,
        )
        batches.append([tuple(values.get(c.name) for c in Job.__table__.columns)])
    rows.partitions.return_value = batches
    Job.filter().delete()
    conn = Session.connection()
    assert transform.copy_table(source, conn, Job.__table__, 1) == len(batches)
    assert conn.execute(
        sa.text("SELECT JSON_TYPE(payload) FROM job ORDER BY id")
    ).scalars().all() == [
        "OBJECT",
        "STRING",
        "NULL",
        None,
    ]
