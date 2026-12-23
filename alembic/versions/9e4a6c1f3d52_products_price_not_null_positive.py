"""products.price NOT NULL and positive

Revision ID: 9e4a6c1f3d52
Revises: 8d3f5b0e2c41
Create Date: 2026-12-23 00:00:00.000000

The API already requires a price above zero; the column allowed NULL. Fails loudly if a stored
product has no price or a price of zero, instead of inventing one: fix those rows first (the
integer-yen plan's pre-check lists them).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '9e4a6c1f3d52'
down_revision: Union[str, Sequence[str], None] = '8d3f5b0e2c41'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column("products", "price", existing_type=sa.Integer(), nullable=False)
    op.create_check_constraint("chk_products_price", "products", "price > 0")


def downgrade() -> None:
    op.drop_constraint("chk_products_price", "products", type_="check")
    op.alter_column("products", "price", existing_type=sa.Integer(), nullable=True)
