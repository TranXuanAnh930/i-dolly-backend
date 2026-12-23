"""add orders_items.line_total

Revision ID: 8d3f5b0e2c41
Revises: 7c2e4a9d1b30
Create Date: 2026-12-23 00:00:00.000000

What the fan paid for a line, tax included. Checkout taxes each line (with_tax(unit * qty)), while
orders_items.price is the taxed unit price, so price * quantity can differ from what was charged by
a yen or so (for example 2 x ¥15 is charged ¥33, but 2 x with_tax(15) is ¥34). Totals shown to
managers are summed from this column instead.

Backfill: price * quantity, then any difference between the order's total and the sum of its lines
goes on the order's last line (by id), so the lines add up to what was charged. Orders where that
would make the line negative (totals unrelated to their items) keep price * quantity.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '8d3f5b0e2c41'
down_revision: Union[str, Sequence[str], None] = '7c2e4a9d1b30'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("orders_items", sa.Column("line_total", sa.BigInteger(), nullable=True))
    op.execute("UPDATE orders_items SET line_total = price::bigint * quantity")
    op.execute("""
        WITH sums AS (
            SELECT order_id, sum(line_total) AS lines_sum, max(id::text) AS last_id
            FROM orders_items GROUP BY order_id
        )
        UPDATE orders_items oi
        SET line_total = oi.line_total + (o.total_price - s.lines_sum)
        FROM sums s JOIN orders o ON o.id = s.order_id
        WHERE oi.order_id = s.order_id
          AND oi.id::text = s.last_id
          AND o.total_price <> s.lines_sum
          AND oi.line_total + (o.total_price - s.lines_sum) >= 0
    """)
    op.alter_column("orders_items", "line_total", nullable=False)


def downgrade() -> None:
    op.drop_column("orders_items", "line_total")
