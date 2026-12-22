"""users.company_id: ON DELETE RESTRICT

Revision ID: 108c4483375a
Revises: 7844a3f619ea
Create Date: 2026-12-09 00:00:00.000000

A company with members can't be deleted: with SET NULL a deleted company left its managers
without one (bugs.md #39). The service refuses such a delete first (409 company_not_empty); this
is the database backstop.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '108c4483375a'
down_revision: Union[str, Sequence[str], None] = '7844a3f619ea'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_constraint("fk_users_company", "users", type_="foreignkey")
    op.create_foreign_key(
        "fk_users_company", "users", "management_companies", ["company_id"], ["id"],
        onupdate="CASCADE", ondelete="RESTRICT",
    )


def downgrade() -> None:
    op.drop_constraint("fk_users_company", "users", type_="foreignkey")
    op.create_foreign_key(
        "fk_users_company", "users", "management_companies", ["company_id"], ["id"],
        onupdate="CASCADE", ondelete="SET NULL",
    )
