"""Allow distinct original Message-IDs to share an index prefix.

Revision ID: 6a7a05d9d874
Revises: c3099496d35c
"""

from alembic import op

revision = "6a7a05d9d874"
down_revision = "c3099496d35c"
branch_labels = None
depends_on = None


def upgrade():
    # The owner lives on email_log. The same original ID can belong to several
    # owners, and only the full case-sensitive ID identifies a message.
    op.execute(
        """ALTER TABLE message_id_matching
        DROP INDEX uq_message_id_matching_original,
        MODIFY original_message_id VARCHAR(1024) COLLATE utf8mb4_bin NOT NULL,
        ADD INDEX ix_message_id_matching_original (original_message_id(191))"""
    )


def downgrade():
    # Keep the changes atomic. If distinct IDs now conflict under the old
    # constraint, fail without losing any mappings or dropping the index.
    op.execute(
        """ALTER TABLE message_id_matching
        DROP INDEX ix_message_id_matching_original,
        MODIFY original_message_id VARCHAR(1024) NOT NULL,
        ADD UNIQUE INDEX uq_message_id_matching_original (original_message_id(768))"""
    )
