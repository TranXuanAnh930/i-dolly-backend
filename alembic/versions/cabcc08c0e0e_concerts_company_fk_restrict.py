"""concerts.company_id: ON DELETE RESTRICT

Revision ID: cabcc08c0e0e
Revises: 4dec1d3469bc
Create Date: 2026-12-09 00:00:00.000000

Deleting a company must never take its concerts with it: they lead to ticket types, tickets and
payments, which CASCADE would delete (bugs.md #40). The service refuses such a delete first; this
is the database backstop.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'cabcc08c0e0e'
down_revision: Union[str, Sequence[str], None] = '4dec1d3469bc'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_constraint("concerts_company_id_fkey", "concerts", type_="foreignkey")
    op.create_foreign_key(
        "concerts_company_id_fkey", "concerts", "management_companies", ["company_id"], ["id"],
        onupdate="CASCADE", ondelete="RESTRICT",
    )


def downgrade() -> None:
    op.drop_constraint("concerts_company_id_fkey", "concerts", type_="foreignkey")
    op.create_foreign_key(
        "concerts_company_id_fkey", "concerts", "management_companies", ["company_id"], ["id"],
        onupdate="CASCADE", ondelete="CASCADE",
    )
