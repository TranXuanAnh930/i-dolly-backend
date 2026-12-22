"""create domain_events, the analytics outbox

Revision ID: b7d1f5a9c3e2
Revises: a4c8e2f6b0d3
Create Date: 2026-12-08 00:00:00.000000

Each business event the analytics pipeline needs (a ticket or order paid, a lottery entry made or
decided) is written here in the same transaction as the change itself, with the data the facts
need in `payload`, so the ETL never reads the OLTP tables and an event exists if and only if the
change committed. `id` is a sequence, so events are processed in commit-ish order;
`processed_at` is set by the ETL in the same transaction that applies the event to the facts.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'b7d1f5a9c3e2'
down_revision: Union[str, Sequence[str], None] = 'a4c8e2f6b0d3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "domain_events",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("event_type", sa.String(64), nullable=False),
        sa.Column("aggregate_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
    )
    # The ETL only ever looks for unprocessed events, oldest first.
    op.create_index("ix_domain_events_unprocessed", "domain_events", ["id"], postgresql_where=sa.text("processed_at IS NULL"))


def downgrade() -> None:
    op.drop_index("ix_domain_events_unprocessed", table_name="domain_events")
    op.drop_table("domain_events")
