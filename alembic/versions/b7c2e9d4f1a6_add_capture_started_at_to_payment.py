"""add capture_started_at to payment

Revision ID: b7c2e9d4f1a6
Revises: 9e4a6c1f3d52
Create Date: 2027-01-02 00:00:00.000000

Set when a PayPal capture is about to be asked for, with the seat or stock already reserved.
Nullable, no backfill: payments that were pending before this have reserved nothing.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'b7c2e9d4f1a6'
down_revision: Union[str, Sequence[str], None] = '9e4a6c1f3d52'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("payment", sa.Column("capture_started_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("payment", "capture_started_at")
