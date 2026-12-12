"""Preserve exact token comparisons and PostgreSQL double precision on MySQL.

Revision ID: f19d65bc0c84
Revises: 6a7a05d9d874
"""

from alembic import op
import sqlalchemy as sa

revision = "f19d65bc0c84"
down_revision = "6a7a05d9d874"
branch_labels = None
depends_on = None

# Opaque identifiers must not inherit the default case/accent-insensitive
# collation used for addresses and text searches.
_EXACT_COLUMNS = (
    ("activation_code", "code", 128, False),
    ("mfa_browser", "token", 64, False),
    ("authorization_code", "code", 128, False),
    ("oauth_token", "access_token", 128, True),
    ("alias", "transfer_token", 64, True),
    ("email_change", "code", 128, False),
    ("api_key", "code", 128, False),
    ("mailbox_activation", "code", 32, False),
    ("partner_api_token", "token", 50, False),
    ("fido", "credential_id", 1024, False),
    ("fido", "public_key", 2048, False),
)

_METRICS = (
    "nb_user",
    "nb_activated_user",
    "nb_proton_user",
    "nb_premium",
    "nb_apple_premium",
    "nb_cancelled_premium",
    "nb_manual_premium",
    "nb_coinbase_premium",
    "nb_proton_premium",
    "nb_referred_user",
    "nb_referred_user_paid",
    "nb_alias",
    "nb_forward",
    "nb_block",
    "nb_reply",
    "nb_bounced",
    "nb_spam",
    "nb_forward_last_24h",
    "nb_block_last_24h",
    "nb_reply_last_24h",
    "nb_bounced_last_24h",
    "nb_total_bounced_last_24h",
    "nb_verified_custom_domain",
    "nb_subdomain",
    "nb_directory",
    "nb_deleted_directory",
    "nb_deleted_subdomain",
    "nb_app",
)


def _change_types(collation, number_type):
    for table, column, length, nullable in _EXACT_COLUMNS:
        op.alter_column(
            table,
            column,
            type_=sa.String(length, collation=collation),
            existing_nullable=nullable,
        )
    # Group metrics in one ALTER to avoid rebuilding the table for every column.
    changes = ", ".join(f"MODIFY {column} {number_type} NULL" for column in _METRICS)
    op.execute(f"ALTER TABLE metric2 {changes}")
    op.execute(f"ALTER TABLE email_log MODIFY spam_score {number_type} NULL")
    op.execute(f"ALTER TABLE payout MODIFY amount {number_type} NOT NULL")


def upgrade():
    _change_types("utf8mb4_0900_bin", "DOUBLE")


def downgrade():
    _change_types(None, "FLOAT")
