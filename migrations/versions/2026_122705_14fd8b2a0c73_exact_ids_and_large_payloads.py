"""Preserve exact OAuth and partner identifiers and allow large binary payloads.

Revision ID: 14fd8b2a0c73
Revises: f19d65bc0c84
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.mysql import MEDIUMBLOB

revision = "14fd8b2a0c73"
down_revision = "f19d65bc0c84"
branch_labels = None
depends_on = None

# utf8mb4_bin pads trailing spaces. utf8mb4_0900_bin compares them literally.
_IDENTIFIERS = (
    ("client", "oauth_client_id", 128, None),
    ("client", "oauth_client_secret", 128, None),
    ("redirect_uri", "uri", 1024, None),
    ("partner_user", "external_user_id", 128, None),
    ("reset_password_code", "code", 128, "utf8mb4_bin"),
    ("api_cookie_token", "code", 128, "utf8mb4_bin"),
)
_PAYLOADS = (("sync_event", "content"), ("abuser_data", "encrypted_bundle"))


def upgrade():
    for table, column, length, _ in _IDENTIFIERS:
        op.alter_column(
            table,
            column,
            type_=sa.String(length, collation="utf8mb4_0900_bin"),
            existing_nullable=False,
        )
    for table, column in _PAYLOADS:
        op.alter_column(table, column, type_=MEDIUMBLOB(), existing_nullable=False)


def downgrade():
    # MySQL commits each ALTER. Check both tables before narrowing either
    # column, even on installations without strict SQL mode.
    if not op.get_context().as_sql:
        for table, column in _PAYLOADS:
            oversized = op.get_bind().execute(
                sa.text(f"SELECT 1 FROM {table} WHERE LENGTH({column}) > 65535 LIMIT 1")
            )
            if oversized.first():
                raise RuntimeError(f"Cannot fit {table}.{column} values in BLOB")

    for table, column, length, previous_collation in _IDENTIFIERS:
        op.alter_column(
            table,
            column,
            type_=sa.String(length, collation=previous_collation),
            existing_nullable=False,
        )
    for table, column in _PAYLOADS:
        op.alter_column(table, column, type_=sa.LargeBinary(), existing_nullable=False)
