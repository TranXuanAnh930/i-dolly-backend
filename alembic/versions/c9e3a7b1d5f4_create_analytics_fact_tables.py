"""create the analytics schema and its fact tables

Revision ID: c9e3a7b1d5f4
Revises: b7d1f5a9c3e2
Create Date: 2026-12-08 00:00:01.000000

A separate `analytics` schema in the same Postgres, filled only by the ETL from `domain_events`.
Facts are pre-aggregated counters keyed by the dimensions a report groups by; days are Japan days
(Asia/Tokyo), since that is how the business reads them. No foreign keys to the OLTP tables: the
facts must survive OLTP deletes and are rebuilt from the outbox, not joined to it.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'c9e3a7b1d5f4'
down_revision: Union[str, Sequence[str], None] = 'b7d1f5a9c3e2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

UUID = postgresql.UUID(as_uuid=True)


def upgrade() -> None:
    op.execute(sa.text("CREATE SCHEMA IF NOT EXISTS analytics"))
    op.create_table(
        "fact_sales_by_concert",
        sa.Column("concert_id", UUID, primary_key=True),
        sa.Column("day", sa.Date(), primary_key=True),
        sa.Column("sale_method", sa.String(16), primary_key=True),
        sa.Column("tickets_sold", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("revenue", sa.BigInteger(), nullable=False, server_default="0"),
        schema="analytics",
    )
    op.create_table(
        "fact_lottery_conversion",
        sa.Column("concert_id", UUID, primary_key=True),
        sa.Column("entries", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("wins", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("losses", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("paid_wins", sa.Integer(), nullable=False, server_default="0"),
        schema="analytics",
    )
    op.create_table(
        "fact_fan_activity",
        sa.Column("user_id", UUID, primary_key=True),
        sa.Column("day", sa.Date(), primary_key=True),
        sa.Column("tickets_bought", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("lottery_entries", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("orders", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("spend", sa.BigInteger(), nullable=False, server_default="0"),
        schema="analytics",
    )


def downgrade() -> None:
    op.drop_table("fact_fan_activity", schema="analytics")
    op.drop_table("fact_lottery_conversion", schema="analytics")
    op.drop_table("fact_sales_by_concert", schema="analytics")
    op.execute(sa.text("DROP SCHEMA IF EXISTS analytics"))
