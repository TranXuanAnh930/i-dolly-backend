"""add is_active to management_companies

Revision ID: 4dec1d3469bc
Revises: 108c4483375a
Create Date: 2026-12-09 00:00:00.000000

Soft deactivation: a deactivated company's managers are refused on every staff route
(company_inactive); its public pages stay as they are.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '4dec1d3469bc'
down_revision: Union[str, Sequence[str], None] = '108c4483375a'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "management_companies",
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("management_companies", "is_active")
