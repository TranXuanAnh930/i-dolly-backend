"""hash refresh tokens at rest

Revision ID: f2a6c8e0b4d1
Revises: e8b4d6f0a2c5
Create Date: 2026-12-07 00:00:00.000000

refresh_tokens.token held the raw token, so anyone who could read the table could use every live
session. The column now holds the token's SHA-256 hex digest and is renamed token_hash; the raw
value only lives in the client's cookie. Existing rows are hashed in place with the same digest
app.utils.hashing.hash_refresh_token computes, so nobody is logged out.

Downgrade can't recover the raw tokens, so it deletes every row: everyone has to log in again.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'f2a6c8e0b4d1'
down_revision: Union[str, Sequence[str], None] = 'e8b4d6f0a2c5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(sa.text("UPDATE refresh_tokens SET token = encode(sha256(convert_to(token, 'UTF8')), 'hex')"))
    op.alter_column("refresh_tokens", "token", new_column_name="token_hash")


def downgrade() -> None:
    op.execute(sa.text("DELETE FROM refresh_tokens"))
    op.alter_column("refresh_tokens", "token_hash", new_column_name="token")
