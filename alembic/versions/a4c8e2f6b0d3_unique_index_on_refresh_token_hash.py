"""unique index on refresh_tokens.token_hash

Revision ID: a4c8e2f6b0d3
Revises: f2a6c8e0b4d1
Create Date: 2026-12-07 00:00:01.000000

Every refresh and logout looks a token up by token_hash, but the table only ever had its primary
key index, so each lookup scanned the table and nothing enforced uniqueness. The model already
declared unique=True, index=True; this creates the index it describes.
"""
from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'a4c8e2f6b0d3'
down_revision: Union[str, Sequence[str], None] = 'f2a6c8e0b4d1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index("ix_refresh_tokens_token_hash", "refresh_tokens", ["token_hash"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_refresh_tokens_token_hash", table_name="refresh_tokens")
