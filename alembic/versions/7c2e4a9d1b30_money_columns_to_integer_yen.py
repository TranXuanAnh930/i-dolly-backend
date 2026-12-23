"""money columns to integer yen

Revision ID: 7c2e4a9d1b30
Revises: 1a6d3f8c2b47
Create Date: 2026-12-23 00:00:00.000000

Yen has no minor unit, so every price and total becomes a whole number of yen (plans/integer-yen.md).
Unit prices become INTEGER; totals that are sums become BIGINTEGER. Existing values are rounded half
up through NUMERIC, so a Float like 1234.5 becomes 1235 instead of following float rounding; run the
plan's pre-check first to see whether any stored value is fractional at all.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '7c2e4a9d1b30'
down_revision: Union[str, Sequence[str], None] = '1a6d3f8c2b47'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# (table, column, integer type, its SQL name, type before)
COLUMNS = [
    ("products", "price", sa.Integer(), "integer", sa.Float()),
    ("cart", "price", sa.Integer(), "integer", sa.Float()),
    ("cart", "total_price", sa.BigInteger(), "bigint", sa.Float()),
    ("orders", "total_price", sa.BigInteger(), "bigint", sa.Float()),
    ("orders_items", "price", sa.Integer(), "integer", sa.Float()),
    ("ticket_types", "price", sa.Integer(), "integer", sa.Numeric(10, 2)),
]


def upgrade() -> None:
    for table, column, new_type, sql_name, old_type in COLUMNS:
        # NUMERIC round() is half away from zero, i.e. half up for the non-negative amounts here.
        op.alter_column(table, column, type_=new_type, existing_type=old_type,
                        postgresql_using=f"round({column}::numeric)::{sql_name}")


def downgrade() -> None:
    # Widening back: every integer fits the old types exactly.
    for table, column, new_type, _sql_name, old_type in reversed(COLUMNS):
        op.alter_column(table, column, type_=old_type, existing_type=new_type)
