#!/usr/bin/env python3
"""Copy a frozen PostgreSQL database into the MySQL baseline schema.

This is an operator script for the one-time PostgreSQL -> MySQL migration.
It assumes the source dump has already been restored into a disposable
PostgreSQL database and that the caller supplies DSNs through the
environment (never command-line arguments, so passwords do not appear in
shell history or process listings):

    SOURCE_PG_DSN=postgresql+psycopg://user:pass@127.0.0.1:PORT/simplelogin \\
    TARGET_MYSQL_DSN=mysql+pymysql://user:pass@127.0.0.1:13306/simplelogin_test \\
    python -m scripts.pg_to_mysql_transform --apply

The operator environment also needs a PostgreSQL driver for the restored
source (for example: pip install "psycopg[binary]"). It is deliberately not
an application dependency of the MySQL branch.

Safety properties:
  * --apply is mandatory.
  * The target must be new or empty. Existing tables are never dropped.
    `simplelogin` requires --allow-production-schema.
  * MySQL GENERATED columns are never copied; MySQL recomputes them.
  * PostgreSQL's alias.ts_vector column is not copied (MySQL schema has no
    such column; alias search uses LIKE on note).
  * AUTO_INCREMENT values are reset from PostgreSQL sequence last_values,
    then raised above MAX(id) if necessary.
  * Row checksums are calculated over the copied, normalized columns.
  * Foreign-key checks are disabled only during the bulk load and restored
    immediately afterwards. Checksum, generated column and reference
    failures roll back the copied data (MySQL DDL remains).

The target schema is created with the checked-in MySQL Alembic baseline
(migrations/versions). This avoids any drift between metadata.create_all
and the migration that production will use.
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import decimal
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import sqlalchemy as sa

# app.models imports app.config, which requires the normal application
# environment at import time. Load the repository's non-production test
# configuration solely to make model metadata importable. The actual
# source/target engines below are built explicitly from SOURCE_PG_DSN and
# TARGET_MYSQL_DSN and never from this test configuration.
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / "tests" / "test.env")

from app.models import Base  # noqa: E402


FORBIDDEN_TARGET_DATABASES = {
    "information_schema",
    "mysql",
    "performance_schema",
    "sys",
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", required=True)
    parser.add_argument(
        "--allow-production-schema",
        action="store_true",
        help="allow the target database to be named simplelogin",
    )
    parser.add_argument("--batch-size", type=int, default=500)
    return parser.parse_args()


def canonical(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (bytes, bytearray, memoryview)):
        return "b64:" + base64.b64encode(bytes(value)).decode("ascii")
    if isinstance(value, dt.datetime):
        if value.tzinfo is not None:
            value = value.astimezone(dt.timezone.utc).replace(tzinfo=None)
        return value.isoformat(sep=" ", timespec="microseconds")
    if isinstance(value, dt.date):
        return value.isoformat()
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, decimal.Decimal):
        return format(value.normalize(), "f")
    if isinstance(value, float):
        return repr(value)
    return str(value)


def normalize(value: Any, column: sa.Column) -> Any:
    if value is None:
        return None
    if isinstance(column.type, sa.JSON):
        # Both databases are read as JSON text. Preserve JSON null vs SQL NULL
        # and scalar strings, while ignoring object key order and whitespace.
        return json.dumps(
            json.loads(value), sort_keys=True, separators=(",", ":"), ensure_ascii=False
        )
    if isinstance(value, dt.datetime) and value.tzinfo is not None:
        # Includes ArrowType, a TypeDecorator rather than a DateTime subclass.
        return value.astimezone(dt.timezone.utc).replace(tzinfo=None)
    if isinstance(column.type, sa.LargeBinary):
        if isinstance(value, (bytes, bytearray, memoryview)):
            return bytes(value)
        if isinstance(value, str) and value.startswith("\\x"):
            return bytes.fromhex(value[2:])
        return value
    if isinstance(column.type, sa.Boolean):
        return (
            value.lower() in {"t", "true", "1", "yes"}
            if isinstance(value, str)
            else bool(value)
        )
    if isinstance(column.type, sa.DateTime):
        if isinstance(value, str):
            try:
                value = dt.datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
            except ValueError:
                return value
        if isinstance(value, dt.datetime) and value.tzinfo is not None:
            return value.astimezone(dt.timezone.utc).replace(tzinfo=None)
        return value
    if isinstance(column.type, sa.Date):
        if isinstance(value, dt.datetime):
            return value.date()
        if isinstance(value, str):
            try:
                return dt.date.fromisoformat(value[:10])
            except ValueError:
                return value
        return value
    if isinstance(column.type, (sa.Integer, sa.BigInteger, sa.SmallInteger)):
        if isinstance(value, bool):
            return int(value)
        if isinstance(value, decimal.Decimal):
            return int(value)
        return value
    if isinstance(column.type, sa.Float) and isinstance(value, decimal.Decimal):
        return float(value)
    return value


class MigrationError(Exception):
    """Validation failure safe to display without including row data or DSNs."""


def check_source_schema(source_columns: set[tuple[str, str]]) -> None:
    expected = {
        (table.name, column.name)
        for table in Base.metadata.tables.values()
        for column in table.columns
        if column.computed is None
    }
    ignored = {("alias", "ts_vector"), ("alembic_version", "version_num")}
    missing = expected - source_columns
    extra = source_columns - expected - ignored
    if missing or extra:
        raise MigrationError(
            f"Unexpected PostgreSQL schema. Missing {sorted(missing)}. Extra {sorted(extra)}"
        )


def source_sequence_floors(conn: sa.Connection) -> dict[str, int]:
    # Renamed tables still own their old sequences (e.g. alias uses
    # gen_email_id_seq). Guessing from the name can reuse deleted IDs.
    rows = conn.execute(
        sa.text(
            """
        SELECT t.tablename, COALESCE(s.last_value, s.start_value - 1)
        FROM pg_tables t
        JOIN pg_sequences s ON s.schemaname = 'public'
          AND pg_get_serial_sequence(format('%I.%I', t.schemaname, t.tablename), 'id')
            = format('%I.%I', s.schemaname, s.sequencename)
        WHERE t.schemaname = 'public' AND t.tablename <> 'alembic_version'
          AND has_sequence_privilege(
              format('%I.%I', s.schemaname, s.sequencename), 'SELECT, USAGE'
          )
    """
        )
    )
    floors = dict(rows.all())
    missing = set(Base.metadata.tables) - floors.keys()
    if missing:
        raise MigrationError(
            f"No readable PostgreSQL ID sequence for {sorted(missing)}"
        )
    return floors


def mysql_target(dsn: str, allow_production: bool) -> sa.URL:
    target = sa.make_url(dsn)
    database = target.database
    if target.drivername not in {"mysql", "mysql+pymysql"}:
        raise MigrationError("Target DSN must be MySQL")
    if not database or not re.fullmatch(r"[0-9A-Za-z_]+", database):
        raise MigrationError("Unsafe target database name")
    if database.lower() in FORBIDDEN_TARGET_DATABASES:
        raise MigrationError("Refusing system database")
    if database.lower() == "simplelogin" and not allow_production:
        raise MigrationError("Target simplelogin requires --allow-production-schema")
    if {"database", "db"} & target.query.keys():
        raise MigrationError("Specify the target database only in the URL path")
    return target.set(drivername="mysql+pymysql")


def build_target_schema(target_url: sa.URL) -> None:
    """Never drop or migrate an existing populated database."""
    database = target_url.database
    server = sa.create_engine(target_url.set(database=""), poolclass=sa.pool.NullPool)
    with server.begin() as conn:
        conn.execute(
            sa.text(
                f"CREATE DATABASE IF NOT EXISTS `{database}` "
                "CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci"
            )
        )
        # SHOW TABLES also includes views. Check before running any migrations.
        if conn.execute(sa.text(f"SHOW TABLES FROM `{database}`")).first():
            raise MigrationError(f"Target database {database} is not empty")

    env = dict(os.environ)
    env["DB_URI"] = target_url.render_as_string(hide_password=False)
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        check=True,
        env=env,
        cwd=ROOT,
    )


def checksum_row(row: dict[str, Any]) -> bytes:
    # JSON framing distinguishes delimiters and literal "<NULL>" from SQL NULL.
    return json.dumps([canonical(value) for value in row.values()]).encode() + b"\n"


def copy_table(
    source: sa.Connection, target: sa.Connection, table: sa.Table, batch_size: int
) -> int:
    columns = [c for c in table.columns if c.computed is None]
    # Read JSON as text so psycopg doesn't turn JSON null into Python None.
    fields = ", ".join(
        f'CAST("{c.name}" AS text)' if isinstance(c.type, sa.JSON) else f'"{c.name}"'
        for c in columns
    )
    quoted = ", ".join(f"`{c.name}`" for c in columns)
    placeholders = ", ".join(f":{c.name}" for c in columns)
    select = sa.text(f'SELECT {fields} FROM public."{table.name}" ORDER BY id')
    insert = sa.text(f"INSERT INTO `{table.name}` ({quoted}) VALUES ({placeholders})")

    def normalized(row):
        return {
            c.name: normalize(value, c) for c, value in zip(columns, row, strict=True)
        }

    count = 0
    before = hashlib.sha256()
    after = hashlib.sha256()
    with source.execute(select.execution_options(yield_per=batch_size)) as rows:
        for batch in rows.partitions(batch_size):
            converted = [normalized(row) for row in batch]
            for row in converted:
                before.update(checksum_row(row))
            target.execute(insert, converted)
            count += len(converted)

    read_back = sa.text(f"SELECT {quoted} FROM `{table.name}` ORDER BY id")
    with target.execute(read_back.execution_options(yield_per=batch_size)) as rows:
        for row in rows:
            after.update(checksum_row(normalized(row)))
    if before.digest() != after.digest():
        raise MigrationError(f"Checksum mismatch in {table.name}")
    print(f"{table.name}: rows={count} checksum_match=True", flush=True)
    return count


def validate_target(conn: sa.Connection) -> None:
    # Re-enabling FOREIGN_KEY_CHECKS does not validate previously inserted rows.
    for table in Base.metadata.tables.values():
        for fk in table.foreign_keys:
            child, parent = fk.parent, fk.column
            orphan = (
                sa.select(child)
                .select_from(table.outerjoin(parent.table, child == parent))
                .where(child.is_not(None), parent.is_(None))
                .limit(1)
            )
            if conn.execute(orphan).first():
                raise MigrationError(f"Broken reference in {table.name}.{child.name}")
    for table in ("users", "mailbox"):
        if conn.execute(
            sa.text(
                f"SELECT 1 FROM `{table}` WHERE email_local_canonical IS NULL "
                "OR email_domain_lower IS NULL LIMIT 1"
            )
        ).first():
            raise MigrationError(f"Missing generated email fields in {table}")
    if conn.execute(
        sa.text(
            "SELECT 1 FROM custom_domain WHERE ownership_verified "
            "AND ownership_verified_domain IS NULL LIMIT 1"
        )
    ).first():
        raise MigrationError("Missing generated domain in custom_domain")


def migrate(source: sa.Connection, target_url: sa.URL, batch_size: int) -> None:
    source.execute(
        sa.text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
    )
    source_columns = source.execute(
        sa.text(
            "SELECT table_name, column_name FROM information_schema.columns "
            "WHERE table_schema = 'public'"
        )
    )
    check_source_schema(set(source_columns))
    floors = source_sequence_floors(source)
    build_target_schema(target_url)
    target = sa.create_engine(target_url, hide_parameters=True)
    count = 0
    with target.begin() as conn:
        conn.execute(sa.text("SET FOREIGN_KEY_CHECKS=0"))
        try:
            for name, table in sorted(Base.metadata.tables.items()):
                count += copy_table(source, conn, table, batch_size)
        finally:
            conn.execute(sa.text("SET FOREIGN_KEY_CHECKS=1"))
        validate_target(conn)

    # ALTER TABLE implicitly commits on MySQL. Only run after validation.
    with target.begin() as conn:
        for name in sorted(Base.metadata.tables):
            max_id = conn.execute(
                sa.text(f"SELECT COALESCE(MAX(id), 0) FROM `{name}`")
            ).scalar_one()
            start = max(floors[name], max_id, 0) + 1
            conn.execute(sa.text(f"ALTER TABLE `{name}` AUTO_INCREMENT={start}"))
    print(f"target_database={target_url.database}")
    print(f"rows_total={count}")
    print(f"tables_checked={len(floors)}")
    print("VALIDATION OK")


def main() -> int:
    args = parse_args()
    source_dsn = os.environ.get("SOURCE_PG_DSN")
    target_dsn = os.environ.get("TARGET_MYSQL_DSN")
    if not source_dsn or not target_dsn:
        print("SOURCE_PG_DSN and TARGET_MYSQL_DSN are required", file=sys.stderr)
        return 2
    try:
        target_url = mysql_target(target_dsn, args.allow_production_schema)
        source_url = sa.make_url(source_dsn)
        if source_url.get_backend_name() != "postgresql":
            raise MigrationError("Source DSN must be PostgreSQL")
        if source_url.drivername == "postgresql":
            source_url = source_url.set(drivername="postgresql+psycopg")
        with sa.create_engine(source_url).connect() as source:
            migrate(source, target_url, max(1, args.batch_size))
    except MigrationError as exc:
        print(f"VALIDATION FAILED: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
