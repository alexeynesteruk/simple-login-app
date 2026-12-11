#!/usr/bin/env python3
"""Copy a frozen PostgreSQL database into the MySQL baseline schema.

This is an operator script for the one-time PostgreSQL -> MySQL migration.
It assumes the source dump has already been restored into a disposable
PostgreSQL database and that the caller supplies DSNs through the
environment (never command-line arguments, so passwords do not appear in
shell history or process listings):

    SOURCE_PG_DSN=postgresql+psycopg://user:pass@127.0.0.1:PORT/simplelogin \\
    TARGET_MYSQL_DSN=mysql+pymysql://user:pass@127.0.0.1:13306/simplelogin_test \\
    python scripts/pg_to_mysql_transform.py --apply

The operator environment also needs a PostgreSQL driver for the restored
source (for example: pip install "psycopg[binary]"). It is deliberately not
an application dependency of the MySQL branch.

Safety properties:
  * --apply is mandatory.
  * The target database is dropped/recreated only after its name has been
    validated. `simplelogin` requires --allow-production-schema.
  * MySQL GENERATED columns are never copied; MySQL recomputes them.
  * PostgreSQL's alias.ts_vector column is not copied (MySQL schema has no
    such column; alias search uses LIKE on note).
  * AUTO_INCREMENT values are reset from PostgreSQL sequence last_values,
    then raised above MAX(id) if necessary.
  * Row checksums are calculated over the copied, normalized columns.
  * Foreign-key checks are disabled only during the bulk load and restored
    immediately afterwards; generated-column nulls are reported.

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
import sys
from typing import Any

import sqlalchemy as sa

# app.models imports app.config, which requires the normal application
# environment at import time. Load the repository's non-production test
# configuration solely to make model metadata importable. The actual
# source/target engines below are built explicitly from SOURCE_PG_DSN and
# TARGET_MYSQL_DSN and never from this test configuration.
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / "tests" / "test.env")

from app.models import Base  # noqa: E402


GENERATED_COLUMNS = {
    ("alias", "ts_vector"),
    ("users", "email_local_canonical"),
    ("users", "email_domain_lower"),
    ("mailbox", "email_local_canonical"),
    ("mailbox", "email_domain_lower"),
    ("custom_domain", "ownership_verified_domain"),
}
IGNORED_SOURCE_TABLES = {"alembic_version"}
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


def canonical(value: Any) -> str:
    if value is None:
        return "<NULL>"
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
    if isinstance(value, (dict, list)):
        return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
    if isinstance(value, str):
        stripped = value.strip()
        if stripped[:1] in {"{", "["}:
            try:
                parsed = json.loads(stripped)
            except json.JSONDecodeError:
                pass
            else:
                return json.dumps(
                    parsed, sort_keys=True, separators=(",", ":"), default=str
                )
    if isinstance(value, decimal.Decimal):
        return format(value.normalize(), "f")
    if isinstance(value, float):
        return repr(value)
    return str(value)


def normalize(value: Any, column: sa.Column) -> Any:
    if value is None:
        return None
    if isinstance(column.type, sa.JSON):
        if isinstance(value, str):
            try:
                parsed = json.loads(value)
            except json.JSONDecodeError:
                return value
            value = parsed
        # Raw text() INSERTs bypass SQLAlchemy's JSON bind processor, and
        # PyMySQL cannot bind a dict directly. JSON text is accepted by
        # MySQL JSON columns and preserves the value exactly.
        return json.dumps(value, separators=(",", ":"), ensure_ascii=False, default=str)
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


def checksum_rows(rows: list[dict[str, Any]], columns: list[str]) -> str:
    rendered = sorted(
        "|".join(canonical(row.get(column)) for column in columns) for row in rows
    )
    return hashlib.sha256("\n".join(rendered).encode()).hexdigest()


def build_target_schema(target_url: sa.URL) -> None:
    """Drop/create the target DB and build it through Alembic's baseline."""

    database = target_url.database
    assert database and re.fullmatch(r"[0-9A-Za-z_]+", database)
    server_url = target_url.set(drivername="mysql+pymysql", database="")
    server_engine = sa.create_engine(server_url, future=True)
    with server_engine.begin() as conn:
        conn.execute(sa.text(f"DROP DATABASE IF EXISTS `{database}`"))
        conn.execute(
            sa.text(
                f"CREATE DATABASE `{database}` "
                "CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci"
            )
        )
    server_engine.dispose()

    # Run Alembic in a subprocess: migrations/env.py imports app.config at
    # module load, and this process has already imported it with placeholder
    # values. A clean subprocess with DB_URI set to the explicit target is
    # both safer and closer to production operation.
    import subprocess

    env = dict(os.environ)
    env["DB_URI"] = target_url.render_as_string(hide_password=False)
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        check=True,
        env=env,
    )


def main() -> int:
    args = parse_args()
    source_dsn = os.environ.get("SOURCE_PG_DSN")
    target_dsn = os.environ.get("TARGET_MYSQL_DSN")
    if not source_dsn or not target_dsn:
        print("SOURCE_PG_DSN and TARGET_MYSQL_DSN are required", file=sys.stderr)
        return 2

    target_url = sa.make_url(target_dsn)
    target_database = target_url.database
    if not target_database or not re.fullmatch(r"[0-9A-Za-z_]+", target_database):
        print(f"Unsafe target database name: {target_database!r}", file=sys.stderr)
        return 2
    if target_database.lower() in FORBIDDEN_TARGET_DATABASES:
        print(f"Refusing system database {target_database!r}", file=sys.stderr)
        return 2
    if target_database == "simplelogin" and not args.allow_production_schema:
        print(
            "Refusing target database 'simplelogin' without --allow-production-schema",
            file=sys.stderr,
        )
        return 2
    if target_url.drivername not in {"mysql", "mysql+pymysql"}:
        print(
            f"Target DSN must be MySQL, got {target_url.drivername!r}", file=sys.stderr
        )
        return 2

    source_engine = sa.create_engine(source_dsn, future=True)
    with source_engine.connect() as conn:
        source_tables = {
            row[0]
            for row in conn.execute(
                sa.text("SELECT tablename FROM pg_tables WHERE schemaname='public'")
            ).fetchall()
        }
        sequence_floors: dict[str, int] = {}
        for name, last_value, start_value in conn.execute(
            sa.text(
                "SELECT sequencename, last_value, start_value "
                "FROM pg_sequences WHERE schemaname='public'"
            )
        ).fetchall():
            if name.endswith("_id_seq"):
                sequence_floors[name.removesuffix("_id_seq")] = int(
                    last_value or start_value or 0
                )

    model_tables = set(Base.metadata.tables)
    missing_models = sorted((source_tables - IGNORED_SOURCE_TABLES) - model_tables)
    if missing_models:
        print(f"Source tables without MySQL models: {missing_models}", file=sys.stderr)
        return 1

    build_target_schema(target_url)
    target_engine = sa.create_engine(target_url, future=True)

    summaries: list[dict[str, Any]] = []
    with source_engine.connect() as sconn, target_engine.begin() as tconn:
        tconn.execute(sa.text("SET FOREIGN_KEY_CHECKS=0"))
        try:
            for table_name in sorted(model_tables):
                if table_name not in source_tables:
                    summaries.append(
                        {"table": table_name, "rows": 0, "match": True, "skipped": True}
                    )
                    continue
                table = Base.metadata.tables[table_name]
                source_columns = {
                    row[0]
                    for row in sconn.execute(
                        sa.text(
                            "SELECT column_name FROM information_schema.columns "
                            "WHERE table_schema='public' AND table_name=:table"
                        ),
                        {"table": table_name},
                    ).fetchall()
                }
                columns = [
                    column.name
                    for column in table.columns
                    if (table_name, column.name) not in GENERATED_COLUMNS
                    and column.name in source_columns
                ]
                select_sql = ", ".join(f'"{c}"' for c in columns)
                source_rows = sconn.execute(
                    sa.text(f'SELECT {select_sql} FROM "{table_name}"')
                ).fetchall()
                converted: list[dict[str, Any]] = []
                for row in source_rows:
                    converted.append(
                        {
                            name: normalize(value, table.columns[name])
                            for name, value in zip(columns, row)
                        }
                    )

                if converted:
                    quoted = ", ".join(f"`{c}`" for c in columns)
                    placeholders = ", ".join(f":{c}" for c in columns)
                    stmt = sa.text(
                        f"INSERT INTO `{table_name}` ({quoted}) VALUES ({placeholders})"
                    )
                    batch_size = max(1, args.batch_size)
                    for offset in range(0, len(converted), batch_size):
                        tconn.execute(stmt, converted[offset : offset + batch_size])

                quoted = ", ".join(f"`{c}`" for c in columns)
                target_rows = [
                    {c: normalize(row[c], table.columns[c]) for c in columns}
                    for row in tconn.execute(
                        sa.text(f"SELECT {quoted} FROM `{table_name}`")
                    )
                    .mappings()
                    .fetchall()
                ]
                source_checksum = checksum_rows(converted, columns)
                target_checksum = checksum_rows(target_rows, columns)
                match = source_checksum == target_checksum and len(converted) == len(
                    target_rows
                )
                summaries.append(
                    {
                        "table": table_name,
                        "rows": len(converted),
                        "match": match,
                        "skipped": False,
                    }
                )
                print(
                    f"{table_name}: rows={len(converted)} checksum_match={match}",
                    flush=True,
                )
        finally:
            tconn.execute(sa.text("SET FOREIGN_KEY_CHECKS=1"))

    with target_engine.begin() as tconn:
        for table_name in sorted(model_tables):
            if "id" not in Base.metadata.tables[table_name].columns:
                continue
            max_id = int(
                tconn.execute(
                    sa.text(f"SELECT COALESCE(MAX(id), 0) FROM `{table_name}`")
                ).scalar_one()
            )
            floor = int(sequence_floors.get(table_name, 0))
            start = max(floor + 1, max_id + 1, 1)
            tconn.execute(sa.text(f"ALTER TABLE `{table_name}` AUTO_INCREMENT={start}"))

    mismatches = [row for row in summaries if not row["match"]]
    print("\n=== SUMMARY ===")
    print(f"target_database={target_database}")
    print(f"rows_total={sum(row['rows'] for row in summaries)}")
    print(f"tables_checked={sum(1 for row in summaries if not row['skipped'])}")
    print(f"checksum_mismatches={len(mismatches)}")
    for row in mismatches:
        print(f"MISMATCH {row['table']}: rows={row['rows']}")

    with target_engine.begin() as tconn:
        for table_name in ("users", "mailbox"):
            nulls = tconn.execute(
                sa.text(
                    f"SELECT COUNT(*) FROM `{table_name}` "
                    "WHERE email_local_canonical IS NULL OR email_domain_lower IS NULL"
                )
            ).scalar_one()
            print(f"generated_nulls[{table_name}]={nulls}")
            if nulls:
                mismatches.append(
                    {
                        "table": f"{table_name}:generated_nulls",
                        "rows": int(nulls),
                        "match": False,
                    }
                )
        bad_domains = tconn.execute(
            sa.text(
                "SELECT COUNT(*) FROM custom_domain "
                "WHERE ownership_verified AND ownership_verified_domain IS NULL"
            )
        ).scalar_one()
        print(f"generated_nulls[custom_domain.ownership_verified_domain]={bad_domains}")
        if bad_domains:
            mismatches.append(
                {
                    "table": "custom_domain:ownership_verified_domain",
                    "rows": int(bad_domains),
                    "match": False,
                }
            )

    print("VALIDATION OK" if not mismatches else "VALIDATION FAILED")
    return 1 if mismatches else 0


if __name__ == "__main__":
    raise SystemExit(main())
