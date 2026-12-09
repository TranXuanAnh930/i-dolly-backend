"""create company_invitations

Revision ID: 0f0df8bcf162
Revises: cabcc08c0e0e
Create Date: 2026-12-09 00:00:00.000000

People join a company by email invitation (plans/rbac-redesign.md §3.7). Only the SHA-256 of the
token is stored; the token itself travels in the email. One pending invitation per email per
company: a partial unique index over the rows neither accepted nor revoked.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

company_role_enum = postgresql.ENUM("owner", "editor", "viewer", name="company_role_enum", create_type=False)

# revision identifiers, used by Alembic.
revision: str = '0f0df8bcf162'
down_revision: Union[str, Sequence[str], None] = 'cabcc08c0e0e'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "company_invitations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("management_companies.id", onupdate="CASCADE", ondelete="CASCADE"), nullable=False),
        sa.Column("email", sa.String(), nullable=False),
        sa.Column("company_role", company_role_enum, nullable=False),
        sa.Column("token_hash", sa.String(), nullable=False),
        sa.Column("invited_by", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("users.id", onupdate="CASCADE", ondelete="SET NULL"), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("accepted_at IS NULL OR revoked_at IS NULL", name="ck_company_invitations_one_outcome"),
    )
    op.create_index("ix_company_invitations_token_hash", "company_invitations", ["token_hash"], unique=True)
    op.create_index(
        "uq_company_invitations_pending", "company_invitations", ["company_id", "email"], unique=True,
        postgresql_where=sa.text("accepted_at IS NULL AND revoked_at IS NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_company_invitations_pending", table_name="company_invitations")
    op.drop_index("ix_company_invitations_token_hash", table_name="company_invitations")
    op.drop_table("company_invitations")
