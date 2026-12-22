"""create audit_events, the authorization audit log

Revision ID: 1a6d3f8c2b47
Revises: 0f0df8bcf162
Create Date: 2026-12-09 00:00:00.000000

Who changed what about access and money (invitations, members, accounts, companies, ticket prices,
the lottery draw, shipping overrides, admin ticket edits), written in the same transaction as the
change, so an event exists if and only if the change committed (plans/rbac-redesign.md §3.8).
No foreign keys: the log has to outlive the users, companies and rows it points at, and a foreign
key would either block deleting them or rewrite the history.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '1a6d3f8c2b47'
down_revision: Union[str, Sequence[str], None] = '0f0df8bcf162'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "audit_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        # Write order: events of one transaction share occurred_at (now() is the transaction's start).
        sa.Column("seq", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("actor_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("target_type", sa.String(32), nullable=False),
        sa.Column("target_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("changes", postgresql.JSONB(), nullable=True),
    )
    # The two reads: one company's log and the whole log, newest first; plus one target's history.
    op.create_index("ix_audit_events_company_occurred", "audit_events", ["company_id", sa.text("occurred_at DESC")])
    op.create_index("ix_audit_events_occurred", "audit_events", [sa.text("occurred_at DESC")])
    op.create_index("ix_audit_events_target", "audit_events", ["target_type", "target_id"])


def downgrade() -> None:
    op.drop_index("ix_audit_events_target", table_name="audit_events")
    op.drop_index("ix_audit_events_occurred", table_name="audit_events")
    op.drop_index("ix_audit_events_company_occurred", table_name="audit_events")
    op.drop_table("audit_events")
